"""Hybrid search on the test database: word-based fake embeddings (see
test_matching_indexing), scripted reranker replies."""

import json
from collections.abc import Sequence
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from api.cv.schema import ParsedCv
from api.llm import LlmClient, TransientLlmError
from api.llm.types import EmbeddingResponse, Message, ProviderResponse, ToolSpec
from api.matching.filters import FilterPrefs
from api.matching.indexing import index_pending
from api.matching.queries import Query, QueryKind
from api.matching.search import Filters, _keyword_hits, search_jobs
from api.models import ChunkSection
from tests.test_cv_parser import parsed_reply
from tests.test_llm_client import MemoryCallLog
from tests.test_matching_indexing import add_job, word_vector

KOTLIN_AD = "Dein Profil\n- Erfahrung mit Kotlin und Jetpack Compose\n- Android Apps"
# Kotlin appears only in the benefits, which aren't searched
PYTHON_AD = "Your Profile\n- Python and Django\n\nOur Offer\n- Kotlin workshops"
GO_AD = "Your Profile\n- Go and Kubernetes"


class SearchProvider:
    """Embeds with word vectors; answers generate() calls from `replies`."""

    name = "fake"

    def __init__(self, *replies: str | Exception) -> None:
        self.replies = list(replies)
        self.prompts: list[list[Message]] = []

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
        self.prompts.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ProviderResponse(text=reply, input_tokens=500, output_tokens=50)

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        return EmbeddingResponse(vectors=[word_vector(t) for t in texts], input_tokens=10)


def client(provider: SearchProvider) -> LlmClient:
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


CV = ParsedCv.model_validate(parsed_reply())  # Android engineer: Kotlin, Jetpack Compose


async def indexed_jobs(session: AsyncSession) -> SearchProvider:
    await add_job(session, "KOTLIN", KOTLIN_AD, title="Android Entwickler", language="de")
    await add_job(session, "PYTHON", PYTHON_AD, title="Backend Engineer", language="en")
    await add_job(session, "GO", GO_AD, title="Platform Engineer", language="en")
    provider = SearchProvider()
    await index_pending(session, client(provider))
    return provider


async def test_search_ranks_the_matching_job_first(session: AsyncSession) -> None:
    provider = await indexed_jobs(session)

    result = await search_jobs(session, client(provider), CV, use_reranker=False)

    assert result.matches[0].title == "Android Entwickler"
    assert result.reranked is False
    evidence = result.matches[0].evidence
    assert evidence and evidence[0].section is ChunkSection.REQUIREMENTS
    assert len({e.content for e in evidence}) == len(evidence)  # distinct sections


async def test_keyword_search_matches_german_and_english_stems(session: AsyncSession) -> None:
    await indexed_jobs(session)

    # "Compose" -> stem "compos" in both dictionaries; the German ad has "Jetpack Compose"
    query = Query(QueryKind.SKILL, "Experience with Jetpack Compose", "Jetpack Compose")
    hits = await _keyword_hits(session, query)

    assert len({hit.job_id for hit in hits}) == 1
    assert all(hit.method == "keyword" for hit in hits)


async def test_benefits_are_not_searched(session: AsyncSession) -> None:
    provider = await indexed_jobs(session)

    result = await search_jobs(session, client(provider), CV, use_reranker=False)

    python_job = next(m for m in result.matches if m.title == "Backend Engineer")
    assert all("workshops" not in e.content for e in python_job.evidence)


async def test_reranker_reorders_and_skipped_jobs_go_last(session: AsyncSession) -> None:
    provider = await indexed_jobs(session)
    plain = await search_jobs(session, client(provider), CV, use_reranker=False)
    search_order = [m.title for m in plain.matches]
    # The model scores job 2 highest, job 1 lower, skips job 3, and adds a job 9 we never sent
    scores = [{"job": 2, "score": 91}, {"job": 1, "score": 40}, {"job": 9, "score": 99}]
    provider.replies = [json.dumps({"scores": scores})]

    result = await search_jobs(session, client(provider), CV)

    assert result.reranked is True
    assert [m.title for m in result.matches] == [search_order[1], search_order[0], search_order[2]]
    assert [m.rerank_score for m in result.matches] == [91, 40, None]
    assert result.cost_usd > 0
    # The prompt marks ads as untrusted and numbers them
    system, user = provider.prompts[0]
    assert "untrusted" in system.content and '<job n="1">' in user.content


async def test_reranker_failure_keeps_the_search_order(session: AsyncSession) -> None:
    provider = await indexed_jobs(session)
    provider.replies = [TransientLlmError("503")]

    result = await search_jobs(session, client(provider), CV)

    assert result.reranked is False
    assert result.matches[0].title == "Android Entwickler"
    assert all(m.rerank_score is None for m in result.matches)


async def test_no_jobs_no_matches(session: AsyncSession) -> None:
    result = await search_jobs(session, client(SearchProvider()), CV)

    assert result.matches == []


async def test_hard_filters_hide_jobs_before_the_reranker(session: AsyncSession) -> None:
    await add_job(
        session,
        "DE",
        "Dein Profil\n- Kotlin und Jetpack Compose\n- Fließende Deutschkenntnisse (C1)",
        title="Kotlin Entwickler",
        language="de",
    )
    provider = await indexed_jobs(session)
    scores = [{"job": n, "score": 50} for n in range(1, 4)]
    provider.replies = [json.dumps({"scores": scores})]

    result = await search_jobs(
        session,
        client(provider),
        CV,
        filters=Filters(FilterPrefs()),  # CV: German B1
    )

    [hidden] = result.filtered
    assert hidden.title == "Kotlin Entwickler"
    assert hidden.reasons[0].detail == "requires German C1, you have B1"
    assert "Kotlin Entwickler" not in [m.title for m in result.matches]
    # The reranker never saw it: 3 jobs numbered, no 4th
    assert '<job n="4">' not in provider.prompts[0][1].content


async def test_the_same_ad_in_several_cities_is_one_result(session: AsyncSession) -> None:
    ad = "Dein Profil\n- Kotlin und Jetpack Compose"
    for number, city in enumerate(("Kassel", "Leipzig", "Erfurt")):
        await add_job(session, f"R-{number}", ad, title="Android Engineer (m/w/d)", location=city)
    await add_job(session, "R-9", ad, title="Android Engineer - Basel", location="Basel")
    provider = SearchProvider()
    await index_pending(session, client(provider))

    result = await search_jobs(session, client(provider), CV, use_reranker=False)

    titles = [m.title for m in result.matches]
    assert titles.count("Android Engineer (m/w/d)") == 1
    assert "Android Engineer - Basel" not in titles  # the city in the title is ignored
    [kept] = [m for m in result.matches if m.title == "Android Engineer (m/w/d)"]
    assert sorted([kept.location, *kept.other_locations]) == [
        "Basel",
        "Erfurt",
        "Kassel",
        "Leipzig",
    ]
