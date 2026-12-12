"""One job: its ad for reading, and its fit verdict for the active CV.

GET /jobs/{job_id}           the ad as plain text blocks (JSON)
GET /jobs/{job_id}/verdict   the verdict as Server-Sent Events:
  status   what's happening ("asking the model"); only when nothing is cached
  verdict  the quote-checked verdict, with where each ad quote is in the text
  done     the cost of this request (0 when the verdict was cached)
  error    the LLM call failed (budget used up, bad key, ...)

The verdict isn't streamed token by token: its quotes are checked once the
whole answer is in, and an unchecked quote must never be shown as a fact.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.ad_text import AdText, BlockKind, ad_text
from api.auth import require_token
from api.db import get_session
from api.llm import LlmClient, LlmError
from api.matching.verdict import (
    FitVerdict,
    Importance,
    fit_verdict_once,
    fresh_verdicts,
    save_verdict,
)
from api.models import Job, JobSource, Profile, RemoteType
from api.quotes import find_span
from api.routes.deps import active_profile, get_llm
from api.routes.matches import ErrorEvent, VerdictOut

router = APIRouter(dependencies=[Depends(require_token)])


async def get_job(job_id: uuid.UUID, session: Annotated[AsyncSession, Depends(get_session)]) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no job with this id")
    return job


async def get_full_job(job: Annotated[Job, Depends(get_job)]) -> Job:
    """A job with its ad. A lead from a LinkedIn alert has only the email's few
    lines: a verdict or drafts from those would be guesses."""
    if job.source is JobSource.LINKEDIN_EMAIL:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "this job is a lead from a LinkedIn alert: open it and clip the ad first",
        )
    return job


class BlockOut(BaseModel):
    kind: BlockKind
    start: int
    end: int  # exclusive


class JobDetailOut(BaseModel):
    job_id: uuid.UUID
    title: str
    company: str
    location: str
    url: str
    source: JobSource
    language: str | None
    remote: RemoteType
    posted_at: datetime | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    text: str  # the ad as plain text; never HTML
    blocks: list[BlockOut]


class HighlightOut(BaseModel):
    """Where one verdict item's ad quote is in JobDetailOut.text."""

    start: int
    end: int  # exclusive
    kind: Literal["matched", "missing"]
    index: int  # position in verdict.matched or verdict.missing
    importance: Importance | None = None  # missing items only


class JobVerdictEvent(BaseModel):
    verdict: VerdictOut
    highlights: list[HighlightOut]


class StatusEvent(BaseModel):
    message: str


class CostEvent(BaseModel):
    cost_usd: Decimal


@router.get("/jobs/{job_id}")
async def job_detail(job: Annotated[Job, Depends(get_job)]) -> JobDetailOut:
    ad = ad_text(job.description)
    return JobDetailOut(
        job_id=job.id,
        title=job.title,
        company=job.company,
        location=job.location,
        url=job.url,
        source=job.source,
        language=job.language,
        remote=job.remote,
        posted_at=job.posted_at,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        text=ad.text,
        blocks=[BlockOut(kind=b.kind, start=b.start, end=b.end) for b in ad.blocks],
    )


@router.get("/jobs/{job_id}/verdict", response_class=EventSourceResponse)
async def job_verdict(
    job: Annotated[Job, Depends(get_full_job)],
    profile: Annotated[Profile, Depends(active_profile)],
    session: Annotated[AsyncSession, Depends(get_session)],
    llm: Annotated[LlmClient, Depends(get_llm)],
) -> AsyncIterator[ServerSentEvent]:
    """The fit verdict for one job (see the module docstring for the events)."""
    cost = Decimal(0)
    match = (await fresh_verdicts(session, profile.id, [job.id])).get(job.id)
    cached = match is not None
    if match is None:
        yield ServerSentEvent(event="status", data=StatusEvent(message="Asking the model…"))
        try:
            # Shared with the feed if it's checking this job right now: one call
            outcome = await fit_verdict_once(llm, profile, job)
        except LlmError as error:
            message = f"{type(error).__name__}: {error}"
            yield ServerSentEvent(event="error", data=ErrorEvent(message=message))
            return
        match = await save_verdict(session, job.id, profile.id, outcome)
        await session.commit()
        cost = outcome.cost_usd

    verdict = FitVerdict.model_validate(match.verdict)
    data = JobVerdictEvent(
        verdict=VerdictOut.of(match, cached=cached),
        highlights=highlights(verdict, ad_text(job.description)),
    )
    yield ServerSentEvent(event="verdict", data=data)
    yield ServerSentEvent(event="done", data=CostEvent(cost_usd=cost))


def highlights(verdict: FitVerdict, ad: AdText) -> list[HighlightOut]:
    """The ad quotes' places in the text. A quote checked against the raw ad
    can still be missing here (e.g. it ran through a link's URL): no highlight."""
    found: list[HighlightOut] = []
    for index, item in enumerate(verdict.matched):
        if span := find_span(ad.text, item.ad_quote):
            start, end = span
            found.append(HighlightOut(start=start, end=end, kind="matched", index=index))
    for index, gap in enumerate(verdict.missing):
        if span := find_span(ad.text, gap.ad_quote):
            start, end = span
            found.append(
                HighlightOut(
                    start=start, end=end, kind="missing", index=index, importance=gap.importance
                )
            )
    return found
