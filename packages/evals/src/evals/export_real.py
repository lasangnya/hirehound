"""Snapshot the user's jobs and active CV into a real eval set (gitignored).

    uv run python -m evals.export_real              to data/evals/real

Writes jobs/<id>.md for every job in the database, cv.json from the active
profile and set.json from the match settings in .env. A snapshot, because the
database keeps changing (ads are updated, new ones arrive) while an eval set
must stay the same between runs to compare scores. Run it again to add new
jobs: existing ads and every label in labels.csv are kept.

Labels: label each new job in labels.csv (applied, interview, rejected or
skipped); `uv run python -m evals.check data/evals/real` lists what's missing.
"""

import argparse
import asyncio
import hashlib
import re
import sys
from pathlib import Path

from api.config import REPO_ROOT, get_settings
from api.db import get_sessionmaker
from api.matching.search import load_active_cv
from api.models import Job
from sqlalchemy import select

from evals.dataset import EvalJob, FilterSettings, SetInfo, write_job, write_set_info

DEFAULT_FOLDER = REPO_ROOT / "data" / "evals" / "real"


def job_id(job: Job) -> str:
    """Readable and stable: the title as a slug, plus a short hash of the job's
    identity at its source (two ads can share a title)."""
    slug = re.sub(r"[^a-z0-9]+", "-", job.title.casefold()).strip("-")[:40].strip("-")
    digest = hashlib.sha256(f"{job.source}:{job.source_id}".encode()).hexdigest()[:6]
    return f"{slug or 'job'}-{digest}"


async def export(folder: Path) -> int:
    settings = get_settings()
    async with get_sessionmaker()() as session:
        cv = await load_active_cv(session)
        if cv is None:
            print("No active profile: import your CV first (python -m api.cv.import_cv).")
            return 1
        jobs = list(await session.scalars(select(Job).order_by(Job.created_at)))

    jobs_folder = folder / "jobs"
    jobs_folder.mkdir(parents=True, exist_ok=True)
    info = SetInfo(
        name="real",
        description="The user's own jobs and labels (snapshot of the database).",
        filters=FilterSettings(
            locations=list(settings.match_locations),
            remote_ok=settings.match_remote_ok,
            years_tolerance=settings.match_years_tolerance,
            german_level=settings.match_german_level,
        ),
    )
    write_set_info(folder, info, cv)

    added = 0
    for job in jobs:
        eval_job = EvalJob(
            id=job_id(job),
            title=job.title,
            company=job.company,
            location=job.location,
            remote=job.remote,
            language=job.language,
            url=job.url,  # a str; Pydantic validates it into an HttpUrl
            description=job.description,
        )
        if not (jobs_folder / f"{eval_job.id}.md").exists():
            write_job(jobs_folder, eval_job)
            added += 1
    print(f"{len(jobs)} jobs in the database, {added} new in {jobs_folder}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Snapshot jobs and CV into a real eval set.")
    parser.add_argument("folder", nargs="?", type=Path, default=DEFAULT_FOLDER)
    sys.exit(asyncio.run(export(parser.parse_args().folder)))
