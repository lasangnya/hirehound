"""Fetch fresh jobs from the Bundesagentur and store them. One run per call.

    uv run python -m api.sources.fetch

What to search for comes from settings (HIREHOUND_JOBS_* in .env). Each run is
logged in ingest_runs: fetched, new, updated, unchanged, skipped, failed.
"""

import asyncio
import logging
import sys
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings, get_settings
from api.db import get_sessionmaker
from api.models import IngestRun, Job, JobSource, RunStatus
from api.sources.bundesagentur import BundesagenturClient, BundesagenturError, to_job
from api.sources.store import upsert_job

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SearchQuery:
    terms: list[str]
    location: str | None
    radius_km: int
    days: int
    max_per_term: int
    english_only: bool

    @classmethod
    def from_settings(cls, settings: Settings) -> "SearchQuery":
        return cls(
            terms=settings.jobs_search_terms,
            location=settings.jobs_location,
            radius_km=settings.jobs_radius_km,
            days=settings.jobs_posted_within_days,
            max_per_term=settings.jobs_max_per_term,
            english_only=settings.jobs_english_only,
        )


async def fetch_bundesagentur(
    session: AsyncSession, client: BundesagenturClient, query: SearchQuery
) -> IngestRun:
    """Search, fetch details for new or changed ads, filter, upsert. Each job is
    committed on its own, so one bad ad (or a crash) doesn't lose the others."""
    run = IngestRun(source=JobSource.BUNDESAGENTUR, status=RunStatus.RUNNING, query=asdict(query))
    run.fetched = run.new = run.updated = run.unchanged = run.skipped = run.failed = 0
    session.add(run)
    await session.commit()

    seen: set[str] = set()  # the same ad can match several terms
    try:
        for term in query.terms:
            ads = client.search(
                term,
                location=query.location,
                radius_km=query.radius_km,
                days=query.days,
                limit=query.max_per_term,
            )
            async for ad in ads:
                if ad.referenznummer in seen:
                    continue
                seen.add(ad.referenznummer)
                run.fetched += 1

                stored_change = await _stored_change_date(session, ad.referenznummer)
                if stored_change is not None and stored_change == ad.aenderungsdatum:
                    run.unchanged += 1  # no need to download the details again
                    continue
                try:
                    job = to_job(await client.details(ad.referenznummer))
                except (BundesagenturError, ValueError) as error:
                    # ValueError covers pydantic's ValidationError (bad or missing fields)
                    logger.warning("skipping ad %s: %s", ad.referenznummer, error)
                    run.failed += 1
                    continue
                if query.english_only and job.language != "en":
                    run.skipped += 1
                    continue
                if await upsert_job(session, job):
                    run.new += 1
                else:
                    run.updated += 1
                await session.commit()
    except BundesagenturError as error:  # the search itself failed
        run.status, run.error = RunStatus.ERROR, str(error)
    else:
        run.status = RunStatus.OK
    run.finished_at = func.now()
    await session.commit()
    await session.refresh(run)
    return run


async def _stored_change_date(session: AsyncSession, refnr: str) -> str | None:
    return await session.scalar(
        select(Job.raw["aenderungsdatum"].astext).where(
            Job.source == JobSource.BUNDESAGENTUR, Job.source_id == refnr
        )
    )


async def main() -> int:
    query = SearchQuery.from_settings(get_settings())
    async with BundesagenturClient() as client, get_sessionmaker()() as session:
        run = await fetch_bundesagentur(session, client, query)
    print(
        f"bundesagentur {run.status}: {run.fetched} fetched, {run.new} new, "
        f"{run.updated} updated, {run.unchanged} unchanged, {run.skipped} skipped "
        f"(not English), {run.failed} failed"
    )
    if run.error:
        print(f"error: {run.error}", file=sys.stderr)
    return 0 if run.status is RunStatus.OK else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(asyncio.run(main()))
