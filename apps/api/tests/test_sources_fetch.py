"""A whole fetch run against the fake API and the test database."""

from typing import Any

import httpx2
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models import IngestRun, Job, RunStatus
from api.sources.bundesagentur import _Details, to_job
from api.sources.fetch import SearchQuery, fetch_bundesagentur
from api.sources.store import upsert_job
from tests.ba_samples import GERMAN_TEXT, ad, client_for, details, fake_api, search_page

QUERY = SearchQuery(
    terms=["Full Stack AI Engineer"],
    location=None,
    radius_km=50,
    days=1,
    max_per_term=100,
    english_only=False,
)


async def run(
    session: AsyncSession, ads: list[dict[str, Any]], found: dict[str, Any], **query: Any
) -> IngestRun:
    """One fetch where search returns `ads` and details come from `found`."""
    client, _ = client_for(fake_api([search_page(ads)], found), max_retries=0)
    return await fetch_bundesagentur(session, client, SearchQuery(**(vars(QUERY) | query)))


async def test_new_jobs_are_stored_and_the_run_is_logged(session: AsyncSession) -> None:
    result = await run(
        session,
        [ad("A-1"), ad("A-2"), ad("A-3")],
        {"A-1": details("A-1"), "A-2": details("A-2", text=GERMAN_TEXT), "A-3": 500},
    )

    assert result.status is RunStatus.OK
    assert (result.fetched, result.new, result.failed) == (3, 2, 1)
    assert result.finished_at is not None
    jobs = (await session.scalars(select(Job).order_by(Job.source_id))).all()
    assert [(j.source_id, j.language) for j in jobs] == [("A-1", "en"), ("A-2", "de")]


async def test_second_run_skips_unchanged_ads_and_updates_changed_ones(
    session: AsyncSession,
) -> None:
    found = {"A-1": details("A-1"), "A-2": details("A-2")}
    await run(session, [ad("A-1"), ad("A-2")], found)

    changed = "2026-12-08T09:00:00.000"
    found["A-2"] = details("A-2", aenderungsdatum=changed, stellenangebotsTitel="New title")
    result = await run(session, [ad("A-1"), ad("A-2", aenderungsdatum=changed)], found)

    assert (result.new, result.updated, result.unchanged) == (0, 1, 1)
    titles = (await session.scalars(select(Job.title).order_by(Job.source_id))).all()
    assert titles[1] == "New title"


async def test_english_only_skips_other_languages(session: AsyncSession) -> None:
    found = {"A-1": details("A-1"), "A-2": details("A-2", text=GERMAN_TEXT)}

    result = await run(session, [ad("A-1"), ad("A-2")], found, english_only=True)

    assert (result.new, result.skipped) == (1, 1)


async def test_same_ad_for_two_terms_is_handled_once(session: AsyncSession) -> None:
    result = await run(session, [ad("A-1")], {"A-1": details("A-1")}, terms=["AI", "Full Stack"])

    assert (result.fetched, result.new) == (1, 1)


async def test_failed_search_marks_the_run_as_error(session: AsyncSession) -> None:
    def broken(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(403)

    client, _ = client_for(broken, max_retries=0)
    result = await fetch_bundesagentur(session, client, QUERY)

    assert result.status is RunStatus.ERROR
    assert result.error is not None and "403" in result.error


async def test_upsert_reports_insert_then_update(session: AsyncSession) -> None:
    job = to_job(_Details.model_validate(details("A-1")))
    assert await upsert_job(session, job) is True
    assert await upsert_job(session, job.model_copy(update={"title": "Changed"})) is False
    assert (await session.scalar(select(Job.title))) == "Changed"
