"""Provider-independent types for LLM calls."""

from decimal import Decimal
from enum import StrEnum
from typing import Literal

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
    TRY_IT = "try_it"

    @property
    def tier(self) -> Tier:
        return _STRONG_PURPOSES.get(self, Tier.SMALL)


_STRONG_PURPOSES = {Purpose.CV_TAILOR: Tier.STRONG, Purpose.COVER_LETTER: Tier.STRONG}


class Message(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ProviderResponse(BaseModel):
    """What a provider returns for one successful call."""

    text: str
    input_tokens: int
    cached_input_tokens: int = 0  # part of input_tokens, billed cheaper
    output_tokens: int


class LlmResult[T](BaseModel):
    """A validated result plus what it cost. `T` is a Pydantic model or str."""

    value: T
    model: str
    used_fallback: bool
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: int
