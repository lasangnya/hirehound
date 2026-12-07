"""Database tests: the migrated schema behaves as the models promise."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.models import (
    Job,
    JobSource,
    LlmCall,
    LlmCallPayload,
    LlmCallStatus,
    Profile,
    RemoteType,
)


def make_job(**overrides: object) -> Job:
    fields: dict[str, object] = {
        "source": JobSource.BUNDESAGENTUR,
        "source_id": "10000-1234567890-S",
        "url": "https://example.com/jobs/1",
        "title": "Backend Engineer (Python)",
        "company": "Example GmbH",
        "location": "Berlin",
        "description": "We build things with FastAPI.",
        "raw": {"id": "10000-1234567890-S"},
    } | overrides
    return Job(**fields)


async def test_job_defaults_and_enum_values(session: AsyncSession) -> None:
    job = make_job()
    session.add(job)
    await session.flush()  # send INSERT, get server defaults back
    await session.refresh(job)

    assert isinstance(job.id, uuid.UUID)
    assert job.remote is RemoteType.UNKNOWN
    assert job.created_at.tzinfo is not None
    # Stored as the enum's value, not its Python name
    stored = await session.scalar(text("SELECT source FROM jobs WHERE id = :id"), {"id": job.id})
    assert stored == "bundesagentur"


async def test_same_job_from_same_source_is_rejected(session: AsyncSession) -> None:
    session.add(make_job())
    await session.flush()

    session.add(make_job(url="https://example.com/other"))
    with pytest.raises(IntegrityError, match="uq_jobs_source_source_id"):
        await session.flush()


async def test_same_source_id_from_other_source_is_fine(session: AsyncSession) -> None:
    session.add_all([make_job(), make_job(source=JobSource.GREENHOUSE)])
    await session.flush()

    assert len((await session.scalars(select(Job))).all()) == 2


async def test_only_one_active_profile(session: AsyncSession) -> None:
    session.add_all(
        [
            Profile(label="Old CV", cv_text="...", is_active=False),
            Profile(label="Another old CV", cv_text="...", is_active=False),
            Profile(label="Main CV", cv_text="...", is_active=True),
        ]
    )
    await session.flush()  # many inactive + one active is fine

    session.add(Profile(label="Second active", cv_text="...", is_active=True))
    with pytest.raises(IntegrityError, match="uq_profiles_one_active"):
        await session.flush()


async def test_llm_call_cost_is_exact_and_payload_is_deleted_with_call(
    session: AsyncSession,
) -> None:
    call = LlmCall(
        provider="ollama",
        model="test-model",
        purpose="cv_parse",
        status=LlmCallStatus.OK,
        input_tokens=1200,
        output_tokens=300,
        latency_ms=850,
        cost_usd=Decimal("0.000123"),
    )
    session.add(call)
    await session.flush()
    session.add(LlmCallPayload(call_id=call.id, request={"messages": []}, response="{}"))
    await session.flush()

    total = await session.scalar(text("SELECT sum(cost_usd) * 3 FROM llm_calls"))
    assert total == Decimal("0.000369")  # a float would give 0.00036899999...

    await session.execute(text("DELETE FROM llm_calls WHERE id = :id"), {"id": call.id})
    remaining = await session.scalar(text("SELECT count(*) FROM llm_call_payloads"))
    assert remaining == 0


async def test_pgvector_extension_is_installed(session: AsyncSession) -> None:
    version = await session.scalar(
        text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    )
    assert version is not None
