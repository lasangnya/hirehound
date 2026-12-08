"""Dependencies shared by the routes."""

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings, get_settings
from api.db import get_session
from api.llm import LlmClient, build_llm_client
from api.models import Profile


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
