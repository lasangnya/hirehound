"""One real call to the configured provider. Costs a fraction of a cent.

Skipped unless you opt in:  HIREHOUND_RUN_LIVE_TESTS=1 uv run pytest -m live
"""

import os

import pytest
from pydantic import BaseModel

from api.config import Settings
from api.llm.providers.openai import OpenAIProvider
from api.llm.types import Message

pytestmark = pytest.mark.live


class Answer(BaseModel):
    capital: str


@pytest.mark.skipif(not os.environ.get("HIREHOUND_RUN_LIVE_TESTS"), reason="live tests are opt-in")
async def test_real_structured_call() -> None:
    settings = Settings()
    if settings.openai_api_key is None:
        pytest.fail("set HIREHOUND_OPENAI_API_KEY in .env to run live tests")
    provider = OpenAIProvider(
        settings.openai_api_key.get_secret_value(), base_url=settings.openai_base_url
    )

    response = await provider.complete(
        model=settings.llm_small_model,
        messages=[Message(role="user", content="What is the capital of Germany?")],
        schema=Answer,
        max_output_tokens=200,
        timeout_s=60,
    )

    assert Answer.model_validate_json(response.text).capital.lower() == "berlin"
    assert response.input_tokens > 0 and response.output_tokens > 0
