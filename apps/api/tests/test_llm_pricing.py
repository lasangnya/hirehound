from decimal import Decimal

import pytest

from api.llm.pricing import UnknownModelPriceError, cost_usd


def test_cost_uses_cheaper_price_for_cached_input() -> None:
    # gpt-6-luna: $0.10 input, $0.01 cached input, $0.50 output per 1M tokens
    cost = cost_usd(
        "gpt-6-luna", input_tokens=10_000, cached_input_tokens=4_000, output_tokens=2_000
    )
    # 6,000 * 0.10 + 4,000 * 0.01 + 2,000 * 0.50 = 600 + 40 + 1,000 = 1,640 per 1M
    assert cost == Decimal("0.001640")


def test_unknown_model_has_no_price() -> None:
    with pytest.raises(UnknownModelPriceError, match="pricing.py"):
        cost_usd("gpt-imaginary", 1, 0, 1)


def test_local_models_are_free() -> None:
    assert cost_usd("ollama/qwen3:8b", 10_000, 0, 2_000) == Decimal(0)


def test_openai_prefix_is_optional() -> None:
    assert cost_usd("openai/gpt-6-luna", 10_000, 0, 0) == cost_usd("gpt-6-luna", 10_000, 0, 0)
