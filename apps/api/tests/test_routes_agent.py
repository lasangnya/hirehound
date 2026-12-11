"""The apply agent over HTTP: the streams, approval through the continue
endpoint only, the run's state for the page, and the 409s that keep a run
from being moved twice."""

import uuid
from decimal import Decimal
from typing import Any

import httpx2
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.agent.loop import Limits
from api.main import app
from api.models import Application
from api.routes import agent
from tests.test_agent_loop import FULL_SCRIPT, AgentProvider, call, client, setup
from tests.test_routes_matches import AUTH, events, get, overrides, use_llm

__all__ = ["overrides"]  # a fixture: imported so pytest finds it here


async def post(
    path: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = AUTH
) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        return await http.post(path, json=body, headers=headers)


async def start(
    session: AsyncSession, overrides: dict[Any, Any], *turns: Any
) -> tuple[uuid.UUID, list[tuple[str, Any]]]:
    """A job, a CV and a scripted model; starts a run and returns its job id and events."""
    _, job = await setup(session)
    use_llm(overrides, client(AgentProvider(*turns)))
    response = await post(f"/jobs/{job.id}/agent-runs")
    assert response.status_code == 200, response.text
    return job.id, events(response.text)


async def test_a_run_streams_its_steps_and_pauses_for_approval(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    job_id, stream = await start(session, overrides, *FULL_SCRIPT)

    names = [name for name, _ in stream]
    assert names[0] == "run" and names[-1] == "approval"
    assert names[1:4] == ["thinking", "tool_started", "tool"]
    assert [d["name"] for n, d in stream if n == "tool"] == [
        "get_job", "get_profile", "tailor_cv", "draft_cover_letter",
    ]  # fmt: skip
    approval = stream[-1][1]
    assert approval["tool"] == "save_application"
    assert approval["drafts"]["cv"].startswith("# Sam Doe")
    assert Decimal(approval["cost_usd"]) > 0
    # Each draft's fact check, with offsets for highlighting it in the draft
    unit = approval["checks"]["letter"]["units"][0]
    assert approval["drafts"]["letter"][unit["start"] : unit["end"]] == unit["text"]
    assert await session.scalar(select(Application)) is None  # nothing written yet
    assert job_id not in agent._busy  # released when the stream ended

    latest = (await get(f"/jobs/{job_id}/agent-runs/latest", AUTH)).json()
    assert latest["run_id"] == stream[0][1]["run_id"]
    assert latest["status"] == "awaiting_approval"
    assert latest["pending_tool"] == "save_application"
    assert [s["name"] for s in latest["steps"]] == [d["name"] for n, d in stream if n == "tool"]
    assert latest["drafts"]["letter"].startswith("Dear team")
    assert latest["checks"] == approval["checks"]


async def test_approving_saves_and_finishes(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    job_id, stream = await start(session, overrides, *FULL_SCRIPT, "All set.")
    run_id = stream[0][1]["run_id"]

    response = await post(f"/agent-runs/{run_id}/continue", {"decision": {"approved": True}})

    after = events(response.text)
    assert [name for name, _ in after] == ["tool_started", "tool", "thinking", "done"]
    assert after[1][1]["ok"] is True
    assert after[-1][1]["message"] == "All set."
    assert Decimal(after[-1][1]["cost_usd"]) > 0
    application = await session.scalar(select(Application))
    assert application is not None and application.job_id == job_id
    latest = (await get(f"/jobs/{job_id}/agent-runs/latest", AUTH)).json()
    assert (latest["status"], latest["message"]) == ("done", "All set.")


async def test_rejecting_sends_the_reason_and_asks_again(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    redo = call("draft_cover_letter", points=[], language="English", notes="")
    _, stream = await start(session, overrides, *FULL_SCRIPT, redo, call("save_application"))
    run_id = stream[0][1]["run_id"]

    response = await post(
        f"/agent-runs/{run_id}/continue",
        {"decision": {"approved": False, "reason": "Shorter, please."}},
    )

    after = events(response.text)
    assert after[0][0] == "tool" and after[0][1]["ok"] is False
    assert "Shorter, please." in after[0][1]["result"]
    assert after[-1][0] == "approval"
    assert await session.scalar(select(Application)) is None


async def test_a_run_moves_on_only_in_the_right_state(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    job_id, stream = await start(session, overrides, *FULL_SCRIPT, "All set.")
    run_id = stream[0][1]["run_id"]

    no_answer = await post(f"/agent-runs/{run_id}/continue", {})
    assert no_answer.status_code == 409
    assert "waiting for approval" in no_answer.json()["detail"]

    await post(f"/agent-runs/{run_id}/continue", {"decision": {"approved": True}})
    finished = await post(f"/agent-runs/{run_id}/continue", {"decision": {"approved": True}})
    assert finished.status_code == 409 and "is done" in finished.json()["detail"]


async def test_a_job_being_worked_on_cant_get_a_second_stream(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, job = await setup(session)
    use_llm(overrides, client(AgentProvider()))
    agent._busy.add(job.id)  # as if another tab's stream were running
    try:
        response = await post(f"/jobs/{job.id}/agent-runs")
    finally:
        agent._busy.discard(job.id)

    assert response.status_code == 409


async def test_a_limit_ends_the_stream_with_an_error(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    overrides[agent.limits] = lambda: Limits(max_steps=1, max_cost_usd=Decimal(1))

    _, stream = await start(session, overrides, call("get_job"))

    name, data = stream[-1]
    assert name == "error" and "step limit (1)" in data["message"]


async def test_unknown_ids_and_missing_token(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, job = await setup(session)
    use_llm(overrides, client(AgentProvider()))

    assert (await get(f"/jobs/{job.id}/agent-runs/latest", AUTH)).status_code == 404
    assert (await post(f"/agent-runs/{uuid.uuid4()}/continue", {})).status_code == 404
    assert (await post(f"/jobs/{uuid.uuid4()}/agent-runs")).status_code == 404
    assert (await post(f"/jobs/{job.id}/agent-runs", headers=None)).status_code == 401
