"""Hard filters: pure rules, tested with phrasings seen in real ads."""

import pytest

from api.cv.schema import ParsedCv
from api.matching.filters import (
    CEFR,
    CandidateFacts,
    FilterPrefs,
    JobText,
    Rule,
    candidate_facts,
    check_job,
    level_index,
)
from api.models import ChunkSection as S
from api.models import RemoteType
from tests.test_cv_parser import parsed_reply

B1 = CandidateFacts(german_level=CEFR.index("B1"), years=7.0, years_source="stated in the CV")
NO_PREFS = FilterPrefs()


def job(
    *lines: str,
    section: S = S.REQUIREMENTS,
    location: str = "Berlin",
    remote: RemoteType = RemoteType.HYBRID,
) -> JobText:
    return JobText("Engineer", location, remote, [(section, "\n".join(lines))])


def rules(
    job_text: JobText, candidate: CandidateFacts = B1, prefs: FilterPrefs = NO_PREFS
) -> list[Rule]:
    return [reason.rule for reason in check_job(job_text, candidate, prefs)]


@pytest.mark.parametrize(
    "line",
    [
        "**Remark**: This position requires **fluent German language skills** (min. level C2)",
        "- Deutsch in Wort und Schrift mind. auf C2-Niveau",
        "- Fließende Deutschkenntnisse",
        "- Verhandlungssichere Deutschkenntnisse (C1)",
        "- Good German skills",  # B2 is above B1
        "- German language skills",  # no level: taken as working proficiency (B2)
    ],
)
def test_german_requirements_above_b1_filter(line: str) -> None:
    [reason] = check_job(job(line), B1, NO_PREFS)

    assert reason.rule is Rule.GERMAN
    assert reason.quote == line.removeprefix("- ")  # the ad's words, bold markers kept
    assert reason.detail.endswith("you have B1")


@pytest.mark.parametrize(
    ("line", "section"),
    [
        ("- Deutschkenntnisse sind von Vorteil", S.REQUIREMENTS),  # nice to have
        ("- Gute Englischkenntnisse; Deutschkenntnisse sind von Vorteil.", S.REQUIREMENTS),
        ("- German is a plus", S.REQUIREMENTS),
        ("- Fluent German", S.NICE_TO_HAVE),  # in the nice-to-have section
        ("- Sprachkurse in Deutsch und Business English", S.BENEFITS),  # an offer, not a need
        ("Sie gestalten die Digitalisierung deutscher Behörden mit", S.OTHER),  # not the language
        ("- Fluent English (C1), German B1", S.REQUIREMENTS),  # English's C1 isn't German's
        ("- Basic German", S.REQUIREMENTS),  # A2 is below B1
        ("- Arbeitsort: Deutschland", S.REQUIREMENTS),
    ],
)
def test_german_mentions_that_do_not_filter(line: str, section: S) -> None:
    assert rules(job(line, section=section)) == []


def test_unknown_german_level_never_filters() -> None:
    unknown = CandidateFacts(german_level=None, years=None, years_source="unknown")
    assert rules(job("- Fluent German (C2)"), unknown) == []


def test_candidate_german_from_the_cv_or_the_override() -> None:
    cv = ParsedCv.model_validate(parsed_reply())  # German (B1), 7 years stated

    assert candidate_facts(cv).german_level == CEFR.index("B1")
    assert candidate_facts(cv, german_override="C1").german_level == CEFR.index("C1")
    no_german = ParsedCv.model_validate(
        parsed_reply(languages=[{"name": "English", "level": "C2"}])
    )
    assert candidate_facts(no_german).german_level == -1  # languages listed, no German
    unclear = ParsedCv.model_validate(parsed_reply(languages=[{"name": "German", "level": None}]))
    assert candidate_facts(unclear).german_level is None  # unknown: never filters
    no_languages = ParsedCv.model_validate(parsed_reply(languages=[]))
    assert candidate_facts(no_languages).german_level is None


def test_no_german_listed_shows_as_none() -> None:
    none = CandidateFacts(german_level=-1, years=7.0, years_source="stated in the CV")
    [reason] = check_job(job("- Good German skills"), none, NO_PREFS)
    assert reason.detail == "requires German B2, you have none listed"


@pytest.mark.parametrize(
    ("line", "years", "filtered"),
    [
        ("- You have more than five years of professional experience in ML", 2.0, True),
        (
            "- You have more than five years of professional experience in ML",
            3.0,
            False,
        ),  # 5 <= 3+2
        ("- Mind. 3 Jahre Erfahrung in der Java Entwicklung", 0.5, True),
        ("- 3+ years of professional experience as a Software Engineer", 1.0, False),
        ("- 8+ years of experience leading teams", 4.0, True),
        ("- 27 days of holiday a year", 0.0, False),  # no "experience": not a requirement
        ("- 5+ years with Go is a plus", 0.0, False),  # nice to have
    ],
)
def test_years_of_experience(line: str, years: float, filtered: bool) -> None:
    candidate = CandidateFacts(german_level=None, years=years, years_source="stated in the CV")
    assert (rules(job(line), candidate) == [Rule.YEARS]) is filtered


def test_years_reason_says_where_the_candidate_years_come_from() -> None:
    candidate = CandidateFacts(german_level=None, years=2.5, years_source="from the CV's dates")
    [reason] = check_job(job("- 6+ years of experience"), candidate, NO_PREFS)
    assert reason.detail == "asks for 6+ years, you have 2.5 (from the CV's dates)"


def test_candidate_years_stated_or_from_dates() -> None:
    assert candidate_facts(ParsedCv.model_validate(parsed_reply())).years == 7.0  # stated
    from_dates = candidate_facts(ParsedCv.model_validate(parsed_reply(stated_total_years=None)))
    assert from_dates.years_source == "from the CV's dates"
    assert from_dates.years is not None and from_dates.years > 4  # first role started 2022-03


@pytest.mark.parametrize(
    ("location", "remote", "prefs", "filtered"),
    [
        ("München", RemoteType.HYBRID, FilterPrefs(locations=("Berlin",)), True),
        ("München", RemoteType.REMOTE, FilterPrefs(locations=("Berlin",)), False),
        ("München", RemoteType.REMOTE, FilterPrefs(locations=("Berlin",), remote_ok=False), True),
        ("Düsseldorf; Berlin", RemoteType.ON_SITE, FilterPrefs(locations=("Berlin",)), False),
        ("München", RemoteType.ON_SITE, FilterPrefs(locations=("Munich",)), False),  # alias
        ("Kaufbeuren", RemoteType.ON_SITE, FilterPrefs(), False),  # no locations chosen
    ],
)
def test_location(location: str, remote: RemoteType, prefs: FilterPrefs, filtered: bool) -> None:
    job_text = job("- Python", location=location, remote=remote)
    assert (rules(job_text, B1, prefs) == [Rule.LOCATION]) is filtered


@pytest.mark.parametrize(
    ("text", "level"),
    [("C1", "C1"), ("b2", "B2"), ("verhandlungssicher", "C1"), ("Muttersprache", "C2"),
     ("native", "C2"), ("fluent", "C1"), ("basic", "A2"), ("Grundkenntnisse", "A2")],
)  # fmt: skip
def test_level_words(text: str, level: str) -> None:
    assert level_index(text) == CEFR.index(level)


def test_level_unclear() -> None:
    assert level_index("") is None
    assert level_index("some") is None


def test_the_quote_is_the_sentence_that_gave_the_reason() -> None:
    paragraph = (
        "Have you completed a degree in Computer Science? You have more than five "
        "years of professional experience in ML. Python is a plus."
    )
    candidate = CandidateFacts(german_level=None, years=1.0, years_source="stated in the CV")

    [reason] = check_job(job(paragraph), candidate, NO_PREFS)

    # Its own sentence, plain spaces; "a plus" in the next sentence doesn't cancel it
    assert reason.quote == "You have more than five years of professional experience in ML."


def test_abbreviations_do_not_split_sentences() -> None:
    candidate = CandidateFacts(german_level=None, years=0.0, years_source="stated in the CV")
    [reason] = check_job(
        job("- Mind. 3 Jahre Erfahrung in der Java Entwicklung"), candidate, NO_PREFS
    )
    assert reason.quote == "Mind. 3 Jahre Erfahrung in der Java Entwicklung"
