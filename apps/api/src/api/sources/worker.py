"""Local scheduler: fetch jobs at start-up, then every day at a set time.

    uv run python -m api.sources.worker      (Docker Compose runs this)

Settings: HIREHOUND_JOBS_FETCH_AT (default 07:00), HIREHOUND_JOBS_TIMEZONE
(default Europe/Berlin), HIREHOUND_JOBS_FETCH_ON_START (default true).
In the cloud this loop isn't used: Cloud Scheduler starts `api.sources.fetch`.
"""

import asyncio
import logging
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from api.config import get_settings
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
        await _fetch_safely()
    while True:
        when = next_run(datetime.now(timezone), settings.jobs_fetch_at, timezone)
        wait_s = (when.astimezone(UTC) - datetime.now(UTC)).total_seconds()
        logger.info("next fetch at %s (in %.1f h)", when.isoformat(), wait_s / 3600)
        await asyncio.sleep(max(wait_s, 0))
        await _fetch_safely()


async def _fetch_safely() -> None:
    """A failed run (API down, database restarting) must not stop the worker:
    log it and try again at the next scheduled time."""
    try:
        await run_once(get_settings())
    except Exception:
        logger.exception("fetch crashed; will try again at the next scheduled time")


if __name__ == "__main__":
    log_format = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=log_format)
    asyncio.run(main())
