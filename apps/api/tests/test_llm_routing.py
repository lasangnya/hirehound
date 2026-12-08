import pytest

from api.llm.routing import ModelRef, parse_model


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("gpt-6-luna", ModelRef("openai", "gpt-6-luna")),  # no prefix: OpenAI
        ("openai/gpt-6-luna", ModelRef("openai", "gpt-6-luna")),
        ("ollama/qwen3:8b", ModelRef("ollama", "qwen3:8b")),
        # Ollama names may contain "/"; only the first, known prefix is split off
        ("ollama/hf.co/org/model:Q4", ModelRef("ollama", "hf.co/org/model:Q4")),
        ("someone/model", ModelRef("openai", "someone/model")),  # unknown prefix: kept
        ("ollama/", ModelRef("openai", "ollama/")),  # prefix without a model
    ],
)
def test_parse_model(spec: str, expected: ModelRef) -> None:
    assert parse_model(spec) == expected
