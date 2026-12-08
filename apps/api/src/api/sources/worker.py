"""Local scheduler: fetch and index jobs at start-up, then every day at a set time.

    uv run python -m api.sources.worker      (Docker Compose runs this)

Settings: HIREHOUND_JOBS_FETCH_AT (default 07:00), HIREHOUND_JOBS_TIMEZONE
(default Europe/Berlin), HIREHOUND_JOBS_FETCH_ON_START (default true).
In the cloud this loop isn't used: Cloud Scheduler starts the same steps.
"""

import asyncio
import logging
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from api.config import get_settings
from api.matching.indexing import index_once
from api.sources.fetch import run_once

logger = logging.getLogger(__name__)


def next_run(now: datetime, at: time, timezone: ZoneInfo) -> datetime:
    """The next `at` o'clock in `timezone` after `now` (a timezone-aware time).

    Computed on the local calendar, so 07:00 stays 07:00 across daylight
    saving changes (the gap is then 23 or 25 hours, not always 24).
    Careful: subtract datetimes in UTC. Python subtracts two datetimes with the
    same tzinfo by wall clock, ignoring the offset change.
    """
    local_now = now.astimezone(timezone)
    candidate = datetime.combine(local_now.date(), at, tzinfo=timezone)
    if candidate <= local_now:
        candidate = datetime.combine(local_now.date() + timedelta(days=1), at, tzinfo=timezone)
    return candidate


async def main() -> None:
    settings = get_settings()
    timezone = ZoneInfo(settings.jobs_timezone)
    if settings.jobs_fetch_on_start:
        await _refresh()
    while True:
        when = next_run(datetime.now(timezone), settings.jobs_fetch_at, timezone)
        wait_s = (when.astimezone(UTC) - datetime.now(UTC)).total_seconds()
        logger.info("next fetch at %s (in %.1f h)", when.isoformat(), wait_s / 3600)
        await asyncio.sleep(max(wait_s, 0))
        await _refresh()


async def _refresh() -> None:
    """Fetch new jobs, then build chunks and embeddings for new and changed ones.

    A failure (API down, no LLM key, database restarting) must not stop the
    worker: it's logged and retried at the next scheduled time. Indexing runs
    even if the fetch failed, to catch up on jobs left over from earlier runs."""
    settings = get_settings()
    try:
        await run_once(settings)
    except Exception:
        logger.exception("fetch crashed; will try again at the next scheduled time")
    try:
        await index_once(settings)
    except Exception:
        logger.exception("indexing crashed; will try again at the next scheduled time")


if __name__ == "__main__":
    log_format = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=log_format)
    asyncio.run(main())
