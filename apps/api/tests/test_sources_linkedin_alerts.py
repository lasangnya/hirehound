"""LinkedIn alert emails: parsing, the Gmail client, a whole run in the test
database, and leads in the app (kept out of matching, promoted by a clip)."""

from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.matching.indexing import index_pending
from api.models import Job, JobSource, RemoteType, RunStatus
from api.sources.clip import ClipIn, clip_to_job
from api.sources.fetch import fetch_linkedin_alerts
from api.sources.gmail import GmailClient, GmailCredentials, GmailError
from api.sources.linkedin_alerts import card_to_job, parse_alert
from api.sources.store import promote_lead, upsert_job
from tests.linkedin_samples import NOT_AN_ALERT, SEPARATE_LINKS, WHOLE_CARD, fake_gmail
from tests.test_matching_indexing import WordEmbedder
from tests.test_matching_indexing import llm as embedding_llm
from tests.test_routes_matches import AUTH, get, overrides

__all__ = ["overrides"]  # a fixture: imported so pytest finds it here

CREDENTIALS = GmailCredentials(
    client_id="id.apps.googleusercontent.com",
    client_secret=SecretStr("client-secret"),
    refresh_token=SecretStr("1//refresh"),
)


def gmail(handler: Any) -> GmailClient:
    async def no_sleep(seconds: float) -> None:
        pass

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return GmailClient(CREDENTIALS, http, max_retries=1, sleep=no_sleep)


# --- Parsing


def test_cards_with_a_linked_title() -> None:
    cards = parse_alert(SEPARATE_LINKS)

    assert [(c.job_number, c.lines) for c in cards] == [
        ("4100000001", ["Android Engineer", "Example Mobility GmbH · Berlin, Germany (Hybrid)",
                        "Actively recruiting"]),
        ("4100000002", ["Senior Kotlin Developer",
                        "Beispiel AG · München, Bayern, Deutschland (Remote)"]),
    ]  # fmt: skip
    # The header (before the first job) and the footer (after other links) are left out


def test_a_whole_card_in_one_link() -> None:
    (card,) = parse_alert(WHOLE_CARD)

    assert card.lines == ["Mobile Engineer (Kotlin Multiplatform)", "Sample Health",
                          "Hamburg, Germany"]  # fmt: skip


def test_no_cards_in_other_mail() -> None:
    assert parse_alert(NOT_AN_ALERT) == []


def test_a_card_becomes_a_lead_with_the_clip_id() -> None:
    first, second = parse_alert(SEPARATE_LINKS)
    received = datetime(2025, 12, 11, 8, 0, tzinfo=UTC)

    lead = card_to_job(first, message_id="m1", received=received)
    assert lead.source is JobSource.LINKEDIN_EMAIL
    assert (lead.title, lead.company, lead.location, lead.remote) == (
        "Android Engineer", "Example Mobility GmbH", "Berlin, Germany", RemoteType.HYBRID
    )  # fmt: skip
    # The same id and URL a clip of this job gets: that's how a clip finds its lead
    clip = clip_to_job(ClipIn(url="https://www.linkedin.com/jobs/view/4100000001/?trk=x",
                              title="Android Engineer", company="Example Mobility GmbH",
                              text="An ad. " * 30))  # fmt: skip
    assert (lead.source_id, lead.url) == (clip.source_id, clip.url)
    assert lead.raw == {"message_id": "m1", "lines": first.lines, "notes": ["Actively recruiting"]}
    assert card_to_job(second, message_id="m1", received=None).remote is RemoteType.REMOTE

    (whole,) = parse_alert(WHOLE_CARD)
    assert card_to_job(whole, message_id="m2", received=None).company == "Sample Health"


# --- The Gmail client


async def test_messages_in_the_label_are_read_page_by_page() -> None:
    handler, requests = fake_gmail({"m1": SEPARATE_LINKS, "m2": WHOLE_CARD})
    client = gmail(handler)

    label = await client.label_id("linkedin JOB alerts")  # names match without case
    messages = [m async for m in client.messages(label, days=7, limit=10)]

    assert [m.id for m in messages] == ["m1", "m2"]
    assert messages[0].html() == SEPARATE_LINKS  # the HTML part, decoded
    listing = next(r for r in requests if r.url.path.endswith("/messages"))
    assert dict(listing.url.params) == {"labelIds": "Label_7", "q": "newer_than:7d",
                                        "maxResults": "100"}  # fmt: skip
    tokens = [r for r in requests if r.url.host == "oauth2.googleapis.com"]
    assert len(tokens) == 1  # one access token for the whole run
    assert all(r.method == "GET" for r in requests if r.url.host == "gmail.googleapis.com")


async def test_a_refused_refresh_token_says_what_to_do_without_the_secret() -> None:
    handler, _ = fake_gmail({}, token_status=400)

    with pytest.raises(GmailError, match="gmail_auth") as raised:
        await gmail(handler).label_id("LinkedIn job alerts")
    assert "1//refresh" not in str(raised.value) and "client-secret" not in str(raised.value)


async def test_an_unknown_label_is_an_error() -> None:
    handler, _ = fake_gmail({})
    with pytest.raises(GmailError, match="no Gmail label"):
        await gmail(handler).label_id("Jobs")


# --- A whole run


async def run(session: AsyncSession, messages: dict[str, str]) -> Any:
    handler, _ = fake_gmail(messages)
    return await fetch_linkedin_alerts(
        session, gmail(handler), label="LinkedIn job alerts", days=7, limit=50
    )


async def test_alerts_become_leads_once(session: AsyncSession) -> None:
    result = await run(session, {"m1": SEPARATE_LINKS, "m2": WHOLE_CARD, "m3": NOT_AN_ALERT})

    assert result.status is RunStatus.OK
    assert (result.fetched, result.new, result.failed) == (3, 3, 1)  # m3 has no jobs
    jobs = (await session.scalars(select(Job).order_by(Job.source_id))).all()
    assert {j.source for j in jobs} == {JobSource.LINKEDIN_EMAIL}
    assert jobs[0].posted_at == datetime(2025, 12, 11, 8, 0, tzinfo=UTC)  # the email's date

    again = await run(session, {"m4": SEPARATE_LINKS})  # the same jobs in a later alert
    assert (again.new, again.unchanged) == (0, 2)


async def test_a_clipped_job_is_not_made_a_lead_again(session: AsyncSession) -> None:
    clip = ClipIn(url="https://www.linkedin.com/jobs/view/4100000001/", title="Android Engineer",
                  company="Example Mobility GmbH", text="An ad. " * 30)  # fmt: skip
    await upsert_job(session, clip_to_job(clip))
    await session.commit()

    result = await run(session, {"m1": SEPARATE_LINKS})

    assert (result.new, result.skipped) == (1, 1)


# --- Leads in the app


async def test_a_clip_turns_the_lead_into_a_full_job(session: AsyncSession) -> None:
    await run(session, {"m1": SEPARATE_LINKS})
    lead = await session.scalar(select(Job).where(Job.title == "Android Engineer"))
    assert lead is not None
    lead_id = lead.id

    clip = clip_to_job(ClipIn(url="https://www.linkedin.com/jobs/view/4100000001/?trk=a",
                              title="Android Engineer", company="Example Mobility GmbH",
                              text="The full ad, as the page showed it. " * 10))  # fmt: skip
    assert await promote_lead(session, clip)
    await upsert_job(session, clip)
    await session.commit()

    session.expire_all()
    rows = (await session.scalars(select(Job).where(Job.title == "Android Engineer"))).all()
    assert [(j.id, j.source) for j in rows] == [(lead_id, JobSource.CLIP)]  # one row, same id
    assert rows[0].description.startswith("The full ad")


async def test_leads_are_listed_and_kept_out_of_verdicts_and_the_agent(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    await run(session, {"m1": SEPARATE_LINKS})

    leads = (await get("/leads", AUTH)).json()
    assert [(lead["title"], lead["notes"]) for lead in leads] == [
        ("Android Engineer", ["Actively recruiting"]), ("Senior Kotlin Developer", []),
    ]  # fmt: skip
    job_id = leads[0]["job_id"]
    verdict = await get(f"/jobs/{job_id}/verdict", AUTH)
    assert verdict.status_code == 409 and "clip the ad first" in verdict.json()["detail"]

    transport = httpx2.ASGITransport(app=__import__("api.main").main.app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        started = await http.post(f"/jobs/{job_id}/agent-runs", headers=AUTH)
    assert started.status_code == 409


async def test_leads_are_not_indexed(session: AsyncSession) -> None:
    await run(session, {"m1": SEPARATE_LINKS})

    report = await index_pending(session, embedding_llm(WordEmbedder()))

    assert report.indexed == 0  # nothing to embed: no ad text, so no matching
