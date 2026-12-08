"""GET /jobs/{id} and GET /jobs/{id}/verdict over HTTP."""

import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.llm import BudgetExceededError, LlmClient
from api.models import Job
from tests.test_llm_client import MemoryCallLog
from tests.test_matching_indexing import add_job
from tests.test_matching_verdict import VerdictProvider, client, setup, verdict
from tests.test_routes_matches import AUTH, events, get, overrides, use_llm

__all__ = ["overrides"]  # a fixture: imported so pytest finds it here


async def android_job(session: AsyncSession) -> Job:
    return (await session.scalars(select(Job).where(Job.title == "Android Engineer"))).one()


async def test_job_detail_is_plain_text_blocks(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, provider = await setup(session, {})
    use_llm(overrides, client(provider))
    job = await android_job(session)

    response = await get(f"/jobs/{job.id}", AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Android Engineer"
    shown = [(b["kind"], body["text"][b["start"] : b["end"]]) for b in body["blocks"]]
    assert shown[:2] == [("heading", "Your Profile"), ("bullet", "5+ years of Kotlin")]


async def test_unknown_job_is_404(overrides: dict[Any, Any]) -> None:
    assert (await get(f"/jobs/{uuid.uuid4()}", AUTH)).status_code == 404
    assert (await get(f"/jobs/{uuid.uuid4()}/verdict", AUTH)).status_code == 404


async def test_verdict_streams_status_then_verdict_with_highlights(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, provider = await setup(session, {"Android Engineer": json.dumps(verdict())})
    use_llm(overrides, client(provider))
    job = await android_job(session)
    text = (await get(f"/jobs/{job.id}", AUTH)).json()["text"]

    stream = events((await get(f"/jobs/{job.id}/verdict", AUTH)).text)

    assert [name for name, _ in stream] == ["status", "verdict", "done"]
    data = stream[1][1]
    assert data["verdict"]["score"] == 82 and not data["verdict"]["cached"]
    marked = {(h["kind"], text[h["start"] : h["end"]]) for h in data["highlights"]}
    assert marked == {("matched", "5+ years of Kotlin"), ("missing", "Go is a plus")}
    assert Decimal(stream[2][1]["cost_usd"]) > 0


async def test_second_request_uses_the_cached_verdict(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, provider = await setup(session, {"Android Engineer": json.dumps(verdict())})
    use_llm(overrides, client(provider))
    job = await android_job(session)
    await get(f"/jobs/{job.id}/verdict", AUTH)
    calls = len(provider.prompts)

    stream = events((await get(f"/jobs/{job.id}/verdict", AUTH)).text)

    assert [name for name, _ in stream] == ["verdict", "done"]
    assert stream[0][1]["verdict"]["cached"]
    assert Decimal(stream[1][1]["cost_usd"]) == 0
    assert len(provider.prompts) == calls  # no new LLM call


async def test_llm_error_ends_with_an_error_event(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, provider = await setup(session, {})
    broke = LlmClient(
        {"openai": provider},
        MemoryCallLog(),
        small_model="gpt-6-luna",
        strong_model="gpt-6.2-sol",
        fallback_model=None,
        monthly_budget_usd=Decimal(0),
        embedding_model="text-embedding-3-small",
    )
    use_llm(overrides, broke)
    job = await android_job(session)

    stream = events((await get(f"/jobs/{job.id}/verdict", AUTH)).text)

    assert [name for name, _ in stream] == ["status", "error"]
    assert BudgetExceededError.__name__ in stream[1][1]["message"]


async def test_verdict_without_a_cv_is_409(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    use_llm(overrides, client(VerdictProvider({})))
    await add_job(session, "X-1", "Your Profile\n- Kotlin", title="Solo")
    job = (await session.scalars(select(Job).where(Job.title == "Solo"))).one()

    response = await get(f"/jobs/{job.id}/verdict", AUTH)

    assert response.status_code == 409


async def test_jobs_need_the_token(overrides: dict[Any, Any]) -> None:
    assert (await get(f"/jobs/{uuid.uuid4()}")).status_code == 401
