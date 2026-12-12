"""The application tracker: the applications the apply agent saved, and the
user moving them along (ready -> applied -> interview -> offer, or closed).

GET   /applications        every application, most recently changed first
GET   /applications/{id}   one, with its tailored CV and cover letter
PATCH /applications/{id}   change its status, applied date or notes

The documents can't be changed here: they're what the user approved (and,
once sent, what the company has). Only the agent writes them, with approval.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Select, and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_token
from api.db import get_session
from api.models import Application, ApplicationStatus, Job, Match

router = APIRouter(dependencies=[Depends(require_token)])

# Statuses that mean the application was sent: they need an applied date
SENT = {ApplicationStatus.APPLIED, ApplicationStatus.INTERVIEW, ApplicationStatus.OFFER}


class ApplicationOut(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    title: str
    company: str
    location: str
    url: str  # the ad, where the user sends the application
    score: int | None  # fit of the CV version the drafts were made from; None if never computed
    status: ApplicationStatus
    applied_on: date | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class ApplicationDetailOut(ApplicationOut):
    tailored_cv: str  # Markdown, as approved
    cover_letter: str


class ApplicationPatch(BaseModel):
    """Only the fields sent are changed; `"notes": null` clears the notes."""

    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatus | None = None
    applied_on: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status can't be null")
        if self.applied_on is not None and self.applied_on > date.today():
            raise ValueError("applied_on can't be in the future")
        if self.status is ApplicationStatus.READY and self.applied_on is not None:
            raise ValueError("a 'ready' application hasn't been sent, so it has no applied date")
        return self


def _rows() -> Select[Application, Job, int]:  # the score is None without a match
    # The score comes from the match of the same CV version the drafts used
    on_match = and_(Match.job_id == Application.job_id, Match.profile_id == Application.profile_id)
    return (
        select(Application, Job, Match.score)
        .join(Job, Job.id == Application.job_id)
        .outerjoin(Match, on_match)
    )


def _fields(application: Application, job: Job, score: int | None) -> dict[str, object]:
    """One row as the fields of ApplicationDetailOut (ApplicationOut ignores the documents)."""
    return {
        "id": application.id,
        "job_id": job.id,
        "title": job.title,
        "company": job.company,
        "location": job.location,
        "url": job.url,
        "score": score,
        "status": application.status,
        "applied_on": application.applied_on,
        "notes": application.notes,
        "created_at": application.created_at,
        "updated_at": application.updated_at,
        "tailored_cv": application.tailored_cv,
        "cover_letter": application.cover_letter,
    }


async def _one(session: AsyncSession, application_id: uuid.UUID) -> ApplicationDetailOut:
    row = (await session.execute(_rows().where(Application.id == application_id))).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no application with this id")
    return ApplicationDetailOut.model_validate(_fields(*row))


@router.get("/applications")
async def list_applications(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[ApplicationOut]:
    rows = await session.execute(_rows().order_by(Application.updated_at.desc()))
    return [ApplicationOut.model_validate(_fields(*row)) for row in rows]


@router.get("/applications/{application_id}")
async def get_application(
    application_id: uuid.UUID, session: Annotated[AsyncSession, Depends(get_session)]
) -> ApplicationDetailOut:
    return await _one(session, application_id)


@router.patch("/applications/{application_id}")
async def update_application(
    application_id: uuid.UUID,
    patch: ApplicationPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ApplicationDetailOut:
    application = await session.get(Application, application_id)
    if application is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no application with this id")
    sent = patch.model_fields_set

    if patch.status is not None:
        application.status = patch.status
        if patch.status is ApplicationStatus.READY:
            application.applied_on = None  # undoing "applied": it wasn't sent after all
        elif patch.status in SENT and application.applied_on is None and "applied_on" not in sent:
            application.applied_on = date.today()
    if "applied_on" in sent:
        if application.status is ApplicationStatus.READY and patch.applied_on is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "a 'ready' application hasn't been sent, so it has no applied date",
            )
        if application.status in SENT and patch.applied_on is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"an application that is '{application.status.value}' needs its applied date",
            )
        application.applied_on = patch.applied_on
    if "notes" in sent:
        application.notes = (patch.notes or "").strip() or None

    await session.commit()
    return await _one(session, application_id)
