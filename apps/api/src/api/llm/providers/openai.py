"""OpenAI provider, via the Chat Completions API.

Chat Completions (not the newer Responses API) because Ollama and many other
servers speak the same format. OllamaProvider (ollama.py) is a subclass.
"""

from collections.abc import Sequence
from typing import Any

import openai
from openai import AsyncOpenAI

# Private helper, but it's what the SDK itself uses to build strict schemas.
# The SDK version is pinned in uv.lock and test_llm_openai_provider covers it.
from openai.lib._pydantic import to_strict_json_schema
from pydantic import BaseModel

from api.llm.errors import (
    ConfigLlmError,
    LlmError,
    OutputTruncatedError,
    PermanentLlmError,
    RefusalError,
    TransientLlmError,
)
from api.llm.types import EmbeddingResponse, Message, ProviderResponse, ToolCall, ToolSpec


class OpenAIProvider:
    name = "openai"
    # Newer OpenAI name for the output limit; Ollama only knows "max_tokens"
    token_limit_field = "max_completion_tokens"

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        http_client: Any = None,  # tests pass a fake transport here
    ) -> None:
        # max_retries=0: our client does retries, so every attempt is logged
        self._client = AsyncOpenAI(
            api_key=api_key, base_url=base_url, max_retries=0, http_client=http_client
        )

    async def complete(
        self,
        *,
        model: str,
        messages: Sequence[Message],
        schema: type[BaseModel] | None,
        max_output_tokens: int,
        timeout_s: float,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResponse:
        extra: dict[str, Any] = {self.token_limit_field: max_output_tokens}
        if tools:
            # Strict function calling: the arguments are constrained to the schema
            extra["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": to_strict_json_schema(tool.parameters),
                        "strict": True,
                    },
                }
                for tool in tools
            ]
        if schema is not None:
            # Structured Outputs: the API constrains the output to this schema
            extra["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "schema": to_strict_json_schema(schema),
                    "strict": True,
                },
            }

        try:
            completion = await self._client.chat.completions.create(
                model=model,
                messages=[to_openai_message(m) for m in messages],  # type: ignore[misc]
                timeout=timeout_s,
                **extra,
            )
        except openai.OpenAIError as error:
            raise self._translate(error) from error

        choice = completion.choices[0]
        usage = completion.usage
        details = usage.prompt_tokens_details if usage else None
        response = ProviderResponse(
            text=choice.message.content or "",
            input_tokens=usage.prompt_tokens if usage else 0,
            cached_input_tokens=(details.cached_tokens or 0) if details else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            tool_calls=[
                ToolCall(id=call.id, name=call.function.name, arguments=call.function.arguments)
                for call in choice.message.tool_calls or []
                if call.type == "function"
            ],
        )
        if choice.message.refusal:
            raise RefusalError(choice.message.refusal)
        if choice.finish_reason == "length":
            # Paid for: the response goes with the error so its cost is logged
            raise OutputTruncatedError(
                f"output cut off at max_output_tokens={max_output_tokens} "
                f"({response.output_tokens} tokens, reasoning included)",
                response,
            )
        if choice.finish_reason == "content_filter":
            raise RefusalError("blocked by the content filter")
        return response

    def _translate(self, error: openai.OpenAIError) -> LlmError:
        return translate_error(error)

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        try:
            response = await self._client.embeddings.create(
                model=model, input=list(texts), timeout=timeout_s
            )
        except openai.OpenAIError as error:
            raise self._translate(error) from error
        # The API may return items out of order; `index` says which text each is for
        ordered = sorted(response.data, key=lambda item: item.index)
        return EmbeddingResponse(
            vectors=[item.embedding for item in ordered],
            input_tokens=response.usage.prompt_tokens,
        )


def to_openai_message(message: Message) -> dict[str, Any]:
    """Our Message -> the Chat Completions format (tool calls are nested there)."""
    data: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        data["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        data["tool_call_id"] = message.tool_call_id
    return data


def translate_error(error: openai.OpenAIError) -> LlmError:
    """SDK errors -> our errors, which decide retry and fallback."""
    message = f"{type(error).__name__}: {error}"
    if isinstance(error, openai.RateLimitError):
        # 429 is usually "slow down", but "insufficient_quota" means no credit left
        if error.code == "insufficient_quota":
            return ConfigLlmError(message)
        return TransientLlmError(message)
    if isinstance(error, openai.APITimeoutError | openai.APIConnectionError):
        return TransientLlmError(message)
    if isinstance(error, openai.InternalServerError):  # 5xx
        return TransientLlmError(message)
    if isinstance(error, openai.AuthenticationError | openai.PermissionDeniedError):
        return ConfigLlmError(message)
    return PermanentLlmError(message)  # 400, 404 (unknown model), 422, ...
