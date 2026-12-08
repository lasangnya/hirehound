import json
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from api.matching.gaps import gap_report
from api.matching.verdict import FitVerdict
from api.models import Job
from tests.test_matching_skill_names import NamesProvider, names_client
from tests.test_matching_verdict import client, setup, verdict
from tests.test_routes_matches import AUTH, get, overrides, use_llm

__all__ = ["overrides"]  # a fixture: imported so pytest finds it here


def job(title: str) -> Job:
    return Job(id=uuid.uuid4(), title=title, company="ACME")


def missing(skill: str, importance: str = "must", requirement: str | None = None) -> dict[str, str]:
    req = requirement or f"Experience with {skill}"
    return {"requirement": req, "ad_quote": req, "importance": importance, "skill": skill}


def fit(score: int, *gaps: dict[str, str]) -> FitVerdict:
    return FitVerdict(score=score, summary="", matched=[], missing=list(gaps))  # type: ignore[arg-type]


def test_merged_names_count_as_one_skill() -> None:
    merged = {"agile development": "Agile", "agile teamwork": "Agile"}
    report = gap_report(
        [
            (job("A"), fit(70, missing("Agile"))),
            (job("B"), fit(60, missing("Agile development"))),
            (job("C"), fit(50, missing("Agile teamwork", "nice"))),
        ],
        merged,
    )
    assert [(g.skill, g.must, g.nice) for g in report.gaps] == [("Agile", 2, 1)]


def test_counts_jobs_per_skill_must_before_nice() -> None:
    report = gap_report(
        [
            (job("A"), fit(70, missing("Go"), missing("Kubernetes", "nice"))),
            (job("B"), fit(60, missing("go"), missing("Kubernetes"))),
            (job("C"), fit(50, missing("Kubernetes", "nice"))),
        ]
    )
    shown = [(g.skill, g.must, g.nice) for g in report.gaps]
    assert shown == [("Go", 2, 0), ("Kubernetes", 1, 2)]  # most must-haves first
    assert report.jobs == 3


def test_a_skill_listed_twice_in_one_job_counts_once_as_must() -> None:
    report = gap_report(
        [(job("A"), fit(70, missing("Go", "nice"), missing("Go", "must", "5+ years of Go")))]
    )
    [gap] = report.gaps
    assert (gap.must, gap.nice) == (1, 0)
    assert [j.requirement for j in gap.jobs] == ["5+ years of Go"]


def test_unlocks_counts_jobs_where_it_is_the_only_missing_must_have() -> None:
    report = gap_report(
        [
            (job("A"), fit(80, missing("Go"), missing("Rust", "nice"))),  # only Go: unlocks
            (job("B"), fit(60, missing("Go"), missing("Java"))),  # Go and Java: doesn't
        ]
    )
    unlocks = {g.skill: g.unlocks for g in report.gaps}
    assert unlocks == {"Go": 1, "Java": 0, "Rust": 0}


def test_older_verdicts_without_a_skill_use_the_requirement() -> None:
    old = missing("", requirement="Kubernetes")
    report = gap_report([(job("A"), fit(70, old))])
    assert [g.skill for g in report.gaps] == ["Kubernetes"]


async def test_skill_gaps_endpoint(session: AsyncSession, overrides: dict[Any, Any]) -> None:
    replies: dict[str, str | Exception] = {
        "Android Engineer": json.dumps(verdict()),
        "Kotlin Backend Dev": json.dumps(verdict(score=55)),
    }
    _, provider = await setup(session, replies)
    use_llm(overrides, client(provider))
    await get("/matches?rerank=false", AUTH)  # computes and stores the verdicts
    use_llm(overrides, names_client(NamesProvider({"Go": "Go"})))

    response = await get("/skill-gaps", AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["jobs"] == 2
    # verdict() has one gap, Go (nice to have); only the first ad says "Go is a
    # plus", so the quote check dropped it from the second job's verdict
    [go] = body["gaps"]
    assert (go["skill"], go["nice"], go["must"]) == ("Go", 1, 0)
    assert go["jobs"][0]["ad_quote"] == "Go is a plus"
    assert float(body["cost_usd"]) > 0  # "Go" was a new name: one merge call
    again = (await get("/skill-gaps", AUTH)).json()
    assert float(again["cost_usd"]) == 0  # now stored
