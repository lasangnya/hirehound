"""Database tables. Change a model, then: uv run alembic revision --autogenerate -m "..."."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CHAR,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from api.db import Base

# --- Enums: stored as plain text (no Postgres ENUM type, no CHECK), so adding
# a value is a code change only, never a migration. Python validates them.


class JobSource(StrEnum):
    BUNDESAGENTUR = "bundesagentur"
    GREENHOUSE = "greenhouse"
    ASHBY = "ashby"
    LEVER = "lever"
    LINKEDIN_EMAIL = "linkedin_email"
    CLIP = "clip"


class RemoteType(StrEnum):
    ON_SITE = "on_site"
    HYBRID = "hybrid"
    REMOTE = "remote"
    UNKNOWN = "unknown"


class RunStatus(StrEnum):
    RUNNING = "running"
    OK = "ok"  # finished; some jobs may still have failed (see `failed`)
    ERROR = "error"  # the run itself broke off


class LlmCallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    FALLBACK = "fallback"


def text_enum(enum: type[StrEnum]) -> Enum:
    """Store the enum's value ("on_site"), not its Python name ("ON_SITE")."""
    return Enum(
        enum,
        native_enum=False,
        create_constraint=False,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


# --- Shared columns


def uuid_pk() -> Mapped[uuid.UUID]:
    # default: set in Python on insert; server_default: also works for raw SQL inserts
    return mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )


def created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Tables


class Job(Base):
    """One job ad from any source. `description` is untrusted text: never instructions."""

    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("source", "source_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[JobSource] = mapped_column(text_enum(JobSource))
    source_id: Mapped[str] = mapped_column(String(255))  # the job's id at the source
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    company: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text)
    remote: Mapped[RemoteType] = mapped_column(
        text_enum(RemoteType), server_default=RemoteType.UNKNOWN.value
    )
    language: Mapped[str | None] = mapped_column(String(8))  # ISO 639-1, e.g. "en"
    seniority: Mapped[str | None] = mapped_column(String(32))
    salary_min: Mapped[int | None]
    salary_max: Mapped[int | None]
    salary_currency: Mapped[str | None] = mapped_column(CHAR(3))  # ISO 4217, e.g. "EUR"
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    description: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)  # original payload, for re-parsing
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Profile(Base):
    """A version of the user's CV. Exactly one may be active."""

    __tablename__ = "profiles"
    __table_args__ = (
        # Partial unique index: uniqueness only among rows WHERE is_active
        Index(
            "uq_profiles_one_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    label: Mapped[str] = mapped_column(Text)
    cv_text: Mapped[str] = mapped_column(Text)
    parsed: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # filled by the CV parser
    is_active: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = created_at()


class LlmCall(Base):
    """One LLM call: cost and speed only. Prompts/outputs live in llm_call_payloads."""

    __tablename__ = "llm_calls"

    id: Mapped[uuid.UUID] = uuid_pk()
    provider: Mapped[str] = mapped_column(String(32))  # ollama, openai, anthropic, gemini
    model: Mapped[str] = mapped_column(String(128))
    purpose: Mapped[str] = mapped_column(String(64))  # e.g. cv_parse, fit_verdict
    status: Mapped[LlmCallStatus] = mapped_column(text_enum(LlmCallStatus))
    input_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    latency_ms: Mapped[int]
    # Exact decimal, not float: money must add up
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class LlmCallPayload(Base):
    """Full prompt and response of a call, for debugging and evals.

    Contains CV text: only written when HIREHOUND_LLM_STORE_PAYLOADS=true (local),
    off in the cloud. Deleted together with its llm_calls row.
    """

    __tablename__ = "llm_call_payloads"

    call_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("llm_calls.id", ondelete="CASCADE"), primary_key=True
    )
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)  # messages + parameters
    response: Mapped[str | None] = mapped_column(Text)  # None if the call failed


class IngestRun(Base):
    """One fetch from one source: what came in, what was new, what failed."""

    __tablename__ = "ingest_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[JobSource] = mapped_column(text_enum(JobSource))
    status: Mapped[RunStatus] = mapped_column(text_enum(RunStatus))
    query: Mapped[dict[str, Any]] = mapped_column(JSONB)  # search terms, location, days
    fetched: Mapped[int] = mapped_column(server_default=text("0"))  # ads seen at the source
    new: Mapped[int] = mapped_column(server_default=text("0"))
    updated: Mapped[int] = mapped_column(server_default=text("0"))
    unchanged: Mapped[int] = mapped_column(server_default=text("0"))  # stored, not changed
    skipped: Mapped[int] = mapped_column(server_default=text("0"))  # filtered out
    failed: Mapped[int] = mapped_column(server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
