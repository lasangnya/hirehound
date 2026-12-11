"""OpenAIProvider against a fake HTTP server: real SDK code, no network, no cost."""

import json
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from api.llm import (
    ConfigLlmError,
    OutputTruncatedError,
    PermanentLlmError,
    RefusalError,
    TransientLlmError,
)
from api.llm.errors import LlmError
from api.llm.providers.openai import OpenAIProvider
from api.llm.types import Message, ToolCall, ToolSpec


class Skills(BaseModel):
    skills: list[str]
    years: int | None = None


def completion(
    content: str | None = '{"skills": ["Python"], "years": 3}',
    finish_reason: str = "stop",
    refusal: str | None = None,
) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-6-luna-2026-11-01",
        "choices": [
            {
                "index": 0,
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content, "refusal": refusal},
            }
        ],
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "total_tokens": 150,
            "prompt_tokens_details": {"cached_tokens": 64},
        },
    }


def provider_returning(
    status: int, body: dict[str, Any], seen: list[httpx2.Request] | None = None
) -> OpenAIProvider:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        return httpx2.Response(status, json=body)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return OpenAIProvider(api_key="sk-test", http_client=client)


async def call(provider: OpenAIProvider, schema: type[BaseModel] | None = Skills) -> Any:
    return await provider.complete(
        model="gpt-6-luna",
        messages=[Message(role="user", content="hi")],
        schema=schema,
        max_output_tokens=500,
        timeout_s=5,
    )


async def test_sends_strict_schema_and_reads_usage() -> None:
    seen: list[httpx2.Request] = []
    response = await call(provider_returning(200, completion(), seen))

    body = json.loads(seen[0].content)
    assert body["model"] == "gpt-6-luna"
    assert body["max_completion_tokens"] == 500
    schema = body["response_format"]["json_schema"]
    assert schema["name"] == "Skills" and schema["strict"] is True
    # Strict mode: every field required, no extra fields allowed
    assert schema["schema"]["required"] == ["skills", "years"]
    assert schema["schema"]["additionalProperties"] is False

    assert response.text == '{"skills": ["Python"], "years": 3}'
    assert (response.input_tokens, response.cached_input_tokens) == (120, 64)
    assert response.output_tokens == 30


async def test_plain_text_sends_no_response_format() -> None:
    seen: list[httpx2.Request] = []
    await call(provider_returning(200, completion("Hello"), seen), schema=None)

    assert "response_format" not in json.loads(seen[0].content)


def api_error(code: str) -> dict[str, Any]:
    return {"error": {"message": "test", "type": "test", "code": code}}


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (429, "rate_limit_exceeded", TransientLlmError),
        (429, "insufficient_quota", ConfigLlmError),  # out of credit: retrying won't help
        (500, "server_error", TransientLlmError),
        (401, "invalid_api_key", ConfigLlmError),
        (404, "model_not_found", PermanentLlmError),
        (400, "invalid_request_error", PermanentLlmError),
    ],
)
async def test_http_errors_become_our_errors(
    status: int, code: str, expected: type[LlmError]
) -> None:
    with pytest.raises(expected) as raised:
        await call(provider_returning(status, api_error(code)))
    assert type(raised.value) is expected


async def test_refusal_raises() -> None:
    with pytest.raises(RefusalError):
        await call(provider_returning(200, completion(content=None, refusal="I can't help")))


async def test_cut_off_output_raises() -> None:
    with pytest.raises(PermanentLlmError, match="cut off"):
        await call(provider_returning(200, completion('{"skills": ["Py', finish_reason="length")))


async def test_embed_keeps_the_order_of_the_texts() -> None:
    seen: list[httpx2.Request] = []
    body = {
        "object": "list",
        "model": "text-embedding-3-small",
        # Out of order on purpose: `index` says which text a vector belongs to
        "data": [
            {"object": "embedding", "index": 1, "embedding": [0.0, 1.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0, 0.0]},
        ],
        "usage": {"prompt_tokens": 7, "total_tokens": 7},
    }
    provider = provider_returning(200, body, seen)

    response = await provider.embed(model="text-embedding-3-small", texts=["a", "b"], timeout_s=5)

    assert response.vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert response.input_tokens == 7
    sent = json.loads(seen[0].content)
    assert (seen[0].url.path, sent["input"]) == ("/v1/embeddings", ["a", "b"])


async def test_cut_off_output_keeps_its_usage_for_the_cost_log() -> None:
    with pytest.raises(OutputTruncatedError) as raised:
        await call(provider_returning(200, completion('{"skills": ["Py', finish_reason="length")))

    cut = raised.value.response
    assert (cut.input_tokens, cut.output_tokens) == (120, 30)
    assert "reasoning included" in str(raised.value)


class LookUp(BaseModel):
    query: str


def tool_call_completion() -> dict[str, Any]:
    body = completion(content=None, finish_reason="tool_calls")
    body["choices"][0]["message"]["tool_calls"] = [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "look_up", "arguments": '{"query": "Kotlin"}'},
        }
    ]
    return body


async def test_tools_are_sent_strict_and_calls_are_read() -> None:
    seen: list[httpx2.Request] = []
    provider = provider_returning(200, tool_call_completion(), seen)
    earlier_call = ToolCall(id="call_0", name="look_up", arguments='{"query": "Compose"}')

    response = await provider.complete(
        model="gpt-6-luna",
        messages=[
            Message(role="user", content="hi"),
            Message(role="assistant", content="", tool_calls=[earlier_call]),
            Message(role="tool", content="3 results", tool_call_id="call_0"),
        ],
        schema=None,
        max_output_tokens=500,
        timeout_s=5,
        tools=[ToolSpec(name="look_up", description="Search", parameters=LookUp)],
    )

    body = json.loads(seen[0].content)
    [tool] = body["tools"]
    assert tool["type"] == "function"
    assert tool["function"]["name"] == "look_up"
    assert tool["function"]["strict"] is True
    assert tool["function"]["parameters"]["additionalProperties"] is False
    # Tool calls and results go in the Chat Completions shape
    assert body["messages"][1]["tool_calls"][0]["function"]["name"] == "look_up"
    assert body["messages"][2] == {"role": "tool", "content": "3 results", "tool_call_id": "call_0"}
    assert "tool_calls" not in body["messages"][0]

    assert response.text == ""
    assert response.tool_calls == [
        ToolCall(id="call_1", name="look_up", arguments='{"query": "Kotlin"}')
    ]
