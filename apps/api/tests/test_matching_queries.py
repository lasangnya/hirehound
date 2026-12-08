from api.cv.schema import ParsedCv
from api.matching.queries import MAX_HIGHLIGHTS, QueryKind, build_queries
from tests.test_cv_parser import parsed_reply


def test_summary_then_skills_then_experience() -> None:
    queries = build_queries(ParsedCv.model_validate(parsed_reply()))

    assert [q.kind for q in queries] == [
        QueryKind.SUMMARY,
        QueryKind.SKILL,
        QueryKind.SKILL,
        QueryKind.EXPERIENCE,
    ]
    assert queries[0].text == "Senior Android Engineer. Skills: Kotlin, Jetpack Compose"
    assert (queries[1].text, queries[1].keywords) == ("Experience with Kotlin", "Kotlin")
    assert queries[3].keywords is None  # sentences: vector search only


def test_duplicate_skills_once_and_highlights_capped() -> None:
    reply = parsed_reply()
    reply["skills"].append(dict(reply["skills"][0]))  # Kotlin again
    reply["experience"][0]["highlights"] = [f"Did thing {i}" for i in range(20)]

    queries = build_queries(ParsedCv.model_validate(reply))

    assert sum(q.kind is QueryKind.SKILL for q in queries) == 2
    assert sum(q.kind is QueryKind.EXPERIENCE for q in queries) == MAX_HIGHLIGHTS


def test_empty_cv_gives_no_queries() -> None:
    empty = ParsedCv.model_validate(parsed_reply(headline=None, skills=[], experience=[]))
    assert build_queries(empty) == []


def test_spoken_languages_listed_as_skills_are_not_queries() -> None:
    reply = parsed_reply()
    reply["skills"].append(
        {"name": "English", "category": "soft", "years": None, "evidence": "English (fluent)"}
    )
    reply["languages"].append({"name": "English", "level": "fluent"})

    queries = build_queries(ParsedCv.model_validate(reply))

    assert all("English" not in q.text for q in queries)
