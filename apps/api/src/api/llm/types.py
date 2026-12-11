"""Provider-independent types for LLM calls."""

from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel


class Tier(StrEnum):
    SMALL = "small"  # cheap and fast: extraction, scoring
    STRONG = "strong"  # best quality: letters, tailored CVs


class Purpose(StrEnum):
    """Why a call is made. Decides the model tier and labels the cost log."""

    CV_PARSE = "cv_parse"
    FIT_VERDICT = "fit_verdict"
    CV_TAILOR = "cv_tailor"
    COVER_LETTER = "cover_letter"
    EMBED_JOB = "embed_job"  # job ad sections, for search
    EMBED_QUERY = "embed_query"  # CV skills and experience, to search with
    RERANK = "rerank"  # score the top search candidates against the CV
    SKILL_NAMES = "skill_names"  # merge names of the same skill, for skill gaps
    APPLY_AGENT = "apply_agent"  # the apply agent choosing its next step (tool calls)
    FACT_CHECK = "fact_check"  # is every sentence of a draft backed by the CV?
    LETTER_JUDGE = "letter_judge"  # evals: grade a cover letter against a rubric
    TRY_IT = "try_it"

    @property
    def tier(self) -> Tier:
        return _STRONG_PURPOSES.get(self, Tier.SMALL)


_STRONG_PURPOSES = {
    Purpose.CV_TAILOR: Tier.STRONG,
    Purpose.COVER_LETTER: Tier.STRONG,
    Purpose.LETTER_JUDGE: Tier.STRONG,  # a judge should be at least as strong as the writer
}


class ToolCall(BaseModel):
    """The model asking to run a tool. Only a request: our code decides."""

    id: str  # the provider's id; the tool's result message refers to it
    name: str
    arguments: str  # JSON text as the model wrote it, not yet validated


class ToolSpec(BaseModel):
    """A tool as the model sees it: a name, what it does, and its arguments."""

    name: str
    description: str
    parameters: type[BaseModel]  # sent as JSON Schema


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] = []  # assistant: tools it wants run
    tool_call_id: str | None = None  # tool: which call this is the result of

    def as_log(self) -> dict[str, Any]:
        """For logs and cache keys. Empty tool fields are left out, so plain
        messages dump as before (the eval replay cache keys depend on it)."""
        return self.model_dump(exclude_defaults=True)


class ProviderResponse(BaseModel):
    """What a provider returns for one successful call."""

    text: str
    input_tokens: int
    cached_input_tokens: int = 0  # part of input_tokens, billed cheaper
    output_tokens: int
    tool_calls: list[ToolCall] = []


class EmbeddingResponse(BaseModel):
    """What a provider returns for one embeddings call: one vector per text, in order."""

    vectors: list[list[float]]
    input_tokens: int


class EmbedResult(BaseModel):
    vectors: list[list[float]]
    model: str
    input_tokens: int
    cost_usd: Decimal
    latency_ms: int


class LlmResult[T](BaseModel):
    """A validated result plus what it cost. `T` is a Pydantic model or str."""

    value: T
    model: str
    used_fallback: bool
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: int
