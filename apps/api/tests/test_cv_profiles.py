from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.cv.profiles import save_active_profile
from api.cv.schema import ParsedCv
from api.models import Profile
from tests.cv_samples import SAMPLE_CV_TEXT
from tests.test_cv_parser import parsed_reply


async def test_new_import_becomes_the_only_active_profile(session: AsyncSession) -> None:
    parsed = ParsedCv.model_validate(parsed_reply())
    first = await save_active_profile(session, label="v1", cv_text=SAMPLE_CV_TEXT, parsed=parsed)
    second = await save_active_profile(session, label="v2", cv_text=SAMPLE_CV_TEXT, parsed=parsed)

    active = (await session.scalars(select(Profile).where(Profile.is_active))).all()
    assert [p.id for p in active] == [second.id]
    await session.refresh(first)
    assert first.is_active is False
    assert second.parsed is not None and second.parsed["skills"][0]["name"] == "Kotlin"
