"""One real call to the provider of the configured small model.
OpenAI: costs a fraction of a cent. ollama/...: free, needs Ollama running.

Skipped unless you opt in:  HIREHOUND_RUN_LIVE_TESTS=1 uv run pytest -m live
"""

import os

import pytest
from pydantic import BaseModel

from api.config import Settings
from api.llm.client import build_providers
from api.llm.routing import parse_model
from api.llm.types import Message

pytestmark = pytest.mark.live


class Answer(BaseModel):
    capital: str


@pytest.mark.skipif(not os.environ.get("HIREHOUND_RUN_LIVE_TESTS"), reason="live tests are opt-in")
async def test_real_structured_call() -> None:
    settings = Settings()
    ref = parse_model(settings.llm_small_model)
    provider = build_providers(settings)[ref.provider]

    response = await provider.complete(
        model=ref.name,
        messages=[Message(role="user", content="What is the capital of Germany?")],
        schema=Answer,
        max_output_tokens=200,
        timeout_s=60,
    )

    assert Answer.model_validate_json(response.text).capital.lower() == "berlin"
    assert response.input_tokens > 0 and response.output_tokens > 0
