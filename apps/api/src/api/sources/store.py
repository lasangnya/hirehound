"""Saving jobs: insert new ones, update the ones we already have (upsert)."""

from typing import Literal

from sqlalchemy import Boolean, func, literal_column, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models import Job, JobSource
from api.sources.schema import JobIn


async def upsert_job(session: AsyncSession, job: JobIn) -> bool:
    """Insert or update by (source, source_id) in one statement. True if new.

    INSERT ... ON CONFLICT DO UPDATE is atomic in Postgres, so two fetches
    running at once can't create duplicates (a "select, then insert" could).
    """
    values = job.model_dump(mode="json")
    values["posted_at"] = job.posted_at  # keep the datetime, not its JSON string
    insert_new = insert(Job).values(**values)
    keys = values.keys() - {"source", "source_id"}
    changed = {key: insert_new.excluded[key] for key in keys}
    upsert = insert_new.on_conflict_do_update(
        constraint="uq_jobs_source_source_id",
        set_=changed | {"updated_at": func.now()},
    ).returning(
        # Postgres trick: xmax is 0 for a freshly inserted row, non-zero when updated
        literal_column("(xmax = 0)", Boolean).label("inserted")
    )
    return bool((await session.execute(upsert)).scalar_one())


# The fields that make up a job's content. `raw` isn't one: a source can
# change its payload (a new timestamp, a field order) without changing the ad.
_CONTENT = ("url", "title", "company", "location", "remote", "language", "seniority",
            "salary_min", "salary_max", "salary_currency", "posted_at", "description")  # fmt: skip


async def save_job(session: AsyncSession, job: JobIn) -> Literal["new", "updated", "unchanged"]:
    """Upsert, but only if the ad is new or its content changed.

    For sources that send every open job on every run (the job boards). Writing
    an unchanged job would bump updated_at, and that means work and money:
    the job is chunked and embedded again, and its cached fit verdict expires.
    """
    stored = await session.scalar(
        select(Job).where(Job.source == job.source, Job.source_id == job.source_id)
    )
    if stored is not None:
        incoming = job.model_dump(include=set(_CONTENT))
        incoming["url"] = str(job.url)
        if all(getattr(stored, name) == incoming[name] for name in _CONTENT):
            return "unchanged"
    return "new" if await upsert_job(session, job) else "updated"


async def promote_lead(session: AsyncSession, job: JobIn) -> bool:
    """A clip of a job that is a lead from a LinkedIn alert (same "linkedin:<n>"
    id) turns that lead into the clipped job, so it stays one row (and keeps
    its id, so links to it still work). Call before upserting the clip.
    True if a lead was promoted: for the user, the ad is saved for the first time."""
    if job.source is not JobSource.CLIP:
        return False
    lead = await session.scalar(
        select(Job).where(Job.source == JobSource.LINKEDIN_EMAIL, Job.source_id == job.source_id)
    )
    clipped = await session.scalar(
        select(Job.id).where(Job.source == JobSource.CLIP, Job.source_id == job.source_id)
    )
    if lead is None or clipped is not None:
        return False
    lead.source = JobSource.CLIP  # the upsert then finds it and fills in the ad
    await session.flush()
    return True
