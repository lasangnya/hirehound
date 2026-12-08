"""Which provider serves a model, read from the model setting itself.

    "gpt-6-luna"         -> openai, "gpt-6-luna"   (no prefix: OpenAI)
    "openai/gpt-6-luna"  -> openai, "gpt-6-luna"
    "ollama/qwen3:8b"    -> ollama, "qwen3:8b"

So one setting can mix providers, e.g. a free local small model with an
OpenAI strong model and fallback.
"""

from dataclasses import dataclass
from typing import Literal, get_args

ProviderName = Literal["openai", "ollama"]
PROVIDERS: tuple[ProviderName, ...] = get_args(ProviderName)
DEFAULT_PROVIDER: ProviderName = "openai"


@dataclass(frozen=True)
class ModelRef:
    provider: ProviderName
    name: str  # what the provider's API calls the model


def parse_model(spec: str) -> ModelRef:
    # Only a known prefix counts: Ollama names can contain "/" themselves
    # ("ollama/hf.co/user/model" -> ollama, "hf.co/user/model").
    prefix, _, rest = spec.partition("/")
    for provider in PROVIDERS:
        if prefix == provider and rest:
            return ModelRef(provider, rest)
    return ModelRef(DEFAULT_PROVIDER, spec)
