"""Hybrid search: rank jobs for a CV.

    uv run python -m api.matching.search              top 10 for the active profile
    uv run python -m api.matching.search --no-rerank  search only, no LLM call

1. Queries from the CV (queries.py), embedded in one call.
2. Per query: vector search over the ad sections that describe the job, and
   keyword search for skill names (English and German stemming).
3. Reciprocal rank fusion merges all result lists into one job ranking (fusion.py).
4. The small LLM reranks the top candidates (rerank.py).
"""

import argparse
import asyncio
import logging
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import get_settings
from api.cv.schema import ParsedCv
from api.db import get_sessionmaker
from api.llm import LlmClient, LlmError, Purpose, build_llm_client
from api.matching.fusion import Hit, fuse
from api.matching.queries import Query, build_queries
from api.matching.rerank import Candidate, rerank
from api.models import ChunkSection, Job, JobChunk, Profile

logger = logging.getLogger(__name__)

PER_QUERY = 40  # results per query and method
CANDIDATES = 25  # how many go to the reranker
EVIDENCE = 3  # chunks kept per job to show why it matched
# What a job is, not what it offers: benefits and "about us" would match on noise
SEARCH_SECTIONS = (
    ChunkSection.OVERVIEW,
    ChunkSection.RESPONSIBILITIES,
    ChunkSection.REQUIREMENTS,
    ChunkSection.NICE_TO_HAVE,
    ChunkSection.OTHER,
)


@dataclass(frozen=True)
class Evidence:
    query: str
    method: str  # "vector" or "keyword"
    section: ChunkSection
    content: str


@dataclass
class JobMatch:
    job_id: uuid.UUID
    title: str
    company: str
    location: str
    url: str
    language: str | None
    fusion_score: float
    rerank_score: int | None = None  # None: not reranked
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class SearchResult:
    matches: list[JobMatch]
    cost_usd: Decimal = Decimal(0)
    reranked: bool = False


async def search_jobs(
    session: AsyncSession,
    llm: LlmClient,
    cv: ParsedCv,
    *,
    limit: int = 10,
    candidates: int = CANDIDATES,
    use_reranker: bool = True,
) -> SearchResult:
    queries = build_queries(cv)
    if not queries:
        return SearchResult(matches=[])
    embedded = await llm.embed(Purpose.EMBED_QUERY, [q.text for q in queries])
    result = SearchResult(matches=[], cost_usd=embedded.cost_usd)

    ranked_lists = [
        await _vector_hits(session, query, vector)
        for query, vector in zip(queries, embedded.vectors, strict=True)
    ]
    ranked_lists += [await _keyword_hits(session, q) for q in queries if q.keywords]
    fused = fuse(ranked_lists)[:candidates]
    if not fused:
        return result

    matches = await _load_matches(session, fused)
    if use_reranker:
        try:
            scores, reranked = await rerank(llm, cv, await _candidates(session, matches))
        except LlmError as error:  # search results are still useful without it
            logger.warning("reranker failed, keeping the search order: %s", error)
        else:
            result.cost_usd += reranked.cost_usd
            result.reranked = True
            for match in matches:
                match.rerank_score = scores.get(match.job_id)
            # By rerank score; sort() is stable, so equal scores keep their search
            # order, and jobs the model skipped (-1) go last, in search order
            matches.sort(key=_rerank_key, reverse=True)
    result.matches = matches[:limit]
    return result


def _distinct_chunks(hits: list[Hit]) -> list[Hit]:
    """Strongest hit per chunk: three queries matching the same section are
    one piece of evidence, not three."""
    seen: set[uuid.UUID] = set()
    distinct = []
    for hit in hits:
        if hit.chunk_id not in seen:
            seen.add(hit.chunk_id)
            distinct.append(hit)
    return distinct


def _rerank_key(match: JobMatch) -> int:
    return match.rerank_score if match.rerank_score is not None else -1


async def load_active_cv(session: AsyncSession) -> ParsedCv | None:
    parsed = await session.scalar(select(Profile.parsed).where(Profile.is_active))
    return ParsedCv.model_validate(parsed) if parsed else None


async def _vector_hits(session: AsyncSession, query: Query, vector: list[float]) -> list[Hit]:
    """Closest chunks by cosine distance (<=>), served by the HNSW index."""
    rows = await session.execute(
        select(JobChunk.job_id, JobChunk.id)
        .where(JobChunk.section.in_(SEARCH_SECTIONS))
        .order_by(JobChunk.embedding.cosine_distance(vector))
        .limit(PER_QUERY)
    )
    return [Hit(job_id, chunk_id, query.text, "vector") for job_id, chunk_id in rows]


async def _keyword_hits(session: AsyncSession, query: Query) -> list[Hit]:
    """Chunks containing the keywords, best first. Chunks were indexed with
    English or German stemming, so the query is built both ways (|| = OR)."""
    terms = query.keywords or ""
    tsquery = func.websearch_to_tsquery("english", terms).op("||")(
        func.websearch_to_tsquery("german", terms)
    )
    rows = await session.execute(
        select(JobChunk.job_id, JobChunk.id)
        .where(JobChunk.section.in_(SEARCH_SECTIONS), JobChunk.search.op("@@")(tsquery))
        .order_by(func.ts_rank_cd(JobChunk.search, tsquery).desc())
        .limit(PER_QUERY)
    )
    return [Hit(job_id, chunk_id, query.text, "keyword") for job_id, chunk_id in rows]


async def _load_matches(
    session: AsyncSession, fused: list[tuple[uuid.UUID, float, list[Hit]]]
) -> list[JobMatch]:
    job_ids = [job_id for job_id, _, _ in fused]
    jobs = {job.id: job for job in await session.scalars(select(Job).where(Job.id.in_(job_ids)))}
    evidence_hits = {job_id: _distinct_chunks(hits)[:EVIDENCE] for job_id, _, hits in fused}
    chunk_ids = [hit.chunk_id for hits in evidence_hits.values() for hit in hits]
    chunks = {
        chunk.id: chunk
        for chunk in await session.scalars(select(JobChunk).where(JobChunk.id.in_(chunk_ids)))
    }
    matches = []
    for job_id, score, _ in fused:
        job = jobs[job_id]
        matches.append(
            JobMatch(
                job_id=job.id,
                title=job.title,
                company=job.company,
                location=job.location,
                url=job.url,
                language=job.language,
                fusion_score=score,
                evidence=[
                    Evidence(
                        hit.query,
                        hit.method,
                        chunks[hit.chunk_id].section,
                        chunks[hit.chunk_id].content,
                    )
                    for hit in evidence_hits[job_id]
                ],
            )  # fmt: skip
        )
    return matches


async def _candidates(session: AsyncSession, matches: list[JobMatch]) -> list[Candidate]:
    """Each match with its sections, in ad order, for the reranker."""
    rows = await session.execute(
        select(JobChunk.job_id, JobChunk.section, JobChunk.content)
        .where(JobChunk.job_id.in_([m.job_id for m in matches]))
        .order_by(JobChunk.job_id, JobChunk.position)
    )
    sections: dict[uuid.UUID, list[tuple[ChunkSection, str]]] = defaultdict(list)
    for job_id, section, content in rows:
        sections[job_id].append((section, content))
    return [Candidate(m.job_id, m.title, m.company, sections[m.job_id]) for m in matches]


async def main(limit: int, use_reranker: bool) -> int:
    settings = get_settings()
    async with get_sessionmaker()() as session:
        cv = await load_active_cv(session)
        if cv is None:
            print("No active profile: import your CV first (python -m api.cv.import_cv).")
            return 1
        result = await search_jobs(
            session, build_llm_client(settings), cv, limit=limit, use_reranker=use_reranker
        )
    for rank, match in enumerate(result.matches, start=1):
        score = f"{match.rerank_score:3d}" if match.rerank_score is not None else "  -"
        print(f"{rank:2d}. [{score}] {match.title} · {match.company} · {match.location}")
        print(f"      search score {match.fusion_score:.4f} · {match.url}")
        for item in match.evidence:
            snippet = " ".join(item.content.split())[:90]
            print(f"      {item.method:7} {item.section.value:16} ← {item.query[:40]!r}: {snippet}")
    print(f"\n{len(result.matches)} jobs, reranked={result.reranked}, cost ${result.cost_usd}")
    return 0


if __name__ == "__main__":
    args = argparse.ArgumentParser(description="Rank jobs for the active CV.")
    args.add_argument("--limit", type=int, default=10)
    args.add_argument("--no-rerank", action="store_true", help="skip the LLM reranker")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    options = args.parse_args()
    try:
        sys.exit(asyncio.run(main(options.limit, not options.no_rerank)))
    except LlmError as error:
        sys.exit(f"search failed: {type(error).__name__}: {error}")
