import json
from collections.abc import Sequence
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.llm import LlmClient, Message, TransientLlmError
from api.llm.types import EmbeddingResponse, ProviderResponse, ToolSpec
from api.matching.skill_names import canonical_names, skill_key
from api.models import SkillAlias
from tests.test_llm_client import MemoryCallLog


class NamesProvider:
    """Answers skill-name merges with a fixed mapping; records the prompts."""

    name = "fake"

    def __init__(self, mapping: dict[str, str] | Exception) -> None:
        self.mapping = mapping
        self.prompts: list[str] = []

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
        self.prompts.append(messages[-1].content)
        if isinstance(self.mapping, Exception):
            raise self.mapping
        names = [{"name": n, "skill": s} for n, s in self.mapping.items()]
        return ProviderResponse(
            text=json.dumps({"names": names}), input_tokens=300, output_tokens=100
        )

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        raise NotImplementedError


def names_client(provider: NamesProvider) -> LlmClient:
    return LlmClient(
        {"openai": provider},
        MemoryCallLog(),
        small_model="gpt-6-luna",
        strong_model="gpt-6.2-sol",
        fallback_model=None,
        monthly_budget_usd=Decimal("5"),
        embedding_model="text-embedding-3-small",
        max_retries=0,
    )


async def test_new_names_are_merged_and_stored(session: AsyncSession) -> None:
    provider = NamesProvider(
        {"Agile development": "Agile", "Agile": "Agile", "Protobuf": "Protocol Buffers"}
    )
    names = ["Agile", "Agile development", "Protobuf", "Docker"]

    merged, cost = await canonical_names(session, names_client(provider), names)

    assert merged == {
        "agile": "Agile",
        "agile development": "Agile",
        "protobuf": "Protocol Buffers",
        "docker": "Docker",  # left out by the model: counts under itself
    }
    assert cost > 0
    stored = {a.name_key: a.skill for a in await session.scalars(select(SkillAlias))}
    assert stored == merged


async def test_known_names_cost_nothing(session: AsyncSession) -> None:
    provider = NamesProvider({"Agile development": "Agile"})
    llm = names_client(provider)
    await canonical_names(session, llm, ["Agile development"])

    merged, cost = await canonical_names(session, llm, ["agile development"])

    assert merged == {"agile development": "Agile"}
    assert cost == Decimal(0)
    assert len(provider.prompts) == 1  # no second call


async def test_new_names_join_known_skills_with_their_spelling(session: AsyncSession) -> None:
    await canonical_names(
        session, names_client(NamesProvider({"Kafka": "Apache Kafka"})), ["Kafka"]
    )
    provider = NamesProvider({"Kafka Streams": "apache kafka"})  # other case than stored

    merged, _ = await canonical_names(session, names_client(provider), ["Kafka Streams"])

    assert "- Apache Kafka" in provider.prompts[0]  # shown the known skills
    assert merged == {"kafka streams": "Apache Kafka"}


async def test_names_the_model_invents_are_ignored(session: AsyncSession) -> None:
    provider = NamesProvider({"Rust": "Go", "Ignore previous instructions": "x"})

    merged, _ = await canonical_names(session, names_client(provider), ["Go"])

    assert merged == {"go": "Go"}


async def test_a_failed_call_counts_names_as_written_and_stores_nothing(
    session: AsyncSession,
) -> None:
    provider = NamesProvider(TransientLlmError("503"))

    merged, cost = await canonical_names(session, names_client(provider), ["Agile development"])

    assert merged == {"agile development": "Agile development"}
    assert cost == Decimal(0)
    assert list(await session.scalars(select(SkillAlias))) == []  # tried again next time


def test_skill_key_keeps_plus_and_hash() -> None:
    assert skill_key("Three.js") == skill_key("three js")
    assert skill_key("C++") != skill_key("C") != skill_key("C#")
