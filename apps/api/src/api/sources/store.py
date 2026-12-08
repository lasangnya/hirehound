"""Saving jobs: insert new ones, update the ones we already have (upsert)."""

from sqlalchemy import Boolean, func, literal_column
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.models import Job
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
