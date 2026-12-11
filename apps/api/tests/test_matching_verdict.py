"""Fit verdicts: quote checks, prompt, caching in `matches`."""

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, literal_column, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import DateTime

from api.cv.profiles import save_active_profile
from api.cv.schema import ParsedCv
from api.llm import LlmClient, TransientLlmError
from api.llm.types import EmbeddingResponse, Message, ProviderResponse, ToolSpec
from api.matching.indexing import index_pending
from api.matching.verdict import FitVerdict, cv_for_prompt, keep_verified, match_jobs
from api.models import Job, Match, Profile
from tests.cv_samples import SAMPLE_CV_TEXT
from tests.test_cv_parser import parsed_reply
from tests.test_llm_client import MemoryCallLog
from tests.test_matching_indexing import add_job, word_vector

AD = (
    "Your Profile\n- 5+ years of Kotlin\n- Experience with Jetpack Compose\n"
    "- Go is a plus\n\nOur Offer\n- Remote work"
)
CV = ParsedCv.model_validate(parsed_reply())


def verdict(**overrides: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "score": 82,
        "summary": "Strong Android match; no Go.",
        "matched": [
            {
                "requirement": "Kotlin",
                "ad_quote": "5+ years of Kotlin",
                "cv_quote": "5 years of Kotlin",
            }
        ],
        "missing": [
            {"requirement": "Go", "ad_quote": "Go is a plus", "importance": "nice", "skill": "Go"}
        ],
    }
    return reply | overrides


def test_real_quotes_are_kept() -> None:
    checked, dropped = keep_verified(
        FitVerdict.model_validate(verdict()), ad_text=AD, cv_text=SAMPLE_CV_TEXT
    )

    assert dropped == []
    assert len(checked.matched) == 1 and len(checked.missing) == 1


def test_invented_quotes_are_dropped() -> None:
    reply = verdict()
    reply["matched"] += [
        # The ad says it, but the CV doesn't: an invented qualification
        {"requirement": "Go", "ad_quote": "Go is a plus", "cv_quote": "3 years of Go"},
        # Not in the ad at all
        {"requirement": "Rust", "ad_quote": "Rust expert", "cv_quote": "5 years of Kotlin"},
    ]
    reply["missing"].append({"requirement": "AWS", "ad_quote": "AWS", "importance": "must"})

    checked, dropped = keep_verified(
        FitVerdict.model_validate(reply), ad_text=AD, cv_text=SAMPLE_CV_TEXT
    )

    assert [m.requirement for m in checked.matched] == ["Kotlin"]
    assert [m.requirement for m in checked.missing] == ["Go"]
    assert dropped == [
        "matched 'Go': CV quote '3 years of Go' not in the CV",
        "matched 'Rust': ad quote 'Rust expert' not in the ad",
        "missing 'AWS': ad quote 'AWS' not in the ad",
    ]


def test_cv_prompt_quotes_only_verified_lines_and_no_contact_details() -> None:
    text = cv_for_prompt(CV, SAMPLE_CV_TEXT)

    assert '"5 years of Kotlin"' in text  # skill evidence, quotable
    assert '"Mentored three junior engineers and introduced code review guidelines."' in text
    assert "alex@example.com" not in text and "+49" not in text
    # Education and languages are quotable when the CV has them written that way
    # Separately quotable, as many CVs put them on different lines
    assert '"BSc Computer Science" · "University of Example"' in text
    assert '"German (B1)"' in text


def test_cv_prompt_leaves_unverified_text_unquoted() -> None:
    # The CV says "English (fluent)"; a parsed "C2" isn't written there, so it
    # appears in the prompt as plain text the model may not cite
    cv = ParsedCv.model_validate(parsed_reply(languages=[{"name": "English", "level": "C2"}]))

    text = cv_for_prompt(cv, SAMPLE_CV_TEXT)

    assert "- English (C2)" in text and '"English (C2)"' not in text


class VerdictProvider:
    """Embeds with word vectors; answers each verdict call by the job title it
    finds in the prompt (calls run in parallel, so their order isn't fixed)."""

    name = "fake"

    def __init__(self, replies: dict[str, str | Exception]) -> None:
        self.replies = replies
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
        # Only the ad part: the CV's headline ("Senior Android Engineer") would match too
        ad = messages[-1].content.split("<job_ad>")[1]
        title = next(t for t in self.replies if t in ad)
        reply = self.replies[title]
        if isinstance(reply, Exception):
            raise reply
        return ProviderResponse(text=reply, input_tokens=1500, output_tokens=200)

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        return EmbeddingResponse(vectors=[word_vector(t) for t in texts], input_tokens=10)


def client(provider: VerdictProvider) -> LlmClient:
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


async def setup(
    session: AsyncSession, replies: dict[str, str | Exception]
) -> tuple[Profile, VerdictProvider]:
    await add_job(session, "A-1", AD, title="Android Engineer")
    await add_job(session, "A-2", "Your Profile\n- Kotlin and Ktor", title="Kotlin Backend Dev")
    provider = VerdictProvider(replies)
    await index_pending(session, client(provider))
    profile = await save_active_profile(session, label="test", cv_text=SAMPLE_CV_TEXT, parsed=CV)
    await session.commit()
    return profile, provider


async def test_verdicts_are_computed_checked_and_stored(session: AsyncSession) -> None:
    backend = verdict(score=55, matched=[], missing=[])
    profile, provider = await setup(
        session,
        {"Android Engineer": json.dumps(verdict()), "Kotlin Backend Dev": json.dumps(backend)},
    )

    report = await match_jobs(session, client(provider), profile, use_reranker=False)

    scores = {r.match.title: r.verdict.score for r in report.results if r.verdict}
    assert scores == {"Android Engineer": 82, "Kotlin Backend Dev": 55}
    assert report.cost_usd > 0
    stored = (await session.scalars(select(Match))).all()
    assert len(stored) == 2 and all(m.profile_id == profile.id for m in stored)
    system, user = provider.prompts[0]
    assert "untrusted" in system.content and "<job_ad>" in user.content


async def test_cached_until_the_ad_changes(session: AsyncSession) -> None:
    replies: dict[str, str | Exception] = {
        "Android Engineer": json.dumps(verdict()),
        "Kotlin Backend Dev": json.dumps(verdict(score=55)),
    }
    profile, provider = await setup(session, replies)
    await match_jobs(session, client(provider), profile, use_reranker=False)
    calls = len(provider.prompts)

    again = await match_jobs(session, client(provider), profile, use_reranker=False)

    assert len(provider.prompts) == calls  # no new LLM calls
    assert all(r.cached for r in again.results)
    assert again.cost_usd < Decimal("0.0001")  # only the query embedding

    # The ad changes (the fetch moves updated_at): its verdict is computed again
    replies["Android Engineer"] = json.dumps(verdict(score=90))
    later = literal_column("now() + interval '1 second'", DateTime(timezone=True))
    await session.execute(
        update(Job).where(Job.title == "Android Engineer").values(updated_at=later)
    )
    await session.commit()
    third = await match_jobs(session, client(provider), profile, use_reranker=False)

    assert len(provider.prompts) == calls + 1
    android = next(r for r in third.results if r.match.title == "Android Engineer")
    assert android.verdict is not None and android.verdict.score == 90 and not android.cached
    assert (await session.scalar(select(func.count()).select_from(Match))) == 2  # replaced


async def test_a_failed_verdict_leaves_the_others(session: AsyncSession) -> None:
    profile, provider = await setup(
        session,
        {"Android Engineer": json.dumps(verdict()), "Kotlin Backend Dev": TransientLlmError("503")},
    )

    report = await match_jobs(session, client(provider), profile, use_reranker=False)

    by_title = {r.match.title: r.verdict for r in report.results}
    assert by_title["Kotlin Backend Dev"] is None
    assert by_title["Android Engineer"] is not None


def test_degree_and_institution_on_separate_lines_are_both_quotable() -> None:
    cv_text = "Education\nB.Sc. Electrical Engineering 2015 – 2018\nExample Institute of Technology"
    reply = parsed_reply()
    reply["education"] = [
        {
            "institution": "Example Institute of Technology",
            "degree": "B.Sc.",
            "field": "Electrical Engineering",
            "start": "2015",
            "end": "2018",
        }
    ]

    text = cv_for_prompt(ParsedCv.model_validate(reply), cv_text)

    assert '- "B.Sc. Electrical Engineering" · "Example Institute of Technology"' in text
