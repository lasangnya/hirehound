"""Indexing against the test database, with a fake embedding model whose vectors
come from the words in the text: texts sharing words get similar vectors, so
vector search gives meaningful results without a real model."""

import hashlib
import math
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import DateTime, func, literal_column, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.llm import LlmClient, TransientLlmError
from api.llm.types import EmbeddingResponse, Message, ProviderResponse, ToolSpec
from api.matching.indexing import index_pending
from api.models import EMBEDDING_DIMENSIONS, ChunkSection, Job, JobChunk
from tests.test_llm_client import MemoryCallLog
from tests.test_models import make_job

EN_AD = (
    "Your Tasks\n- Build Python services\n\n"
    "Your Profile\n- Python and PostgreSQL\n\n"
    "Our Offer\n- Holidays"
)
DE_AD = (
    "Deine Aufgaben\n- Du entwickelst Apps\n\n"
    "Dein Profil\n- Erfahrung mit Kotlin und Entwicklungsumgebungen"
)


def word_vector(text: str, dimensions: int = EMBEDDING_DIMENSIONS) -> list[float]:
    vector = [0.0] * dimensions
    for word in re.findall(r"\w+", text.casefold()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % dimensions] += 1.0
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


class WordEmbedder:
    """A Provider for embeddings only. `fail_for` makes calls containing that
    word fail with a transient error."""

    name = "fake"

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS, fail_for: str | None = None):
        self.dimensions = dimensions
        self.fail_for = fail_for
        self.calls = 0

    async def complete(
        self,
        *,
        model: str,
        messages: Sequence[Message],
        schema: object,
        max_output_tokens: int,
        timeout_s: float,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResponse:
        raise NotImplementedError

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        self.calls += 1
        if self.fail_for and any(self.fail_for in t for t in texts):
            raise TransientLlmError("503")
        return EmbeddingResponse(
            vectors=[word_vector(t, self.dimensions) for t in texts],
            input_tokens=sum(len(t.split()) for t in texts),
        )


def llm(embedder: WordEmbedder, budget: str = "5") -> LlmClient:
    return LlmClient(
        {"openai": embedder},
        MemoryCallLog(),
        small_model="gpt-6-luna",
        strong_model="gpt-6.2-sol",
        fallback_model=None,
        monthly_budget_usd=Decimal(budget),
        embedding_model="text-embedding-3-small",
        max_retries=0,
    )


async def add_job(session: AsyncSession, source_id: str, description: str, **fields: object) -> Job:
    job = make_job(
        source_id=source_id,
        url=f"https://example.com/{source_id}",
        description=description,
        posted_at=datetime(2026, 12, 7, tzinfo=UTC),
        **fields,
    )
    session.add(job)
    await session.commit()
    return job


async def test_new_jobs_get_chunks_with_embeddings(session: AsyncSession) -> None:
    job = await add_job(session, "A-1", EN_AD, language="en")

    report = await index_pending(session, llm(WordEmbedder()))

    assert (report.indexed, report.failed, report.chunks) == (1, 0, 4)
    chunks = (await session.scalars(select(JobChunk).order_by(JobChunk.position))).all()
    assert [c.section for c in chunks] == [
        ChunkSection.OVERVIEW,
        ChunkSection.RESPONSIBILITIES,
        ChunkSection.REQUIREMENTS,
        ChunkSection.BENEFITS,
    ]
    assert len(chunks[0].embedding) == EMBEDDING_DIMENSIONS
    assert chunks[0].embedding_model == "text-embedding-3-small"
    await session.refresh(job)
    assert job.indexed_at is not None


async def test_indexed_jobs_are_skipped_until_they_change(session: AsyncSession) -> None:
    job = await add_job(session, "A-1", EN_AD)
    embedder = WordEmbedder()
    await index_pending(session, llm(embedder))

    assert (await index_pending(session, llm(embedder))).indexed == 0

    # The fetch updates a changed ad, so updated_at moves past indexed_at. now() is
    # the transaction's start time and the whole test is one transaction: add 1 s.
    later = literal_column("now() + interval '1 second'", DateTime(timezone=True))
    changed = {"description": "Your Profile\n- Go", "updated_at": later}
    await session.execute(update(Job).where(Job.id == job.id).values(**changed))
    await session.commit()
    report = await index_pending(session, llm(embedder))

    assert report.indexed == 1
    contents = (await session.scalars(select(JobChunk.content).order_by(JobChunk.position))).all()
    assert contents[1:] == ["- Go"]  # old chunks replaced, not added to


async def test_one_failing_job_does_not_stop_the_others(session: AsyncSession) -> None:
    await add_job(session, "A-1", EN_AD)
    await add_job(session, "A-2", "Your Profile\n- Broken")

    report = await index_pending(session, llm(WordEmbedder(fail_for="Broken")))

    assert (report.indexed, report.failed) == (1, 1)


async def test_budget_reached_stops_indexing(session: AsyncSession) -> None:
    await add_job(session, "A-1", EN_AD)
    embedder = WordEmbedder()

    report = await index_pending(session, llm(embedder, budget="0"))

    assert report.indexed == 0
    assert report.stopped is not None and "BudgetExceededError" in report.stopped
    assert embedder.calls == 0


async def test_wrong_vector_size_stops_with_a_clear_error(session: AsyncSession) -> None:
    await add_job(session, "A-1", EN_AD)

    report = await index_pending(session, llm(WordEmbedder(dimensions=768)))

    assert report.stopped is not None and "needs a migration" in report.stopped
    assert (await session.scalar(select(func.count()).select_from(JobChunk))) == 0


async def test_vector_search_finds_the_closest_section(session: AsyncSession) -> None:
    await add_job(session, "A-1", EN_AD, language="en")
    await add_job(session, "A-2", DE_AD, language="de")
    await index_pending(session, llm(WordEmbedder()))

    query = word_vector("Kotlin Erfahrung")
    # <=> is cosine distance (0 = same direction); the HNSW index serves ORDER BY ... LIMIT
    nearest = await session.scalar(
        select(JobChunk.content).order_by(JobChunk.embedding.cosine_distance(query)).limit(1)
    )

    assert nearest == "- Erfahrung mit Kotlin und Entwicklungsumgebungen"


async def test_full_text_search_uses_german_stemming_for_german_ads(session: AsyncSession) -> None:
    await add_job(session, "A-1", EN_AD, language="en")
    await add_job(session, "A-2", DE_AD, language="de")
    await index_pending(session, llm(WordEmbedder()))

    # "Entwicklungsumgebung" (singular) finds "Entwicklungsumgebungen" (plural):
    # both reduce to the same German stem
    query = func.websearch_to_tsquery("german", "Entwicklungsumgebung")
    found = (
        await session.scalars(select(JobChunk.content).where(JobChunk.search.op("@@")(query)))
    ).all()

    assert found == ["- Erfahrung mit Kotlin und Entwicklungsumgebungen"]
