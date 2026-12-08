"""Model prices, to turn token counts into money.

USD per 1M tokens, OpenAI standard tier, short context. Source:
https://developers.openai.com/api/docs/pricing (checked 2026-12-08).
Update this table when prices change or you add a model.
Local models (ollama/...) are free: their calls are still logged, at $0.
"""

from dataclasses import dataclass
from decimal import Decimal

from api.llm.routing import parse_model

ONE_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    input: Decimal
    cached_input: Decimal
    output: Decimal


PRICES: dict[str, Price] = {
    "gpt-6.2-astra": Price(Decimal("8.00"), Decimal("0.40"), Decimal("40.00")),
    "gpt-6.2-sol": Price(Decimal("2.00"), Decimal("0.10"), Decimal("10.00")),
    "gpt-6.1-sol": Price(Decimal("2.00"), Decimal("0.10"), Decimal("10.00")),
    "gpt-6.1-terra": Price(Decimal("1.00"), Decimal("0.05"), Decimal("5.00")),
    "gpt-6-luna": Price(Decimal("0.10"), Decimal("0.01"), Decimal("0.50")),
    "gpt-5.6-luna": Price(Decimal("0.20"), Decimal("0.02"), Decimal("1.20")),
    # Embeddings: input only (no output tokens, no cache discount)
    "text-embedding-3-small": Price(Decimal("0.02"), Decimal("0.02"), Decimal("0")),
}


FREE = Price(Decimal(0), Decimal(0), Decimal(0))


class UnknownModelPriceError(ValueError):
    pass


def price_for(model: str) -> Price:
    ref = parse_model(model)
    if ref.provider == "ollama":
        return FREE  # runs on your machine
    try:
        return PRICES[ref.name]
    except KeyError:
        raise UnknownModelPriceError(
            f"No price for model {model!r}: add it to api/llm/pricing.py"
        ) from None


def cost_usd(
    model: str, input_tokens: int, cached_input_tokens: int, output_tokens: int
) -> Decimal:
    """Exact cost of one call. Cached input tokens are part of input_tokens."""
    price = price_for(model)
    uncached = input_tokens - cached_input_tokens
    total = (
        uncached * price.input
        + cached_input_tokens * price.cached_input
        + output_tokens * price.output
    ) / ONE_MILLION
    return total.quantize(Decimal("0.000001"))  # matches Numeric(10, 6) in llm_calls
