"""DbCallLog against the real test database."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.llm.call_log import CallRecord, DbCallLog, month_start
from api.models import LlmCall, LlmCallPayload, LlmCallStatus


def sessionmaker_for(session: AsyncSession) -> async_sessionmaker[AsyncSession]:
    """Sessions on the test's connection, so the test's rollback undoes their writes."""
    return async_sessionmaker(
        bind=session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


def record(cost: str = "0.001000") -> CallRecord:
    return CallRecord(
        provider="openai",
        model="gpt-6-luna",
        purpose="cv_parse",
        status=LlmCallStatus.OK,
        input_tokens=100,
        output_tokens=20,
        latency_ms=400,
        cost_usd=Decimal(cost),
        request={"messages": [{"role": "user", "content": "my CV ..."}]},
        response='{"skills": []}',
    )


async def count(session: AsyncSession, model: type[LlmCall] | type[LlmCallPayload]) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_payload_stored_only_when_enabled(session: AsyncSession) -> None:
    await DbCallLog(sessionmaker_for(session), store_payloads=False).record(record())
    assert (await count(session, LlmCall), await count(session, LlmCallPayload)) == (1, 0)

    await DbCallLog(sessionmaker_for(session), store_payloads=True).record(record())
    assert (await count(session, LlmCall), await count(session, LlmCallPayload)) == (2, 1)


async def test_spent_this_month_ignores_last_month(session: AsyncSession) -> None:
    log = DbCallLog(sessionmaker_for(session), store_payloads=False)
    await log.record(record("0.250000"))
    await log.record(record("0.500000"))
    session.add(
        LlmCall(
            provider="openai",
            model="gpt-6-luna",
            purpose="cv_parse",
            status=LlmCallStatus.OK,
            latency_ms=1,
            cost_usd=Decimal("9.99"),
            created_at=month_start() - timedelta(seconds=1),  # last month
        )
    )
    await session.flush()

    assert await log.spent_this_month() == Decimal("0.750000")


def test_month_start_is_first_of_month_utc() -> None:
    now = datetime(2026, 12, 8, 15, 30, tzinfo=UTC)
    assert month_start(now) == datetime(2026, 12, 1, tzinfo=UTC)
