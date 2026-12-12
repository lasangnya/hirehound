"""Greenhouse, Lever and Ashby against a fake API: mapping, the Germany filter,
retries, and a whole board run in the test database. No network. The payloads
are synthetic, shaped like each API's documented responses."""

import html
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Board
from api.models import Job, JobSource, RemoteType, RunStatus
from api.sources.boards import BoardError, BoardsClient, in_germany, to_job
from api.sources.fetch import fetch_board

TEXT = (
    "<h2>About the role</h2><p>You will build our Android app with the team and "
    "work with product on what we ship.</p><h3>What you bring</h3>"
    "<ul><li>5+ years of Kotlin</li><li>Jetpack Compose</li></ul>"
)
GREENHOUSE = Board(ats="greenhouse", board="examplecorp", company="Example Corp")
LEVER = Board(ats="lever", board="example", company="Example", eu=True)
ASHBY = Board(ats="ashby", board="Example", company="Example")
KEEP = ["Berlin", "München"]


def greenhouse(id: int, location: str = "Berlin, Germany", **extra: Any) -> dict[str, Any]:
    return {
        "id": id,
        "title": "Android Engineer",
        "absolute_url": f"https://boards.greenhouse.io/examplecorp/jobs/{id}",
        "location": {"name": location},
        "offices": [],
        "content": html.escape(TEXT),  # Greenhouse sends entity-escaped HTML
        "updated_at": "2026-12-10T10:55:28-05:00",
        "language": "en",
    } | extra


def lever(**extra: Any) -> dict[str, Any]:
    return {
        "id": "5ac2-lever",
        "text": "Mobile Engineer",
        "hostedUrl": "https://jobs.eu.lever.co/example/5ac2-lever",
        "categories": {"location": "Munich", "allLocations": ["Munich", "Remote"]},
        "country": "DE",
        "workplaceType": "hybrid",
        "description": "<p>You will build our Android app with the team and product.</p>",
        "lists": [{"text": "Requirements", "content": "<li>Kotlin</li><li>Compose</li>"}],
        "additional": "<p>We offer a good team and the chance to work with you on it.</p>",
        "salaryRange": {"currency": "EUR", "interval": "per-year-salary", "min": 70000,
                        "max": 90000},
        "createdAt": 1765360800000,
    } | extra  # fmt: skip


def ashby(**extra: Any) -> dict[str, Any]:
    return {
        "id": "a1b2-ashby",
        "title": "Platform Engineer",
        "jobUrl": "https://jobs.ashbyhq.com/Example/a1b2-ashby",
        "location": "Remote (EMEA)",
        "secondaryLocations": [],
        "workplaceType": "Remote",
        "isListed": True,
        "descriptionHtml": TEXT,
        "publishedAt": "2026-12-09T16:21:55.393+00:00",
        "compensation": {"summaryComponents": [
            {"compensationType": "EquityPercentage", "interval": "NONE", "minValue": 0.1},
            {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "EUR",
             "minValue": 65000.0, "maxValue": 80000.0},
        ]},
    } | extra  # fmt: skip


def client_for(handler: Any, max_retries: int = 0) -> tuple[BoardsClient, list[float]]:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return BoardsClient(http, max_retries=max_retries, sleep=sleep), sleeps


# --- Mapping


def test_greenhouse_job() -> None:
    mapped = to_job(GREENHOUSE, greenhouse(127817))

    job = mapped.job
    assert (job.source, job.source_id) == (JobSource.GREENHOUSE, "examplecorp/127817")
    assert job.company == "Example Corp"  # from the settings: the list doesn't send it
    assert str(job.url) == "https://boards.greenhouse.io/examplecorp/jobs/127817"
    assert job.description.splitlines()[:3] == [
        "## About the role",
        "You will build our Android app with the team and work with product on what we ship.",
        "## What you bring",
    ]
    assert "<" not in job.description  # text, never HTML
    assert job.language == "en"
    assert job.posted_at is None  # updated_at isn't a posting date
    published = to_job(GREENHOUSE, greenhouse(1, first_published="2026-12-01T09:00:00Z")).job
    assert published.posted_at == datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def test_lever_job_with_lists_and_a_yearly_salary() -> None:
    mapped = to_job(LEVER, lever())

    job = mapped.job
    assert (job.source_id, job.remote, job.location) == ("5ac2-lever", RemoteType.HYBRID,
                                                         "Munich; Remote")  # fmt: skip
    assert "## Requirements\n- Kotlin\n- Compose" in job.description
    assert (job.salary_min, job.salary_max, job.salary_currency) == (70000, 90000, "EUR")
    assert job.posted_at == datetime(2025, 12, 10, 10, 0, tzinfo=UTC)
    assert mapped.countries == ["DE"]


def test_lever_monthly_salary_is_not_stored_as_yearly() -> None:
    salary = {"currency": "EUR", "interval": "per-month-salary", "min": 5000, "max": 6000}
    job = to_job(LEVER, lever(salaryRange=salary)).job
    assert job.salary_min is None and job.salary_currency is None


def test_ashby_job_takes_the_yearly_salary_only() -> None:
    job = to_job(ASHBY, ashby()).job

    assert (job.source_id, job.remote) == ("a1b2-ashby", RemoteType.REMOTE)
    assert (job.salary_min, job.salary_max, job.salary_currency) == (65000, 80000, "EUR")


def test_ashby_without_an_id_uses_the_url_and_unlisted_jobs_are_refused() -> None:
    posting = ashby()
    del posting["id"]
    assert to_job(ASHBY, posting).job.source_id == "a1b2-ashby"
    with pytest.raises(ValueError, match="not listed"):
        to_job(ASHBY, ashby(isListed=False))


def test_a_job_without_text_is_refused() -> None:
    with pytest.raises(ValueError):
        to_job(GREENHOUSE, greenhouse(1, content=""))


# --- Which jobs are kept


@pytest.mark.parametrize(
    ("places", "countries", "remote", "kept"),
    [
        (["Berlin, Germany"], [], RemoteType.UNKNOWN, True),
        (["München"], [], RemoteType.ON_SITE, True),  # a place from the settings
        (["Hamburg"], ["DE"], RemoteType.UNKNOWN, True),  # the country code decides
        (["Amsterdam"], ["Germany"], RemoteType.UNKNOWN, True),  # Ashby: a secondary address
        (["London", "Paris"], ["GB"], RemoteType.ON_SITE, False),
        (["Remote"], [], RemoteType.REMOTE, True),
        ([], [], RemoteType.REMOTE, True),
        (["Remote (EMEA)"], [], RemoteType.REMOTE, True),
        (["Remote - Europe"], [], RemoteType.UNKNOWN, True),
        (["Remote - US"], [], RemoteType.REMOTE, False),
        (["New York"], [], RemoteType.REMOTE, False),
        (["Neuberlin Lane, Ohio"], [], RemoteType.UNKNOWN, False),  # whole words only
    ],
)
def test_in_germany(
    places: list[str], countries: list[str], remote: RemoteType, kept: bool
) -> None:
    assert in_germany(places, countries, remote, KEEP) is kept


# --- The client


async def test_each_board_is_one_request_to_its_api() -> None:
    seen: list[httpx2.URL] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.url)
        body = [lever()] if "lever" in request.url.host else {"jobs": [{"id": 1}]}
        return httpx2.Response(200, json=body)

    client, _ = client_for(handler)
    for board in (GREENHOUSE, LEVER, ASHBY):
        assert len(await client.postings(board)) == 1

    assert [str(url) for url in seen] == [
        "https://boards-api.greenhouse.io/v1/boards/examplecorp/jobs?content=true",
        "https://api.eu.lever.co/v0/postings/example?mode=json",
        "https://api.ashbyhq.com/posting-api/job-board/Example?includeCompensation=true",
    ]


async def test_server_errors_are_retried_and_a_wrong_board_is_not() -> None:
    answers = iter([503, 200])

    def flaky(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(next(answers), json={"jobs": []})

    client, sleeps = client_for(flaky, max_retries=2)
    assert await client.postings(GREENHOUSE) == []
    assert sleeps[1:] == [1.0]  # the first entry is the polite pause

    client, _ = client_for(lambda request: httpx2.Response(404, json={}), max_retries=2)
    with pytest.raises(BoardError, match="404"):
        await client.postings(GREENHOUSE)


def test_board_names_that_could_change_the_path_are_refused() -> None:
    for bad in ("../admin", "a/b", "a?x=1", ""):
        with pytest.raises(ValueError):
            Board(ats="greenhouse", board=bad, company="X")


# --- A whole board run


async def run(session: AsyncSession, postings: list[dict[str, Any]]) -> Any:
    client, _ = client_for(lambda request: httpx2.Response(200, json={"jobs": postings}))
    return await fetch_board(session, client, GREENHOUSE, keep_places=KEEP, english_only=False)


async def test_a_board_run_keeps_german_jobs_and_logs_the_run(session: AsyncSession) -> None:
    result = await run(
        session,
        [greenhouse(1), greenhouse(2, location="San Francisco"), greenhouse(3, content=""),
         greenhouse(4, location="Remote - Germany")],
    )  # fmt: skip

    assert result.status is RunStatus.OK
    assert (result.fetched, result.new, result.skipped, result.failed) == (4, 2, 1, 1)
    assert result.query["board"] == "examplecorp"
    ids = (await session.scalars(select(Job.source_id).order_by(Job.source_id))).all()
    assert ids == ["examplecorp/1", "examplecorp/4"]


async def test_unchanged_jobs_are_not_written_again(session: AsyncSession) -> None:
    await run(session, [greenhouse(1), greenhouse(2)])

    # Only the payload's timestamp moved for job 1; job 2's title changed
    newer = "2026-12-11T09:00:00-05:00"
    result = await run(session, [greenhouse(1, updated_at=newer), greenhouse(2, title="Lead")])

    assert (result.new, result.updated, result.unchanged) == (0, 1, 1)
    session.expire_all()
    jobs = {j.source_id: j for j in (await session.scalars(select(Job))).all()}
    # Not written at all (so updated_at, the index and the cached verdict stay as
    # they were): the stored payload is still the first one
    assert jobs["examplecorp/1"].raw["updated_at"] == "2026-12-10T10:55:28-05:00"
    assert jobs["examplecorp/2"].title == "Lead"


async def test_a_failing_board_marks_its_run_as_error(session: AsyncSession) -> None:
    client, _ = client_for(lambda request: httpx2.Response(404, json={}))

    result = await fetch_board(session, client, GREENHOUSE, keep_places=KEEP, english_only=False)

    assert result.status is RunStatus.ERROR and "404" in (result.error or "")
