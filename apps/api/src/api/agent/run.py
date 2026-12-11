"""Run the apply agent in the terminal (the web app gets approval buttons next).

    uv run python -m api.agent.run --job <job id>      start a run for a job
    uv run python -m api.agent.run --resume <run id>   continue a paused run

When the agent wants to save, both drafts are printed and you answer:
y approves; anything else is a rejection, and what you type is the reason the
agent gets (e.g. "shorter letter, mention the KMP app"). Ctrl-C at the
question leaves the run paused: --resume asks again later.
"""

import argparse
import asyncio
import sys
import uuid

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
    start_run,
    unanswered_calls,
)
from api.config import get_settings
from api.db import get_sessionmaker
from api.llm import Message, build_llm_client
from api.models import AgentRun, AgentRunStatus, Job, Profile

PREVIEW_CHARS = 300  # of each tool result; drafts are printed whole at approval


def print_event(event: AgentEvent) -> None:
    match event:
        case Thinking():
            print("\n… thinking", flush=True)
        case ToolStarted(name=name):
            print(f"… {name}", flush=True)
        case ToolRan(name=name, arguments=arguments, ok=ok, result=result):
            mark = "✓" if ok else "✗"
            args = f" {arguments}" if arguments else ""
            preview = result if len(result) <= PREVIEW_CHARS else result[:PREVIEW_CHARS] + " …"
            print(f"\n{mark} {name}{args}\n  " + preview.replace("\n", "\n  "))
        case ApprovalNeeded(tool=tool, drafts=drafts, checks=checks):
            print(f"\n=== Approval needed: {tool} ===")
            for kind, text in drafts.items():
                print(f"\n--- draft: {kind} ---\n{text}")
                check = FactCheck.model_validate(checks[kind]) if kind in checks else None
                if check is None or check.error:
                    print("\n(not fact-checked: check every claim yourself)")
                for unit in check.unsupported if check else []:
                    print(f"\n⚠ not in your CV: {unit.text}\n  {unit.reason}")
        case Finished(message=message, cost_usd=cost):
            print(f"\nDone (${cost:.4f}):\n{message}")
        case Failed(error=error, cost_usd=cost):
            print(f"\nFailed (${cost:.4f}): {error}", file=sys.stderr)


async def ask() -> Decision:
    answer = await asyncio.to_thread(input, "\nApprove and save? y, or type what to change: ")
    if answer.strip().lower() in ("y", "yes"):
        return Decision(approved=True)
    return Decision(approved=False, reason=answer.strip())


async def drive(session: AsyncSession, run: AgentRun) -> int:
    settings = get_settings()
    llm = build_llm_client(settings)
    limits = Limits.from_settings(settings)
    print(f"Agent run {run.id}")
    decision: Decision | None = None
    if run.status is AgentRunStatus.AWAITING_APPROVAL:  # resumed while paused: ask again
        messages = [Message.model_validate(m) for m in run.messages]
        for call in unanswered_calls(messages):
            reshown = ApprovalNeeded(
                str(run.id), call.name, {}, dict(run.drafts), dict(run.checks), run.cost_usd
            )
            print_event(reshown)
            break
        decision = await ask()
    while True:
        paused = False
        async for event in advance(session, llm, run, limits, decision=decision):
            print_event(event)
            if isinstance(event, Failed):
                return 1
            paused = isinstance(event, ApprovalNeeded)
        if not paused:
            return 0
        decision = await ask()


async def main_async(job_id: uuid.UUID | None, run_id: uuid.UUID | None) -> int:
    async with get_sessionmaker()() as session:
        if run_id is not None:
            run = await session.get(AgentRun, run_id)
            if run is None:
                print(f"no agent run {run_id}", file=sys.stderr)
                return 1
        else:
            job = await session.get(Job, job_id)
            profile = await session.scalar(select(Profile).where(Profile.is_active))
            if job is None:
                print(f"no job {job_id}", file=sys.stderr)
                return 1
            if profile is None or profile.parsed is None:
                print(
                    "no active CV: import one first (python -m api.cv.import_cv)", file=sys.stderr
                )
                return 1
            print(f"{job.title} · {job.company}")
            run = await start_run(session, profile, job)
        try:
            return await drive(session, run)
        except RunStateError as error:
            print(error, file=sys.stderr)
            return 1
        except (KeyboardInterrupt, EOFError):
            print(f"\nPaused. Continue with: python -m api.agent.run --resume {run.id}")
            return 130


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--job", type=uuid.UUID, help="start a run for this job id")
    group.add_argument("--resume", type=uuid.UUID, help="continue this agent run")
    args = parser.parse_args()
    sys.exit(asyncio.run(main_async(args.job, args.resume)))


if __name__ == "__main__":
    main()
