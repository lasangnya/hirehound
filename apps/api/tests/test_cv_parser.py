"""CV parser with a scripted fake LLM: no network, no cost."""

import json
from typing import Any

import pytest
from openai.lib._pydantic import to_strict_json_schema
from pydantic import ValidationError

from api.cv.parser import keep_verified, parse_cv
from api.cv.schema import ParsedCv
from api.llm import Purpose
from tests.cv_samples import SAMPLE_CV_TEXT
from tests.test_llm_client import FakeProvider, make_client


def parsed_reply(**overrides: Any) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "headline": "Senior Android Engineer",
        "stated_total_years": 7,
        "skills": [
            {
                "name": "Kotlin",
                "category": "language",
                "years": 5,
                "evidence": "5 years of Kotlin",
            },
            {
                "name": "Jetpack Compose",
                "category": "framework",
                "years": None,
                # Part of a sentence is enough
                "evidence": "Led the migration of the booking flow to Jetpack Compose",
            },
        ],
        "experience": [
            {
                "title": "Senior Android Engineer",
                "company": "Example Mobility GmbH",
                "location": "Berlin",
                "start": "2022-03",
                "end": None,
                "is_current": True,
                "highlights": [
                    "Mentored three junior engineers and introduced code review guidelines."
                ],
            }
        ],
        "education": [
            {
                "institution": "University of Example",
                "degree": "BSc",
                "field": "Computer Science",
                "start": "2014",
                "end": "2018",
            }
        ],
        "languages": [{"name": "German", "level": "B1"}],
        "certifications": ["Associate Android Developer (Google)"],
    }
    return reply | overrides


async def test_parses_with_the_small_model_and_keeps_real_quotes() -> None:
    provider = FakeProvider(json.dumps(parsed_reply()))
    client, log, _ = make_client(provider)

    outcome = await parse_cv(client, SAMPLE_CV_TEXT)

    assert outcome.dropped == []
    assert [s.name for s in outcome.cv.skills] == ["Kotlin", "Jetpack Compose"]
    assert outcome.cv.skills[0].years == 5
    assert log.records[0].purpose == Purpose.CV_PARSE
    # The CV goes in the user message, the rules in the system message
    _, messages = provider.calls[0]
    assert "never invent" in messages[0].content.lower()
    assert "Alex Example" in messages[1].content


def test_invented_skills_and_reworded_bullets_are_dropped() -> None:
    reply = parsed_reply()
    reply["skills"].append(
        {"name": "Kubernetes", "category": "platform", "years": 3, "evidence": "Kubernetes"}
    )
    reply["experience"][0]["highlights"].append("Led a team of ten engineers.")  # reworded
    parsed = ParsedCv.model_validate(reply)

    cv, dropped = keep_verified(parsed, SAMPLE_CV_TEXT)

    assert [s.name for s in cv.skills] == ["Kotlin", "Jetpack Compose"]
    assert cv.experience[0].highlights == [
        "Mentored three junior engineers and introduced code review guidelines."
    ]
    assert dropped == [
        "skill Kubernetes: 'Kubernetes'",
        "highlight at Example Mobility GmbH: 'Led a team of ten engineers.'",
    ]
    assert len(parsed.skills) == 3  # the model's output itself is left untouched


def test_quote_check_ignores_case_punctuation_and_line_breaks() -> None:
    reply = parsed_reply()
    reply["skills"][0]["evidence"] = "CUTTING crash-rate by 40 %"
    cv, dropped = keep_verified(ParsedCv.model_validate(reply), SAMPLE_CV_TEXT)

    assert dropped == []


def test_schema_works_in_openai_strict_mode() -> None:
    schema = to_strict_json_schema(ParsedCv)
    skill = schema["$defs"]["Skill"]

    # Strict mode: every field listed as required, nullable ones as `type | null`
    assert skill["required"] == ["name", "category", "years", "evidence"]
    assert skill["properties"]["years"]["anyOf"][1] == {"type": "null"}
    assert "never estimate" in skill["properties"]["years"]["description"].lower()


def test_dates_need_a_real_year() -> None:
    reply = parsed_reply()
    reply["education"][0]["end"] = "0107"  # a model's reading of "01/2027"
    with pytest.raises(ValidationError, match="end"):
        ParsedCv.model_validate(reply)

    reply["education"][0]["end"] = "2027-01"
    assert ParsedCv.model_validate(reply).education[0].end == "2027-01"
