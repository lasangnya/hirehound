"""LLM errors. Providers translate their SDK's errors into these, so the
client's retry/fallback logic never depends on a specific SDK."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # only for the type hint: types.py doesn't need errors.py
    from api.llm.types import ProviderResponse


class LlmError(Exception):
    """Base class. `fallback_useful`: could another model succeed?"""

    fallback_useful = True


class TransientLlmError(LlmError):
    """Worth retrying the same model: rate limit, timeout, network, 5xx."""


class PermanentLlmError(LlmError):
    """Retrying the same request won't help (bad request, unknown model)."""


class OutputTruncatedError(PermanentLlmError):
    """The answer hit the output token limit. The call was still paid for, so
    the error carries the response (with its token usage) for the cost log.
    Reasoning models count their hidden thinking against the limit too."""

    def __init__(self, message: str, response: "ProviderResponse") -> None:
        super().__init__(message)
        self.response = response


class ConfigLlmError(PermanentLlmError):
    """Bad key, no permission, quota used up: no model will work. Fix settings."""

    fallback_useful = False


class InvalidOutputError(LlmError):
    """The model's output failed validation, even after a repair attempt."""


class RefusalError(LlmError):
    """The model refused to answer. Another model would likely refuse too."""

    fallback_useful = False


class BudgetExceededError(LlmError):
    """This month's LLM spend reached HIREHOUND_LLM_MONTHLY_BUDGET_USD."""

    fallback_useful = False
