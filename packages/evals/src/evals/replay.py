"""Record and replay LLM calls, so evals run in CI without an API key.

Record (locally, with a key): every call goes to the real provider and its
answer is saved, keyed by a hash of the exact request. Replay (CI): answers
come only from the file; a request it hasn't seen is a miss, an error that says
to re-record. A changed prompt, CV or ad changes the request, so a stale cache
can't hide a change: it fails.

The cache also stores the model names it was recorded with. A replayed eval
uses those, not the .env ones, so local runs and CI ask for the same thing.

Embedding vectors are stored as base64 float32 bytes (pgvector stores float32
too, so nothing is lost): about 8 KB per vector instead of ~30 KB as JSON numbers.
"""

import base64
import hashlib
import json
from array import array
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path

from api.llm import ConfigLlmError
from api.llm.providers.base import Provider
from api.llm.types import EmbeddingResponse, Message, ProviderResponse, ToolCall, ToolSpec
from pydantic import BaseModel, Field


class Mode(StrEnum):
    RECORD = "record"
    REPLAY = "replay"


class CacheMissError(ConfigLlmError):
    """Replay asked for a call that isn't in the cache. ConfigLlmError: no
    fallback model is tried, since nothing else is in the cache either."""


class Models(BaseModel):
    """The models a cache was recorded with (api.config's llm_* settings)."""

    small: str
    strong: str
    fallback: str | None
    embedding: str


class _Completion(BaseModel):
    text: str
    input_tokens: int
    cached_input_tokens: int = 0
    output_tokens: int
    tool_calls: list[ToolCall] = []


class _Embedding(BaseModel):
    vector: str  # base64 of float32 bytes
    tokens: int  # this text's share of the call's input tokens (estimated)


class CacheFile(BaseModel):
    models: Models
    completions: dict[str, _Completion] = Field(default_factory=dict)
    embeddings: dict[str, _Embedding] = Field(default_factory=dict)


class ReplayCache:
    """The cache file, plus which entries this run used (record mode saves only
    those, so entries for old prompts or removed ads don't pile up)."""

    def __init__(self, path: Path, data: CacheFile) -> None:
        self.path = path
        self.data = data
        self.used: set[str] = set()
        self.misses: list[str] = []  # what replay couldn't answer, for the error report

    @classmethod
    def load(cls, path: Path) -> "ReplayCache":
        return cls(path, CacheFile.model_validate_json(path.read_text()))

    def save(self) -> None:
        kept = CacheFile(
            models=self.data.models,
            completions={k: v for k, v in self.data.completions.items() if k in self.used},
            embeddings={k: v for k, v in self.data.embeddings.items() if k in self.used},
        )
        # Sorted keys and one entry per line: re-recording gives small diffs
        self.path.write_text(json.dumps(kept.model_dump(), indent=1, sort_keys=True) + "\n")


def completion_key(
    model: str,
    messages: Sequence[Message],
    schema: type[BaseModel] | None,
    max_output_tokens: int,
    tools: Sequence[ToolSpec] = (),
) -> str:
    request: dict[str, object] = {
        "model": model,
        # as_log() leaves out empty tool fields: keys of plain calls stay as they were
        "messages": [message.as_log() for message in messages],
        # The whole JSON Schema, not the class name: a changed field description
        # is a changed prompt
        "schema": schema.model_json_schema() if schema else None,
        "max_output_tokens": max_output_tokens,
    }
    if tools:  # only when used, for the same reason
        request["tools"] = [
            {"name": t.name, "description": t.description,
             "parameters": t.parameters.model_json_schema()}
            for t in tools
        ]  # fmt: skip
    return _hash(json.dumps(request, sort_keys=True))


def embedding_key(model: str, text: str) -> str:
    """Per text, not per call: re-indexing one changed ad reuses all other vectors."""
    return _hash(json.dumps([model, text]))


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def encode_vector(vector: list[float]) -> str:
    return base64.b64encode(array("f", vector).tobytes()).decode()


def decode_vector(encoded: str) -> list[float]:
    return array("f", base64.b64decode(encoded)).tolist()


class ReplayProvider:
    """A Provider (see api.llm.providers.base) that answers from the cache.
    In record mode, misses go to `inner`, the real provider, and are saved."""

    def __init__(self, cache: ReplayCache, mode: Mode, inner: Provider | None = None) -> None:
        if mode is Mode.RECORD and inner is None:
            raise ValueError("record mode needs the real provider")
        self.name = inner.name if inner else "replay"
        self._cache = cache
        self._mode = mode
        self._inner = inner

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
        key = completion_key(model, messages, schema, max_output_tokens, tools)
        cached = self._cache.data.completions.get(key)
        if cached is None:
            if self._inner is None:
                self._miss(f"completion for {model} ({schema.__name__ if schema else 'text'})")
            assert self._inner is not None
            response = await self._inner.complete(
                model=model,
                messages=messages,
                schema=schema,
                max_output_tokens=max_output_tokens,
                timeout_s=timeout_s,
                tools=tools,
            )
            cached = _Completion.model_validate(response.model_dump())
            self._cache.data.completions[key] = cached
        self._cache.used.add(key)
        return ProviderResponse.model_validate(cached.model_dump())

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        keys = [embedding_key(model, text) for text in texts]
        store = self._cache.data.embeddings
        missing = [i for i, key in enumerate(keys) if key not in store]
        if missing:
            if self._inner is None:
                self._miss(f"{len(missing)} of {len(texts)} embeddings for {model}")
            assert self._inner is not None
            response = await self._inner.embed(
                model=model, texts=[texts[i] for i in missing], timeout_s=timeout_s
            )
            # The API reports tokens per call; share them out by length
            chars = sum(len(texts[i]) for i in missing) or 1
            for i, vector in zip(missing, response.vectors, strict=True):
                tokens = round(response.input_tokens * len(texts[i]) / chars)
                store[keys[i]] = _Embedding(vector=encode_vector(vector), tokens=tokens)
        self._cache.used.update(keys)
        return EmbeddingResponse(
            vectors=[decode_vector(store[key].vector) for key in keys],
            input_tokens=sum(store[key].tokens for key in keys),
        )

    def _miss(self, what: str) -> None:
        self._cache.misses.append(what)
        raise CacheMissError(
            f"not in the replay cache: {what}. A prompt, the CV, an ad or a model "
            "changed: re-record with `--record` (needs an API key)"
        )
