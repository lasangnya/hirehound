"""The interface every LLM provider implements (OpenAI, Ollama)."""

from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel

from api.llm.types import EmbeddingResponse, Message, ProviderResponse


class Provider(Protocol):
    """Structural interface: any class with these members is a Provider
    (no inheritance needed, like a Kotlin interface checked by shape)."""

    name: str

    async def complete(
        self,
        *,
        model: str,
        messages: Sequence[Message],
        schema: type[BaseModel] | None,
        max_output_tokens: int,
        timeout_s: float,
    ) -> ProviderResponse:
        """One request, no retries. With `schema`, the output must be JSON for it.

        Raises TransientLlmError, PermanentLlmError, ConfigLlmError or RefusalError.
        """
        ...

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        """One embeddings request for all `texts`, no retries. Same errors as complete()."""
        ...
