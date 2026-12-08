"""OllamaProvider against a fake HTTP server: real SDK code, no Ollama needed."""

import json

import httpx2
import pytest

from api.llm import PermanentLlmError, TransientLlmError
from api.llm.providers.ollama import OllamaProvider
from api.llm.types import Message
from tests.test_llm_openai_provider import Skills, api_error, completion


def ollama(handler: httpx2.MockTransport) -> OllamaProvider:
    return OllamaProvider(http_client=httpx2.AsyncClient(transport=handler))


async def call(provider: OllamaProvider) -> None:
    await provider.complete(
        model="qwen3:8b",
        messages=[Message(role="user", content="hi")],
        schema=Skills,
        max_output_tokens=500,
        timeout_s=5,
    )


async def test_sends_openai_format_to_local_server_with_max_tokens() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        body = completion()
        del body["usage"]["prompt_tokens_details"]  # Ollama doesn't send it
        return httpx2.Response(200, json=body)

    await call(ollama(httpx2.MockTransport(handler)))

    assert str(seen[0].url) == "http://localhost:11434/v1/chat/completions"
    body = json.loads(seen[0].content)
    assert body["model"] == "qwen3:8b"
    assert body["max_tokens"] == 500  # Ollama ignores max_completion_tokens
    assert "max_completion_tokens" not in body
    assert body["response_format"]["json_schema"]["name"] == "Skills"


async def test_not_running_is_transient_with_a_hint() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    with pytest.raises(TransientLlmError, match="is it running"):
        await call(ollama(httpx2.MockTransport(handler)))


async def test_missing_model_says_to_pull_it() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json=api_error("model_not_found"))

    with pytest.raises(PermanentLlmError, match="ollama pull"):
        await call(ollama(httpx2.MockTransport(handler)))
