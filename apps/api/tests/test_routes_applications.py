"""The tracker over HTTP: listing applications, reading their documents, and
moving them along, with the applied date kept consistent with the status."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx2
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import app
from api.models import Application, ApplicationStatus, Match
from tests.test_agent_loop import setup
from tests.test_routes_matches import AUTH, get, overrides

__all__ = ["overrides"]  # a fixture: imported so pytest finds it here


async def patch(
    path: str, body: dict[str, Any], headers: dict[str, str] | None = AUTH
) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        return await http.patch(path, json=body, headers=headers)


async def saved(session: AsyncSession, *, score: int | None = 82) -> uuid.UUID:
    """An application as the agent saves it ('ready'), with a fit score if given."""
    profile, job = await setup(session)
    if score is not None:
        session.add(
            Match(
                job_id=job.id,
                profile_id=profile.id,
                score=score,
                verdict={},
                dropped=[],
                model="test",
                cost_usd=Decimal(0),
            )  # fmt: skip
        )
    application = Application(
        job_id=job.id,
        profile_id=profile.id,
        status=ApplicationStatus.READY,
        tailored_cv="# Sam Doe\nAndroid engineer",
        cover_letter="Dear team, ...",
    )
    session.add(application)
    await session.commit()
    return application.id


async def test_list_and_detail(session: AsyncSession, overrides: dict[Any, Any]) -> None:
    application_id = await saved(session)

    rows = (await get("/applications", AUTH)).json()

    assert [(r["title"], r["status"], r["score"]) for r in rows] == [
        ("Android Engineer", "ready", 82)
    ]
    assert "cover_letter" not in rows[0]  # the list stays small
    detail = (await get(f"/applications/{application_id}", AUTH)).json()
    assert detail["tailored_cv"].startswith("# Sam Doe")
    assert detail["cover_letter"] == "Dear team, ..."
    assert detail["applied_on"] is None


async def test_no_match_means_no_score(session: AsyncSession, overrides: dict[Any, Any]) -> None:
    await saved(session, score=None)

    assert (await get("/applications", AUTH)).json()[0]["score"] is None


async def test_marking_applied_sets_today_and_ready_undoes_it(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    path = f"/applications/{await saved(session)}"

    applied = (await patch(path, {"status": "applied"})).json()
    assert (applied["status"], applied["applied_on"]) == ("applied", date.today().isoformat())

    # Moving on keeps the date; going back to ready clears it
    assert (await patch(path, {"status": "interview"})).json()["applied_on"] == applied[
        "applied_on"
    ]
    undone = (await patch(path, {"status": "ready"})).json()
    assert (undone["status"], undone["applied_on"]) == ("ready", None)


async def test_an_earlier_applied_date_and_notes(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    path = f"/applications/{await saved(session)}"
    last_week = (date.today() - timedelta(days=7)).isoformat()

    body = (await patch(path, {"status": "applied", "applied_on": last_week})).json()
    assert body["applied_on"] == last_week

    noted = (await patch(path, {"notes": "  Recruiter: Anna. Call on Tue.  "})).json()
    assert noted["notes"] == "Recruiter: Anna. Call on Tue."
    assert noted["status"] == "applied"  # fields not sent are left alone
    assert (await patch(path, {"notes": ""})).json()["notes"] is None


async def test_inconsistent_dates_are_refused(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    path = f"/applications/{await saved(session)}"
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    assert (await patch(path, {"status": "applied", "applied_on": tomorrow})).status_code == 422
    assert (await patch(path, {"status": "ready", "applied_on": "2026-01-01"})).status_code == 422
    assert (await patch(path, {"applied_on": "2026-01-01"})).status_code == 409  # still ready
    await patch(path, {"status": "applied"})
    assert (await patch(path, {"applied_on": None})).status_code == 409  # sent needs a date


async def test_the_documents_cant_be_changed(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    path = f"/applications/{await saved(session)}"

    response = await patch(path, {"cover_letter": "something else"})

    assert response.status_code == 422  # unknown fields are refused, not ignored
    assert (await get(path, AUTH)).json()["cover_letter"] == "Dear team, ..."


async def test_unknown_ids_and_missing_token(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    path = f"/applications/{await saved(session)}"
    unknown = f"/applications/{uuid.uuid4()}"

    assert (await get(unknown, AUTH)).status_code == 404
    assert (await patch(unknown, {"status": "applied"})).status_code == 404
    assert (await get("/applications")).status_code == 401
    assert (await patch(path, {"status": "applied"}, headers=None)).status_code == 401
