"""Provider-independent LLM layer. Use `LlmClient` (built by `build_llm_client`)."""

from api.llm.client import LlmClient, build_llm_client
from api.llm.errors import (
    BudgetExceededError,
    ConfigLlmError,
    InvalidOutputError,
    LlmError,
    OutputTruncatedError,
    PermanentLlmError,
    RefusalError,
    TransientLlmError,
)
from api.llm.types import EmbedResult, LlmResult, Message, Purpose, Tier, ToolCall, ToolSpec

__all__ = [
    "BudgetExceededError",
    "ConfigLlmError",
    "EmbedResult",
    "InvalidOutputError",
    "LlmClient",
    "LlmError",
    "LlmResult",
    "OutputTruncatedError",
    "Message",
    "PermanentLlmError",
    "Purpose",
    "RefusalError",
    "Tier",
    "ToolCall",
    "ToolSpec",
    "TransientLlmError",
    "build_llm_client",
]
