"""Ollama provider: local models, free, nothing leaves your machine.

Ollama serves the same Chat Completions API as OpenAI at /v1, so this reuses
OpenAIProvider: same request, same structured output, same response parsing.
Differences: no API key, `max_tokens` instead of `max_completion_tokens`, and
error messages that say what to do locally.
"""

from typing import Any

import openai

from api.llm.errors import LlmError, PermanentLlmError, TransientLlmError
from api.llm.providers.openai import OpenAIProvider, translate_error

DEFAULT_BASE_URL = "http://localhost:11434/v1"


class OllamaProvider(OpenAIProvider):
    name = "ollama"
    token_limit_field = "max_tokens"

    def __init__(self, base_url: str = DEFAULT_BASE_URL, http_client: Any = None) -> None:
        # The SDK insists on a key; Ollama ignores it
        super().__init__(api_key="ollama", base_url=base_url, http_client=http_client)
        self._base_url = base_url

    def _translate(self, error: openai.OpenAIError) -> LlmError:
        if isinstance(error, openai.APIConnectionError) and not isinstance(
            error, openai.APITimeoutError
        ):
            # Retried, then the fallback model (if any) takes over
            return TransientLlmError(
                f"can't reach Ollama at {self._base_url}: is it running? "
                f"(start the Ollama app, or: docker compose --profile ollama up -d) [{error}]"
            )
        if isinstance(error, openai.NotFoundError):
            return PermanentLlmError(
                f"Ollama doesn't have this model: run `ollama pull <model>` first [{error}]"
            )
        return translate_error(error)
