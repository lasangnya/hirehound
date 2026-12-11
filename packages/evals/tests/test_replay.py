from collections.abc import Sequence
from pathlib import Path

import pytest
from api.llm.types import EmbeddingResponse, Message, ProviderResponse, ToolSpec
from pydantic import BaseModel

from evals.replay import (
    CacheFile,
    CacheMissError,
    Mode,
    Models,
    ReplayCache,
    ReplayProvider,
    completion_key,
    decode_vector,
    encode_vector,
)

MODELS = Models(small="gpt-x", strong="gpt-y", fallback=None, embedding="emb-z")
MESSAGES = [Message(role="user", content="Rank these jobs")]


class Answer(BaseModel):
    score: int


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.calls = 0
        self.embedded: list[str] = []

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
        self.calls += 1
        return ProviderResponse(text='{"score": 7}', input_tokens=10, output_tokens=3)

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        self.embedded += texts
        return EmbeddingResponse(
            vectors=[[float(len(t)), 0.5] for t in texts], input_tokens=4 * len(texts)
        )


def _cache(tmp_path: Path) -> ReplayCache:
    return ReplayCache(tmp_path / "replay.json", CacheFile(models=MODELS))


async def _complete(provider: ReplayProvider, content: str = "Rank these jobs") -> str:
    response = await provider.complete(
        model="gpt-x",
        messages=[Message(role="user", content=content)],
        schema=Answer,
        max_output_tokens=100,
        timeout_s=1,
    )
    return response.text


async def test_record_then_replay_from_the_saved_file(tmp_path: Path) -> None:
    inner = FakeProvider()
    cache = _cache(tmp_path)
    recorder = ReplayProvider(cache, Mode.RECORD, inner)
    assert await _complete(recorder) == '{"score": 7}'
    assert await _complete(recorder) == '{"score": 7}'
    assert inner.calls == 1  # the second identical request came from the cache
    cache.save()

    replayer = ReplayProvider(ReplayCache.load(cache.path), Mode.REPLAY)
    assert await _complete(replayer) == '{"score": 7}'


async def test_replay_miss_is_an_error_and_is_counted(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    with pytest.raises(CacheMissError, match="re-record"):
        await _complete(ReplayProvider(cache, Mode.REPLAY), "a changed prompt")
    assert len(cache.misses) == 1


def test_key_changes_with_the_prompt_and_the_schema() -> None:
    class Other(BaseModel):
        score: int
        reason: str

    key = completion_key("gpt-x", MESSAGES, Answer, 100)
    assert key == completion_key("gpt-x", MESSAGES, Answer, 100)
    assert key != completion_key("gpt-x", [Message(role="user", content="Rank")], Answer, 100)
    assert key != completion_key("gpt-x", MESSAGES, Other, 100)
    assert key != completion_key("gpt-y", MESSAGES, Answer, 100)


async def test_embeddings_are_cached_per_text(tmp_path: Path) -> None:
    inner = FakeProvider()
    recorder = ReplayProvider(_cache(tmp_path), Mode.RECORD, inner)
    await recorder.embed(model="emb-z", texts=["one", "three"], timeout_s=1)
    response = await recorder.embed(model="emb-z", texts=["three", "five!"], timeout_s=1)
    assert inner.embedded == ["one", "three", "five!"]  # "three" wasn't sent twice
    assert response.vectors == [[5.0, 0.5], [5.0, 0.5]]
    # "three": its share of the first call (8 tokens by length: 3 + 5); "five!": 4
    assert response.input_tokens == 5 + 4


async def test_save_keeps_only_entries_this_run_used(tmp_path: Path) -> None:
    cache = _cache(tmp_path)
    recorder = ReplayProvider(cache, Mode.RECORD, FakeProvider())
    await _complete(recorder, "old prompt")
    cache.save()

    second = ReplayCache.load(cache.path)
    await _complete(ReplayProvider(second, Mode.RECORD, FakeProvider()), "new prompt")
    second.save()
    assert len(ReplayCache.load(cache.path).data.completions) == 1


def test_vectors_round_trip_as_float32() -> None:
    vector = [0.1, -0.25, 3.0]
    decoded = decode_vector(encode_vector(vector))
    assert decoded == pytest.approx(vector, rel=1e-6)
    assert decoded[1:] == [-0.25, 3.0]  # exactly representable values stay exact
