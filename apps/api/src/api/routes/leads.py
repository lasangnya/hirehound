"""GET /leads: jobs from LinkedIn alert emails that haven't been clipped yet.

A lead has only what the email showed (title, company, location, a link), so
it isn't matched. The web app lists them with their LinkedIn link: the user
opens one, clips it with the extension, and it becomes a full job with a verdict.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_token
from api.db import get_session
from api.models import Job, JobSource, RemoteType

router = APIRouter(dependencies=[Depends(require_token)])


class LeadOut(BaseModel):
    job_id: uuid.UUID
    title: str
    company: str
    location: str
    remote: RemoteType
    url: str  # the job on LinkedIn, to open and clip
    received_at: datetime | None  # when the alert email came
    notes: list[str]  # the email's other lines, e.g. "Actively recruiting"


@router.get("/leads")
async def leads(
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[LeadOut]:
    jobs = await session.scalars(
        select(Job)
        .where(Job.source == JobSource.LINKEDIN_EMAIL)
        .order_by(Job.posted_at.desc().nulls_last(), Job.created_at.desc())
        .limit(limit)
    )
    return [
        LeadOut(
            job_id=job.id,
            title=job.title,
            company=job.company,
            location=job.location,
            remote=job.remote,
            url=job.url,
            received_at=job.posted_at,
            notes=[str(note) for note in job.raw.get("notes", [])],
        )
        for job in jobs
    ]
