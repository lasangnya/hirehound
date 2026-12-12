"""The apply agent over HTTP: start a run, follow it, approve or reject its drafts.

POST /jobs/{job_id}/agent-runs        start a run for the job (SSE)
POST /agent-runs/{run_id}/continue    answer the approval, or continue a stopped run (SSE)
GET  /jobs/{job_id}/agent-runs/latest the job's newest run, as it is now (JSON)

Each stream moves the run on until it finishes, fails or needs approval, then
ends. The approval is a new request: the run's state is in the database, so
minutes or days can pass in between. Events:
  run           the run's id (first event of a new run)
  thinking      the model is choosing its next step
  tool_started  a tool is running (the drafts take a while)
  tool          a tool's result (shortened for display)
  approval      the run is paused: both drafts, for the user to read
  done          the agent's last message and the run's total cost
  error         the run failed (an LLM error, a limit) or couldn't go on

If the browser goes away mid-stream, the request is cancelled and so are its
LLM calls; the run stays `running`, and `continue` picks it up.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.agent.fact_check import FactCheck
from api.agent.loop import (
    AgentEvent,
    ApprovalNeeded,
    Decision,
    Failed,
    Finished,
    Limits,
    RunStateError,
    Thinking,
    ToolRan,
    ToolStarted,
    advance,
    check_can_advance,
    final_message,
    history,
    start_run,
    unanswered_calls,
)
from api.auth import require_token
from api.config import Settings, get_settings
from api.db import get_session
from api.llm import LlmClient, Message
from api.models import AgentRun, AgentRunStatus, Job, Profile
from api.routes.deps import active_profile, get_llm
from api.routes.jobs import get_full_job, get_job

router = APIRouter(dependencies=[Depends(require_token)])

RESULT_PREVIEW_CHARS = 500  # tool results in events; the drafts come whole in `approval`

# Jobs with a stream moving their run right now. One process serves this
# single-user app locally; with several Cloud Run instances this would need
# a database lock (Phase 6).
_busy: set[uuid.UUID] = set()


# --- Bodies and events


class DecisionIn(BaseModel):
    approved: bool
    reason: str = Field(default="", max_length=2000)  # what to change, in the user's words


class ContinueIn(BaseModel):
    decision: DecisionIn | None = None  # required when the run awaits approval


class DraftsOut(BaseModel):
    cv: str | None = None
    letter: str | None = None


class StepOut(BaseModel):
    name: str
    arguments: dict[str, Any]
    ok: bool
    result: str  # shortened

    @classmethod
    def of(cls, step: ToolRan) -> "StepOut":
        result = step.result
        if len(result) > RESULT_PREVIEW_CHARS:
            result = result[:RESULT_PREVIEW_CHARS] + " …"
        return cls(name=step.name, arguments=step.arguments, ok=step.ok, result=result)


class RunEvent(BaseModel):
    run_id: uuid.UUID


class ThinkingEvent(BaseModel):
    step: int


class ToolStartedEvent(BaseModel):
    name: str
    arguments: dict[str, Any]


class ApprovalEvent(BaseModel):
    tool: str
    drafts: DraftsOut
    checks: dict[str, FactCheck]  # per draft ("cv", "letter"); missing: not checked
    cost_usd: Decimal  # the run's cost so far


class DoneEvent(BaseModel):
    message: str
    cost_usd: Decimal


class AgentErrorEvent(BaseModel):
    message: str
    cost_usd: Decimal | None = None


class RunOut(BaseModel):
    run_id: uuid.UUID
    job_id: uuid.UUID
    status: AgentRunStatus
    steps: list[StepOut]
    drafts: DraftsOut
    checks: dict[str, FactCheck]
    pending_tool: str | None  # the write waiting for approval
    message: str | None  # the agent's last words, once done
    error: str | None
    cost_usd: Decimal
    created_at: datetime


# --- Dependencies: everything that can fail is checked before a stream starts


def limits(settings: Annotated[Settings, Depends(get_settings)]) -> Limits:
    return Limits.from_settings(settings)


def not_busy(job_id: uuid.UUID) -> None:
    if job_id in _busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "the agent is already working on this job")


async def startable_job(job: Annotated[Job, Depends(get_full_job)]) -> Job:
    not_busy(job.id)
    return job


async def continuable_run(
    run_id: uuid.UUID,
    body: Annotated[ContinueIn, Body()],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> tuple[AgentRun, Decision | None]:
    run = await session.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no agent run with this id")
    decision = Decision(body.decision.approved, body.decision.reason) if body.decision else None
    try:
        check_can_advance(run, decision)
    except RunStateError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    not_busy(run.job_id)
    return run, decision


# --- Routes


@router.post("/jobs/{job_id}/agent-runs", response_class=EventSourceResponse)
async def start_agent_run(
    job: Annotated[Job, Depends(startable_job)],
    profile: Annotated[Profile, Depends(active_profile)],
    session: Annotated[AsyncSession, Depends(get_session)],
    llm: Annotated[LlmClient, Depends(get_llm)],
    run_limits: Annotated[Limits, Depends(limits)],
) -> AsyncIterator[ServerSentEvent]:
    """Starts the apply agent for this job (see the module docstring for the events)."""
    run = await start_run(session, profile, job)
    yield ServerSentEvent(event="run", data=RunEvent(run_id=run.id))
    async for event in _stream(session, llm, run, run_limits, None):
        yield event


@router.post("/agent-runs/{run_id}/continue", response_class=EventSourceResponse)
async def continue_agent_run(
    target: Annotated[tuple[AgentRun, Decision | None], Depends(continuable_run)],
    session: Annotated[AsyncSession, Depends(get_session)],
    llm: Annotated[LlmClient, Depends(get_llm)],
    run_limits: Annotated[Limits, Depends(limits)],
) -> AsyncIterator[ServerSentEvent]:
    """Approves or rejects the pending write, or continues a run that stopped."""
    run, decision = target
    async for event in _stream(session, llm, run, run_limits, decision):
        yield event


@router.get("/jobs/{job_id}/agent-runs/latest")
async def latest_agent_run(
    job: Annotated[Job, Depends(get_job)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> RunOut:
    run = await session.scalar(
        select(AgentRun)
        .where(AgentRun.job_id == job.id)
        .order_by(AgentRun.created_at.desc())
        .limit(1)
    )
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no agent run for this job yet")
    messages = [Message.model_validate(m) for m in run.messages]
    pending = None
    if run.status is AgentRunStatus.AWAITING_APPROVAL:
        pending = next((call.name for call in unanswered_calls(messages)), None)
    return RunOut(
        run_id=run.id,
        job_id=run.job_id,
        status=run.status,
        steps=[StepOut.of(step) for step in history(messages)],
        drafts=DraftsOut.model_validate(run.drafts),
        checks=_checks(run.checks),
        pending_tool=pending,
        message=final_message(messages) if run.status is AgentRunStatus.DONE else None,
        error=run.error,
        cost_usd=run.cost_usd,
        created_at=run.created_at,
    )


async def _stream(
    session: AsyncSession,
    llm: LlmClient,
    run: AgentRun,
    run_limits: Limits,
    decision: Decision | None,
) -> AsyncIterator[ServerSentEvent]:
    # Checked again here: two requests can both pass the dependency's check
    # before either stream starts
    if run.job_id in _busy:
        message = "the agent is already working on this job"
        yield ServerSentEvent(event="error", data=AgentErrorEvent(message=message))
        return
    _busy.add(run.job_id)
    try:
        async for event in advance(session, llm, run, run_limits, decision=decision):
            yield _to_sse(event)
    except RunStateError as error:  # e.g. the job was deleted while the run was paused
        yield ServerSentEvent(event="error", data=AgentErrorEvent(message=str(error)))
    finally:
        # Also on cancellation (the browser left): the run stays resumable
        _busy.discard(run.job_id)


def _checks(stored: dict[str, Any]) -> dict[str, FactCheck]:
    return {kind: FactCheck.model_validate(check) for kind, check in stored.items()}


def _to_sse(event: AgentEvent) -> ServerSentEvent:
    name, data = _event_data(event)
    return ServerSentEvent(event=name, data=data)


def _event_data(event: AgentEvent) -> tuple[str, BaseModel]:
    match event:
        case Thinking(step=step):
            return "thinking", ThinkingEvent(step=step)
        case ToolStarted(name=name, arguments=arguments):
            return "tool_started", ToolStartedEvent(name=name, arguments=arguments)
        case ToolRan():
            return "tool", StepOut.of(event)
        case ApprovalNeeded(tool=tool, drafts=drafts, checks=checks, cost_usd=cost):
            return "approval", ApprovalEvent(
                tool=tool,
                drafts=DraftsOut.model_validate(drafts),
                checks=_checks(checks),
                cost_usd=cost,
            )
        case Finished(message=message, cost_usd=cost):
            return "done", DoneEvent(message=message, cost_usd=cost)
        case Failed(error=error, cost_usd=cost):
            return "error", AgentErrorEvent(message=error, cost_usd=cost)
