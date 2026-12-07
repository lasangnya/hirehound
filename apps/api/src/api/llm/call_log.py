"""Where LLM calls are recorded (llm_calls, llm_call_payloads) and how much
has been spent this month."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.models import LlmCall, LlmCallPayload, LlmCallStatus


class CallRecord(BaseModel):
    provider: str
    model: str
    purpose: str
    status: LlmCallStatus
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int
    cost_usd: Decimal = Decimal(0)
    error: str | None = None
    # Only stored when payload storage is on
    request: dict[str, Any] | None = None
    response: str | None = None


class CallLog(Protocol):
    async def record(self, record: CallRecord) -> None: ...

    async def spent_this_month(self) -> Decimal: ...


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class DbCallLog:
    """Writes each call in its own short transaction, so the cost is logged even
    if the caller's work fails and rolls back."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], store_payloads: bool):
        self._sessionmaker = sessionmaker
        self._store_payloads = store_payloads

    async def record(self, record: CallRecord) -> None:
        async with self._sessionmaker() as session, session.begin():
            call = LlmCall(
                provider=record.provider,
                model=record.model,
                purpose=record.purpose,
                status=record.status,
                input_tokens=record.input_tokens,
                output_tokens=record.output_tokens,
                latency_ms=record.latency_ms,
                cost_usd=record.cost_usd,
                error=record.error[:2000] if record.error else None,
            )
            session.add(call)
            if self._store_payloads and record.request is not None:
                await session.flush()  # get call.id for the payload row
                session.add(
                    LlmCallPayload(
                        call_id=call.id, request=record.request, response=record.response
                    )
                )

    async def spent_this_month(self) -> Decimal:
        async with self._sessionmaker() as session:
            total = await session.scalar(
                select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(
                    LlmCall.created_at >= month_start()
                )
            )
        return Decimal(total or 0)
