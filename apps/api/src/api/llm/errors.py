"""LLM errors. Providers translate their SDK's errors into these, so the
client's retry/fallback logic never depends on a specific SDK."""


class LlmError(Exception):
    """Base class. `fallback_useful`: could another model succeed?"""

    fallback_useful = True


class TransientLlmError(LlmError):
    """Worth retrying the same model: rate limit, timeout, network, 5xx."""


class PermanentLlmError(LlmError):
    """Retrying the same request won't help (bad request, unknown model)."""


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
