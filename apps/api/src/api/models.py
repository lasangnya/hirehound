"""Database tables. Change a model, then: uv run alembic revision --autogenerate -m "..."."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    Computed,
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
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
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


# Vector size of HIREHOUND_LLM_EMBEDDING_MODEL (text-embedding-3-small).
# Another model with another size needs a migration and re-embedding.
EMBEDDING_DIMENSIONS = 1536


class ChunkSection(StrEnum):
    """What part of an ad a chunk is. Matching compares CV skills mostly
    with REQUIREMENTS and NICE_TO_HAVE, not with BENEFITS."""

    OVERVIEW = "overview"  # title, company, location: one short chunk per job
    RESPONSIBILITIES = "responsibilities"
    REQUIREMENTS = "requirements"
    NICE_TO_HAVE = "nice_to_have"
    BENEFITS = "benefits"
    ABOUT = "about"  # the company, the team
    OTHER = "other"  # unrecognised heading, or text before the first heading


class RunStatus(StrEnum):
    RUNNING = "running"
    OK = "ok"  # finished; some jobs may still have failed (see `failed`)
    ERROR = "error"  # the run itself broke off


class LlmCallStatus(StrEnum):
    OK = "ok"
    ERROR = "error"
    FALLBACK = "fallback"


class AgentRunStatus(StrEnum):
    RUNNING = "running"  # working, or stopped mid-step (a crash): resume continues
    AWAITING_APPROVAL = "awaiting_approval"  # paused before a write tool
    DONE = "done"  # the agent gave its final answer
    FAILED = "failed"  # an LLM error or a limit (steps, cost); see `error`


class ApplicationStatus(StrEnum):
    """Where an application is. The agent only ever creates READY ones."""

    READY = "ready"  # drafts approved, not sent yet
    APPLIED = "applied"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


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
    # When chunks and embeddings were last built; None or older than updated_at
    # means the job needs (re)indexing
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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


class JobChunk(Base):
    """One section of a job ad, with its embedding and full-text vector.

    Ad text is untrusted input: it's searched and quoted, never followed.
    """

    __tablename__ = "job_chunks"
    __table_args__ = (
        UniqueConstraint("job_id", "position"),
        # HNSW: an approximate nearest-neighbour graph, fast "most similar" search.
        # vector_cosine_ops: the <=> operator (cosine distance) uses this index.
        Index(
            "ix_job_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        # GIN: an inverted index (word -> rows), for full-text search on `search`
        Index("ix_job_chunks_search_gin", "search", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    position: Mapped[int]  # order within the ad, from 0
    section: Mapped[ChunkSection] = mapped_column(text_enum(ChunkSection))
    heading: Mapped[str | None] = mapped_column(Text)  # as written in the ad
    content: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))  # the job's language
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str] = mapped_column(String(128))
    # Kept up to date by Postgres from heading + content. German text gets German
    # stemming ("Entwicklerin" -> "entwickl"), everything else English.
    search: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector(CASE WHEN language = 'de' THEN 'german'::regconfig "
            "ELSE 'english'::regconfig END, coalesce(heading, '') || ' ' || content)",
            persisted=True,
        ),
    )
    created_at: Mapped[datetime] = created_at()


class Match(Base):
    """The LLM fit verdict for one job against one CV version (profile).

    Cached: computed once per (job, profile), again only when the ad changes
    (jobs.updated_at > computed_at) or a new CV is imported (new profile).
    """

    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("job_id", "profile_id"),
        Index("ix_matches_profile_id_score", "profile_id", text("score DESC")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    score: Mapped[int]  # 0-100
    verdict: Mapped[dict[str, Any]] = mapped_column(JSONB)  # FitVerdict, quote-checked
    dropped: Mapped[list[str]] = mapped_column(JSONB)  # items whose quotes weren't found
    model: Mapped[str] = mapped_column(String(128))
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6))
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SkillAlias(Base):
    """How a skill name from a verdict is counted in the skill-gap report:
    "Agile development" -> "Agile", "Protobuf" -> "Protocol Buffers".

    Shared by all CV versions (a skill's name doesn't depend on the CV). A name
    is merged once, by the LLM, and stored, so the same names cost nothing again.
    """

    __tablename__ = "skill_aliases"

    name_key: Mapped[str] = mapped_column(Text, primary_key=True)  # gaps.skill_key(name)
    skill: Mapped[str] = mapped_column(Text)  # the name it's counted under
    created_at: Mapped[datetime] = created_at()


class AgentRun(Base):
    """One run of the apply agent for one job: its whole state, so it can
    pause (waiting for approval) and resume, even after a restart.

    `messages` is the conversation with the model, tool calls and results
    included. Which tool calls still need running is read from it, so there
    is no separate "pending" column to get out of step.
    """

    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    status: Mapped[AgentRunStatus] = mapped_column(text_enum(AgentRunStatus))
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # api.llm.Message dumps
    # Drafts made by the tools: {"cv": "...", "letter": "..."}. save_application
    # saves these, never text the model passes in, so it can't change them.
    drafts: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # The user's last reason for rejecting the drafts. The draft tools pass it to
    # the writer word for word: a model asked to relay it rewrote it instead.
    feedback: Mapped[str | None] = mapped_column(Text)
    # The fact check of each draft: {"cv": FactCheck, "letter": FactCheck} dumps
    # (api/agent/fact_check.py), shown to the user with the drafts
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    steps: Mapped[int] = mapped_column(server_default=text("0"))  # model turns so far
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Application(Base):
    """A job applied to (or about to be): the tracker's rows. One per job."""

    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), unique=True
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    status: Mapped[ApplicationStatus] = mapped_column(text_enum(ApplicationStatus))
    tailored_cv: Mapped[str] = mapped_column(Text)  # Markdown
    cover_letter: Mapped[str] = mapped_column(Text)
    # A calendar date, not an instant: "applied on 3 Dec" must not move a day
    # with the time zone. Set when the user marks it applied.
    applied_on: Mapped[date | None]
    notes: Mapped[str | None] = mapped_column(Text)  # the user's own, e.g. "call on Tue"
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
