"""POST /clip: save the job the user is reading (from the browser extension).

The job is stored like any fetched one and indexed at once (one embeddings
call), so it shows up in searches. Its fit verdict then streams from
GET /jobs/{job_id}/verdict, the same as on the job's page.
"""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_token
from api.db import get_session
from api.llm import LlmClient, LlmError
from api.matching.indexing import index_job
from api.models import Job
from api.routes.deps import get_llm
from api.sources.clip import ClipIn, clip_to_job
from api.sources.store import promote_lead, upsert_job

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(require_token)])


class ClipOut(BaseModel):
    job_id: uuid.UUID
    created: bool  # False: this ad was clipped before and has been updated
    indexed: bool  # False: indexing failed; the worker retries it later


@router.post("/clip", status_code=status.HTTP_201_CREATED)
async def clip(
    body: ClipIn,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    llm: Annotated[LlmClient, Depends(get_llm)],
) -> ClipOut:
    job_in = clip_to_job(body)
    # A lead from a LinkedIn alert becomes this job: new to the user as a full ad
    promoted = await promote_lead(session, job_in)
    created = await upsert_job(session, job_in) or promoted
    job = (
        await session.scalars(
            select(Job).where(Job.source == job_in.source, Job.source_id == job_in.source_id)
        )
    ).one()
    await session.commit()  # saved, whatever happens to indexing

    indexed = True
    try:
        await index_job(session, llm, job)
        await session.commit()
    except LlmError as error:
        await session.rollback()
        logger.warning("indexing clipped job %s failed, the worker retries: %s", job.id, error)
        indexed = False
    if not created:
        response.status_code = status.HTTP_200_OK
    return ClipOut(job_id=job.id, created=created, indexed=indexed)
