"""GET /matches: the best jobs for the active CV, streamed as Server-Sent Events.

Events, in order:
  job             one per ranked job: details, evidence, a cached verdict or null
  filtered        the jobs the hard filters hid, with reasons
  verdict         one per newly computed verdict, as each finishes
  verdict_failed  when a verdict call fails (the job stays, without a verdict)
  done            counts and total cost
  error           something stopped the run (e.g. the monthly budget is used up)

A browser reads it with `new EventSource(url)` (or fetch + a reader, to send
the auth header). FastAPI sends a `: ping` comment every 15 s while idle.
"""

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_token
from api.config import Settings, get_settings
from api.db import get_session
from api.llm import LlmClient, LlmError, build_llm_client
from api.matching.filters import Rule
from api.matching.search import FilteredJob, JobMatch, filters_from_settings
from api.matching.verdict import (
    FitVerdict,
    MatchedRequirement,
    MissingRequirement,
    SearchDone,
    VerdictFailed,
    VerdictReady,
    stream_matches,
)
from api.models import ChunkSection, Match, Profile

router = APIRouter(dependencies=[Depends(require_token)])


def get_llm(settings: Annotated[Settings, Depends(get_settings)]) -> LlmClient:
    return build_llm_client(settings)


async def active_profile(session: Annotated[AsyncSession, Depends(get_session)]) -> Profile:
    """Resolved before streaming starts, so a missing CV is a normal 409."""
    profile = await session.scalar(select(Profile).where(Profile.is_active))
    if profile is None or profile.parsed is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "no active CV: import one first (python -m api.cv.import_cv)"
        )
    return profile


# --- Event payloads (the API's contract with the web app)


class EvidenceOut(BaseModel):
    query: str
    method: str  # "vector" or "keyword"
    section: ChunkSection
    content: str


class VerdictOut(BaseModel):
    score: int
    summary: str
    matched: list[MatchedRequirement]
    missing: list[MissingRequirement]
    dropped: list[str]  # items removed because a quote wasn't found
    model: str
    cached: bool

    @classmethod
    def of(cls, match: Match, *, cached: bool) -> "VerdictOut":
        verdict = FitVerdict.model_validate(match.verdict)
        return cls(
            score=verdict.score,
            summary=verdict.summary,
            matched=verdict.matched,
            missing=verdict.missing,
            dropped=match.dropped,
            model=match.model,
            cached=cached,
        )


class JobOut(BaseModel):
    rank: int
    job_id: uuid.UUID
    title: str
    company: str
    location: str
    url: str
    language: str | None
    search_score: float
    rerank_score: int | None
    evidence: list[EvidenceOut]
    other_locations: list[str]  # the same ad posted for other cities
    verdict: VerdictOut | None  # cached; otherwise it arrives as a `verdict` event

    @classmethod
    def of(cls, rank: int, match: JobMatch, verdict: VerdictOut | None) -> "JobOut":
        return cls(
            rank=rank,
            job_id=match.job_id,
            title=match.title,
            company=match.company,
            location=match.location,
            url=match.url,
            language=match.language,
            search_score=match.fusion_score,
            rerank_score=match.rerank_score,
            evidence=[EvidenceOut(**vars(e)) for e in match.evidence],
            other_locations=match.other_locations,
            verdict=verdict,
        )


class ReasonOut(BaseModel):
    rule: Rule
    detail: str
    quote: str | None


class FilteredOut(BaseModel):
    job_id: uuid.UUID
    title: str
    company: str
    reasons: list[ReasonOut]

    @classmethod
    def of(cls, job: FilteredJob) -> "FilteredOut":
        reasons = [ReasonOut(**vars(r)) for r in job.reasons]
        return cls(job_id=job.job_id, title=job.title, company=job.company, reasons=reasons)


class VerdictEvent(BaseModel):
    job_id: uuid.UUID
    verdict: VerdictOut


class VerdictFailedEvent(BaseModel):
    job_id: uuid.UUID
    error: str


class DoneEvent(BaseModel):
    jobs: int
    hidden: int
    verdicts_computed: int
    verdicts_failed: int
    cost_usd: Decimal


class ErrorEvent(BaseModel):
    message: str


@router.get("/matches", response_class=EventSourceResponse)
async def matches(
    session: Annotated[AsyncSession, Depends(get_session)],
    llm: Annotated[LlmClient, Depends(get_llm)],
    profile: Annotated[Profile, Depends(active_profile)],
    settings: Annotated[Settings, Depends(get_settings)],
    top: Annotated[int, Query(ge=1, le=50)] = 10,
    rerank: bool = True,
) -> AsyncIterator[ServerSentEvent]:
    """Stream the top matches for the active CV (see the module docstring)."""
    done = DoneEvent(jobs=0, hidden=0, verdicts_computed=0, verdicts_failed=0, cost_usd=Decimal(0))
    events = stream_matches(
        session,
        llm,
        profile,
        top=top,
        use_reranker=rerank,
        filters=filters_from_settings(settings),
    )
    try:
        async for event in events:
            match event:
                case SearchDone():
                    for rank, item in enumerate(event.results, start=1):
                        cached = VerdictOut.of(item.verdict, cached=True) if item.verdict else None
                        yield ServerSentEvent(event="job", data=JobOut.of(rank, item.match, cached))
                    filtered = [FilteredOut.of(job) for job in event.filtered]
                    yield ServerSentEvent(event="filtered", data=filtered)
                    done.jobs, done.hidden = len(event.results), len(event.filtered)
                    done.cost_usd += event.cost_usd
                case VerdictReady():
                    data = VerdictEvent(
                        job_id=event.job_id, verdict=VerdictOut.of(event.verdict, cached=False)
                    )
                    yield ServerSentEvent(event="verdict", data=data)
                    done.verdicts_computed += 1
                    done.cost_usd += event.cost_usd
                case VerdictFailed():
                    data_failed = VerdictFailedEvent(job_id=event.job_id, error=event.error)
                    yield ServerSentEvent(event="verdict_failed", data=data_failed)
                    done.verdicts_failed += 1
    except LlmError as error:  # budget used up, bad key, ...: tell the client, end cleanly
        yield ServerSentEvent(
            event="error", data=ErrorEvent(message=f"{type(error).__name__}: {error}")
        )
        return
    yield ServerSentEvent(event="done", data=done)
