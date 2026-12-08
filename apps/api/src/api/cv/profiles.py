"""Saving CV versions. The newest import becomes the one active profile."""

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from api.cv.schema import ParsedCv
from api.models import Profile


async def save_active_profile(
    session: AsyncSession, *, label: str, cv_text: str, parsed: ParsedCv
) -> Profile:
    """Deactivates the current profile and adds the new one, in one transaction
    (the caller commits). The database allows only one active row."""
    await session.execute(update(Profile).where(Profile.is_active).values(is_active=False))
    # Flush the UPDATE first, or the INSERT could hit uq_profiles_one_active
    await session.flush()
    profile = Profile(
        label=label,
        cv_text=cv_text,
        parsed=parsed.model_dump(mode="json"),
        is_active=True,
    )
    session.add(profile)
    await session.flush()
    return profile
