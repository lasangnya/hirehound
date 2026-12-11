"""The apply agent's tools: the only things it can do.

Each tool has an arguments model (sent to the model as JSON Schema, and used
to validate what the model sends back), a description (the model reads it to
decide when to call the tool), and a handler that returns text for the model.

Guardrails live here, in code, not in the prompt:
- A run is bound to one job and one CV version. get_job takes no id, so text
  in an ad can't point the agent at other data.
- `writes=True` tools run only after the user approves (see loop.py).
- save_application saves the drafts the draft tools made (kept in the run),
  never text the model passes in, so the model can't change approved text.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.agent import drafting, fact_check
from api.agent.fact_check import DraftKind, FactCheck
from api.cv.schema import ParsedCv
from api.llm import LlmClient, LlmError, ToolSpec
from api.matching.verdict import FitVerdict, cv_for_prompt, job_for_prompt
from api.models import AgentRun, Application, ApplicationStatus, Job, Match, Profile


class ToolError(Exception):
    """A problem the model can act on: the message goes back to it as the result."""


@dataclass
class ToolContext:
    """What a tool may use. Built by the loop for each run."""

    session: AsyncSession
    llm: LlmClient
    run: AgentRun
    job: Job
    profile: Profile

    def spend(self, cost: Decimal) -> None:
        self.run.cost_usd += cost

    def save_draft(self, kind: DraftKind, text: str, check: FactCheck) -> None:
        # New dicts, not in-place changes: SQLAlchemy only sees reassignment
        self.run.drafts = {**self.run.drafts, kind: text}
        self.run.checks = {**self.run.checks, kind: check.model_dump(mode="json")}


Handler = Callable[[ToolContext, Any], Awaitable[str]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    handler: Handler
    writes: bool = False  # needs the user's approval first

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(name=self.name, description=self.description, parameters=self.args)


# --- Arguments. Strict mode needs every field required: "no value" is [] or "".


class Args(BaseModel):
    # Unknown fields are an error the model sees, not silently dropped: OpenAI's
    # strict mode blocks them, but Ollama doesn't enforce the schema
    model_config = ConfigDict(extra="forbid")


class NoArgs(Args):
    pass


class TailorCvArgs(Args):
    focus: list[str] = Field(
        description="The ad's most important requirements that the CV really shows, "
        "in the ad's words, most important first. The CV puts these forward."
    )
    language: drafting.Language = Field(description="The job ad's language")
    notes: str = Field(
        description="Your extra instructions for the writer. The user's reason for "
        "rejecting a draft is passed on automatically. Empty if none."
    )


class CoverLetterArgs(Args):
    points: list[str] = Field(
        description="2 or 3 matches to build the letter on, each 'what the ad asks -> "
        "what the CV shows', e.g. 'Kotlin Multiplatform -> shipped a KMP app at Acme'. "
        "Only matches the CV really shows."
    )
    language: drafting.Language = Field(description="The job ad's language")
    notes: str = Field(
        description="Your extra instructions for the writer. The user's reason for "
        "rejecting a draft is passed on automatically. Empty if none."
    )


# --- Handlers


async def get_job(ctx: ToolContext, _: NoArgs) -> str:
    job = ctx.job
    lines = [
        f"Title: {job.title}",
        f"Company: {job.company}",
        f"Location: {job.location} ({job.remote.value})",
        f"Language: {job.language or 'unknown'}",
        f"URL: {job.url}",
    ]
    match = await ctx.session.scalar(
        select(Match).where(Match.job_id == job.id, Match.profile_id == ctx.profile.id)
    )
    if match is not None:
        verdict = FitVerdict.model_validate(match.verdict)
        lines.append(f"\nFit verdict (already computed): {verdict.score}/100. {verdict.summary}")
        lines += [f"- matched: {m.requirement}" for m in verdict.matched]
        lines += [f"- missing ({g.importance.value}): {g.requirement}" for g in verdict.missing]
    return "\n".join(lines) + "\n\n" + job_for_prompt(job)


async def get_profile(ctx: ToolContext, _: NoArgs) -> str:
    if ctx.profile.parsed is None:
        raise ToolError("the CV hasn't been parsed")
    cv = ParsedCv.model_validate(ctx.profile.parsed)
    return (
        "The candidate's CV (parsed; text in double quotes is copied from the CV):\n"
        + cv_for_prompt(cv, ctx.profile.cv_text)
    )


Write = Callable[[str], Awaitable[drafting.Draft]]  # notes -> draft


async def _checked_draft(ctx: ToolContext, kind: DraftKind, notes: str, write: Write) -> str:
    """Write, fact-check; if a sentence isn't backed by the CV, redraft once
    with those sentences named, and check again. What's still unsupported
    is reported, not hidden: the user decides at approval."""
    try:
        draft = await write(notes)
        ctx.spend(draft.cost_usd)
        check = await fact_check.check_draft(ctx.llm, kind, draft.text, ctx.profile.cv_text)
        ctx.spend(check.cost_usd)
        if check.unsupported:
            fixes = fact_check.fix_notes(check)
            draft = await write(f"{notes}\n\n{fixes}".strip())
            ctx.spend(draft.cost_usd)
            check = await fact_check.check_draft(ctx.llm, kind, draft.text, ctx.profile.cv_text)
            ctx.spend(check.cost_usd)
    except LlmError as error:
        raise ToolError(f"the writing model failed: {error}") from error
    ctx.save_draft(kind, draft.text, check)

    name = "Tailored CV" if kind == "cv" else "Cover letter"
    if check.error:
        verdict = f"The fact check failed ({check.error}): the user must check every claim."
    elif check.unsupported:
        lines = "\n".join(f'- "{u.text}": {u.reason}' for u in check.unsupported)
        verdict = (
            f"Fact check: {len(check.unsupported)} sentence(s) still not backed by the CV "
            f"after one automatic redraft. The user sees them highlighted at approval; "
            f"don't redraft just for this.\n{lines}"
        )
    else:
        verdict = f"Fact check: all {check.claims} claims are backed by the CV."
    return f"{name} saved as the draft ({len(draft.text)} characters). {verdict}\n\n{draft.text}"


async def tailor_cv(ctx: ToolContext, args: TailorCvArgs) -> str:
    async def write(notes: str) -> drafting.Draft:
        return await drafting.tailor_cv(
            ctx.llm,
            cv_text=ctx.profile.cv_text,
            job=ctx.job,
            focus=args.focus,
            language=args.language,
            notes=notes,
            feedback=ctx.run.feedback,
        )

    return await _checked_draft(ctx, "cv", args.notes, write)


async def draft_cover_letter(ctx: ToolContext, args: CoverLetterArgs) -> str:
    async def write(notes: str) -> drafting.Draft:
        return await drafting.draft_cover_letter(
            ctx.llm,
            cv_text=ctx.profile.cv_text,
            job=ctx.job,
            points=args.points,
            language=args.language,
            notes=notes,
            feedback=ctx.run.feedback,
        )

    return await _checked_draft(ctx, "letter", args.notes, write)


async def save_application(ctx: ToolContext, _: NoArgs) -> str:
    cv, letter = ctx.run.drafts.get("cv"), ctx.run.drafts.get("letter")
    if not cv or not letter:
        missing = [name for name, text in (("tailor_cv", cv), ("draft_cover_letter", letter))
                   if not text]  # fmt: skip
        raise ToolError(f"nothing to save yet: call {' and '.join(missing)} first")
    application = await ctx.session.scalar(
        select(Application).where(Application.job_id == ctx.job.id)
    )
    if application is None:
        application = Application(job_id=ctx.job.id, status=ApplicationStatus.READY)
        ctx.session.add(application)
    elif application.status is not ApplicationStatus.READY:
        # Sent already: its documents are a record of what was sent, so keep them
        raise ToolError(
            f"this job's application is already '{application.status.value}': not changed"
        )
    application.profile_id = ctx.profile.id
    application.agent_run_id = ctx.run.id
    application.tailored_cv = cv
    application.cover_letter = letter
    await ctx.session.flush()
    return (
        "Saved in the tracker as 'ready'. The user sends the application themselves "
        "and marks it as applied there."
    )


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in (
        Tool(
            "get_job",
            "The job to apply for: title, company, the ad, and the fit verdict if computed.",
            NoArgs,
            get_job,
        ),
        Tool(
            "get_profile", "The candidate's CV: skills, experience, education.", NoArgs, get_profile
        ),  # fmt: skip
        Tool(
            "tailor_cv",
            "Write the tailored CV draft for this job (replaces an earlier draft).",
            TailorCvArgs,
            tailor_cv,
        ),
        Tool(
            "draft_cover_letter",
            "Write the cover letter draft for this job (replaces an earlier draft).",
            CoverLetterArgs,
            draft_cover_letter,
        ),
        Tool(
            "save_application",
            "Save both drafts to the application tracker. Asks the user to approve "
            "them first; they may reject with a reason.",
            NoArgs,
            save_application,
            writes=True,
        ),
    )
}
