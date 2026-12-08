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
import re
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings, get_settings
from api.cv.schema import ParsedCv
from api.db import get_sessionmaker
from api.llm import LlmClient, LlmError, Purpose, build_llm_client
from api.matching.filters import (
    FilterPrefs,
    JobText,
    Reason,
    candidate_facts,
    check_job,
)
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
    # The same ad posted for other cities (collapsed into this one result)
    other_locations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FilteredJob:
    """A job the hard filters hid, and why (shown, so a wrong filter is visible)."""

    job_id: uuid.UUID
    title: str
    company: str
    reasons: list[Reason]


@dataclass
class SearchResult:
    matches: list[JobMatch]
    cost_usd: Decimal = Decimal(0)
    reranked: bool = False
    filtered: list[FilteredJob] = field(default_factory=list)


@dataclass(frozen=True)
class Filters:
    """Hard filter settings for a search; see filters.py."""

    prefs: FilterPrefs
    german_level: str | None = None  # overrides the CV's German level


async def search_jobs(
    session: AsyncSession,
    llm: LlmClient,
    cv: ParsedCv,
    *,
    limit: int = 10,
    candidates: int = CANDIDATES,
    use_reranker: bool = True,
    filters: Filters | None = None,
) -> SearchResult:
    """Search, then hard filters (no LLM), then the reranker on what's left."""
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
    fused = fuse(ranked_lists)
    if filters is not None:
        fused, result.filtered = await _apply_filters(session, cv, fused, filters)
    fused, reposts = await _collapse_reposts(session, fused)
    fused = fused[:candidates]
    if not fused:
        return result

    matches = await _load_matches(session, fused)
    for match in matches:
        match.other_locations = reposts.get(match.job_id, [])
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


async def _apply_filters(
    session: AsyncSession,
    cv: ParsedCv,
    fused: list[tuple[uuid.UUID, float, list[Hit]]],
    filters: Filters,
) -> tuple[list[tuple[uuid.UUID, float, list[Hit]]], list[FilteredJob]]:
    """Keep the jobs that pass, in order; the rest with their reasons."""
    job_ids = [job_id for job_id, _, _ in fused]
    jobs = {job.id: job for job in await session.scalars(select(Job).where(Job.id.in_(job_ids)))}
    sections: dict[uuid.UUID, list[tuple[ChunkSection, str]]] = defaultdict(list)
    rows = await session.execute(
        select(JobChunk.job_id, JobChunk.section, JobChunk.content)
        .where(JobChunk.job_id.in_(job_ids))
        .order_by(JobChunk.job_id, JobChunk.position)
    )
    for job_id, section, content in rows:
        sections[job_id].append((section, content))

    candidate = candidate_facts(cv, filters.german_level)
    kept, hidden = [], []
    for item in fused:
        job = jobs[item[0]]
        reasons = check_job(
            JobText(job.title, job.location, job.remote, sections[job.id]), candidate, filters.prefs
        )
        if reasons:
            hidden.append(FilteredJob(job.id, job.title, job.company, reasons))
        else:
            kept.append(item)
    return kept, hidden


async def _collapse_reposts(
    session: AsyncSession, fused: list[tuple[uuid.UUID, float, list[Hit]]]
) -> tuple[list[tuple[uuid.UUID, float, list[Hit]]], dict[uuid.UUID, list[str]]]:
    """One result per (company, title): employers post the same ad for several
    cities, which would take several slots and cost several verdicts. The best
    ranked copy stays; the others' locations are listed with it."""
    rows = await session.execute(
        select(Job.id, Job.company, Job.title, Job.location).where(
            Job.id.in_([job_id for job_id, _, _ in fused])
        )
    )
    info = {job_id: (company, title, location) for job_id, company, title, location in rows}
    kept: list[tuple[uuid.UUID, float, list[Hit]]] = []
    first_of: dict[tuple[str, str], uuid.UUID] = {}
    others: dict[uuid.UUID, list[str]] = defaultdict(list)
    for item in fused:
        company, title, location = info[item[0]]
        key = (_simplify(company), _simplify(_GENDER_TAG.sub("", _without_city(title, location))))
        if key in first_of:
            others[first_of[key]].append(location)
        else:
            first_of[key] = item[0]
            kept.append(item)
    return kept, dict(others)


# "(m/w/d)", "(w/m/d)", "(f/m/d)", "(m/f/d/x)", "(a)", "(*GN)", "- all genders": the
# same job is tagged differently, so tags don't count when comparing titles
_GENDER_TAG = re.compile(
    r"\((?:[mwfdxa*](?:\s*/\s*[mwfdxa*])*|\*?gn|all genders?)\)|[-–]?\s*all genders?",
    re.IGNORECASE,
)


def _simplify(text: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def _without_city(title: str, location: str) -> str:
    """Titles sometimes name the city ("... - Basel - Hybrid"): drop it."""
    for city in re.split(r"[;,]", location):
        if city.strip():
            title = re.sub(re.escape(city.strip()), "", title, flags=re.IGNORECASE)
    return title


def filters_from_settings(settings: Settings) -> Filters:
    return Filters(
        prefs=FilterPrefs(
            locations=tuple(settings.match_locations),
            remote_ok=settings.match_remote_ok,
            years_tolerance=settings.match_years_tolerance,
        ),
        german_level=settings.match_german_level,
    )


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


def print_filtered(filtered: list[FilteredJob]) -> None:
    if filtered:
        print(f"\nHidden by hard filters ({len(filtered)}):")
    for job in filtered:
        print(f"  - {job.title} · {job.company}")
        for reason in job.reasons:
            quote = f"  ← {reason.quote[:90]!r}" if reason.quote else ""
            print(f"      {reason.rule}: {reason.detail}{quote}")


async def main(limit: int, use_reranker: bool) -> int:
    settings = get_settings()
    async with get_sessionmaker()() as session:
        cv = await load_active_cv(session)
        if cv is None:
            print("No active profile: import your CV first (python -m api.cv.import_cv).")
            return 1
        result = await search_jobs(
            session,
            build_llm_client(settings),
            cv,
            limit=limit,
            use_reranker=use_reranker,
            filters=filters_from_settings(settings),
        )
    for rank, match in enumerate(result.matches, start=1):
        score = f"{match.rerank_score:3d}" if match.rerank_score is not None else "  -"
        print(f"{rank:2d}. [{score}] {match.title} · {match.company} · {match.location}")
        print(f"      search score {match.fusion_score:.4f} · {match.url}")
        for item in match.evidence:
            snippet = " ".join(item.content.split())[:90]
            print(f"      {item.method:7} {item.section.value:16} ← {item.query[:40]!r}: {snippet}")
    print_filtered(result.filtered)
    print(
        f"\n{len(result.matches)} jobs, {len(result.filtered)} hidden, "
        f"reranked={result.reranked}, cost ${result.cost_usd}"
    )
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
