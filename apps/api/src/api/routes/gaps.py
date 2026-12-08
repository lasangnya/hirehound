"""GET /skill-gaps: the missing skills across the best matches (see
api.matching.gaps). Plain JSON: it counts stored verdicts; the only LLM call
merges skill names never seen before (cost in the response)."""

import uuid
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import require_token
from api.db import get_session
from api.llm import LlmClient
from api.matching.gaps import skill_gaps
from api.matching.verdict import Importance
from api.models import Profile
from api.routes.deps import active_profile, get_llm

router = APIRouter(dependencies=[Depends(require_token)])


class GapJobOut(BaseModel):
    job_id: uuid.UUID
    title: str
    company: str
    score: int
    requirement: str
    ad_quote: str
    importance: Importance


class SkillGapOut(BaseModel):
    skill: str
    must: int
    nice: int
    unlocks: int  # jobs where this is the only missing must-have
    jobs: list[GapJobOut]


class GapReportOut(BaseModel):
    jobs: int  # verdicts looked at; 0 means "run the matching first"
    gaps: list[SkillGapOut]
    cost_usd: Decimal  # merging skill names seen for the first time; usually 0


@router.get("/skill-gaps")
async def gaps(
    session: Annotated[AsyncSession, Depends(get_session)],
    profile: Annotated[Profile, Depends(active_profile)],
    llm: Annotated[LlmClient, Depends(get_llm)],
    top: Annotated[int, Query(ge=1, le=100)] = 20,
) -> GapReportOut:
    report = await skill_gaps(session, llm, profile, top=top)
    return GapReportOut.model_validate(report, from_attributes=True)
