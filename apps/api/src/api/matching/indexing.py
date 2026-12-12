"""Build the search index for jobs: chunks + embeddings in job_chunks.

    uv run python -m api.matching.indexing           new and changed jobs
    uv run python -m api.matching.indexing --all     re-index every job

A job needs indexing when `indexed_at` is empty or older than `updated_at`
(the fetch updates a job when its ad changes). The worker runs this after
every fetch.
"""

import argparse
import asyncio
import logging
import sys
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings, get_settings
from api.db import get_sessionmaker
from api.llm import (
    BudgetExceededError,
    ConfigLlmError,
    LlmClient,
    LlmError,
    Purpose,
    build_llm_client,
)
from api.matching.chunking import chunk_ad, embedding_text
from api.models import EMBEDDING_DIMENSIONS, Job, JobChunk, JobSource

logger = logging.getLogger(__name__)


@dataclass
class IndexReport:
    indexed: int = 0
    chunks: int = 0
    failed: int = 0
    input_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    stopped: str | None = None  # why it stopped early (budget, config)
    failed_ids: list[uuid.UUID] = field(default_factory=list)


async def index_job(session: AsyncSession, llm: LlmClient, job: Job) -> tuple[int, int, Decimal]:
    """Replace the job's chunks with fresh ones (one embeddings call for all of
    them). Returns (chunks, input tokens, cost). The caller commits."""
    chunks = chunk_ad(job.title, job.company, job.location, job.description)
    result = await llm.embed(Purpose.EMBED_JOB, [embedding_text(c, job.title) for c in chunks])
    if result.vectors and len(result.vectors[0]) != EMBEDDING_DIMENSIONS:
        raise ConfigLlmError(
            f"{result.model} returns {len(result.vectors[0])} numbers per vector, but the "
            f"database column holds {EMBEDDING_DIMENSIONS}: a new model needs a migration"
        )

    await session.execute(delete(JobChunk).where(JobChunk.job_id == job.id))
    session.add_all(
        JobChunk(
            job_id=job.id,
            position=position,
            section=chunk.section,
            heading=chunk.heading,
            content=chunk.content,
            language=job.language,
            embedding=vector,
            embedding_model=result.model,
        )
        for position, (chunk, vector) in enumerate(zip(chunks, result.vectors, strict=True))
    )
    # The database's clock, like updated_at, so the two compare correctly
    await session.execute(update(Job).where(Job.id == job.id).values(indexed_at=func.now()))
    await session.flush()
    return len(chunks), result.input_tokens, result.cost_usd


async def index_pending(session: AsyncSession, llm: LlmClient, limit: int = 500) -> IndexReport:
    """Index jobs that are new or changed since their last indexing, newest
    first. Each job is committed on its own. Stops early when the budget is
    used up or the setup is wrong (every further call would fail the same way)."""
    pending = await session.scalars(
        select(Job.id)
        .where(or_(Job.indexed_at.is_(None), Job.indexed_at < Job.updated_at))
        # Leads from LinkedIn alerts have no ad text: nothing to match until clipped
        .where(Job.source != JobSource.LINKEDIN_EMAIL)
        .order_by(Job.posted_at.desc().nulls_last())
        .limit(limit)
    )
    report = IndexReport()
    for job_id in pending.all():
        job = await session.get_one(Job, job_id)
        try:
            chunks, tokens, cost = await index_job(session, llm, job)
        except (BudgetExceededError, ConfigLlmError) as error:
            await session.rollback()
            report.stopped = f"{type(error).__name__}: {error}"
            break
        except LlmError as error:
            await session.rollback()
            logger.warning("indexing job %s failed: %s", job_id, error)
            report.failed += 1
            report.failed_ids.append(job_id)
            continue
        await session.commit()
        report.indexed += 1
        report.chunks += chunks
        report.input_tokens += tokens
        report.cost_usd += cost
    return report


async def index_once(settings: Settings) -> IndexReport:
    """Index pending jobs with the configured LLM. Used by the worker and main()."""
    async with get_sessionmaker()() as session:
        report = await index_pending(session, build_llm_client(settings))
    logger.info(
        "indexing: %d jobs (%d chunks), %d failed, %d tokens, $%s",
        report.indexed, report.chunks, report.failed, report.input_tokens, report.cost_usd,
    )  # fmt: skip
    if report.stopped:
        logger.error("indexing stopped: %s", report.stopped)
    return report


async def main(reindex_all: bool) -> int:
    settings = get_settings()
    if reindex_all:
        async with get_sessionmaker()() as session:
            await session.execute(update(Job).values(indexed_at=None))
            await session.commit()
    report = await index_once(settings)
    return 1 if report.stopped or report.failed else 0


if __name__ == "__main__":
    args = argparse.ArgumentParser(description="Build chunks and embeddings for jobs.")
    args.add_argument("--all", action="store_true", help="re-index every job")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        sys.exit(asyncio.run(main(args.parse_args().all)))
    except ConfigLlmError as error:  # e.g. no API key: a clear message, not a traceback
        sys.exit(f"indexing failed: {error}")
