"""Provider-independent LLM layer. Use `LlmClient` (built by `build_llm_client`)."""

from api.llm.client import LlmClient, build_llm_client
from api.llm.errors import (
    BudgetExceededError,
    ConfigLlmError,
    InvalidOutputError,
    LlmError,
    PermanentLlmError,
    RefusalError,
    TransientLlmError,
)
from api.llm.types import LlmResult, Message, Purpose, Tier

__all__ = [
    "BudgetExceededError",
    "ConfigLlmError",
    "InvalidOutputError",
    "LlmClient",
    "LlmError",
    "LlmResult",
    "Message",
    "PermanentLlmError",
    "Purpose",
    "RefusalError",
    "Tier",
    "TransientLlmError",
    "build_llm_client",
]
