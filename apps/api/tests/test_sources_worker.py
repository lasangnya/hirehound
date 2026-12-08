from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from api.config import Settings
from api.sources.worker import next_run

BERLIN = ZoneInfo("Europe/Berlin")
SEVEN = time(7, 0)


def test_later_today_when_before_the_time() -> None:
    now = datetime(2026, 12, 8, 6, 30, tzinfo=BERLIN)
    assert next_run(now, SEVEN, BERLIN) == datetime(2026, 12, 8, 7, 0, tzinfo=BERLIN)


def test_tomorrow_when_the_time_has_passed() -> None:
    now = datetime(2026, 12, 8, 7, 0, tzinfo=BERLIN)  # exactly now counts as passed
    assert next_run(now, SEVEN, BERLIN) == datetime(2026, 12, 9, 7, 0, tzinfo=BERLIN)


def test_uses_the_local_date_not_utc() -> None:
    # 23:30 UTC on Dec 8 is already 00:30 on Dec 9 in Berlin
    now = datetime(2026, 12, 8, 23, 30, tzinfo=UTC)
    assert next_run(now, SEVEN, BERLIN) == datetime(2026, 12, 9, 7, 0, tzinfo=BERLIN)


def test_stays_at_seven_across_daylight_saving() -> None:
    # Clocks go forward on 2027-03-28: that night is only 23 hours long
    now = datetime(2027, 3, 27, 7, 0, tzinfo=BERLIN)
    result = next_run(now, SEVEN, BERLIN)
    assert result.hour == 7
    # Subtract in UTC: same-tzinfo subtraction would say 24 h (wall clock)
    assert (result.astimezone(UTC) - now.astimezone(UTC)).total_seconds() == 23 * 3600


def test_unknown_timezone_fails_at_startup() -> None:
    with pytest.raises(ValidationError, match="unknown timezone 'Berlin'"):
        Settings(database_url="postgresql+psycopg://x@localhost/x", jobs_timezone="Berlin")
