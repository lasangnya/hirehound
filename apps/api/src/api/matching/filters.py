"""Hard filters: rules applied before any LLM call, so jobs that clearly don't
fit are never paid for. Conservative on purpose: a job is only filtered out
when the ad says so clearly, and the sentence that says it is kept as the
reason (shown to the user, so a wrong filter is easy to spot).

Rules:
- German: the ad requires a German level above the candidate's
  ("fluent German", "Deutsch mind. C2"); "Deutsch von Vorteil" doesn't count.
- Years: the ad asks for more years of experience than the candidate has,
  plus a tolerance (stretch roles stay in).
- Location: the job is outside the chosen cities and not remote.
"""

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from api.cv.schema import ParsedCv
from api.models import ChunkSection, RemoteType

CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]  # index = level, higher is better
# Sections where a requirement can be stated. Not nice-to-have, benefits, about.
REQUIREMENT_SECTIONS = (
    ChunkSection.REQUIREMENTS,
    ChunkSection.RESPONSIBILITIES,
    ChunkSection.OTHER,  # unstructured ads, and intros like "Remark: requires fluent German"
)
MAX_YEARS = 15  # larger numbers in a requirement line are something else

_GERMAN = re.compile(r"\bgerman\b|\bdeutsch(?!land)\w*", re.IGNORECASE)
# A German mention is about the language only with one of these nearby
_LANGUAGE_WORDS = re.compile(
    r"fluent|flie(ß|ss)end|verhandlungssicher|kenntnis|skill|sprach|speak|spoken|written|"
    r"wort und schrift|level|niveau|proficien|native|mutterspr|language|\b[abc][12]\b",
    re.IGNORECASE,
)
_NICE = re.compile(
    r"von vorteil|wünschenswert|nice to have|nice-to-have|\bplus\b|advantage|beneficial|"
    r"ideally|idealerweise|bonus|optional|helpful|hilfreich|gern gesehen",
    re.IGNORECASE,
)
_CEFR_LEVEL = re.compile(r"\b([ABC][12])\b", re.IGNORECASE)
# Level words, strongest first (checked in order)
_LEVEL_WORDS = [
    ("C2", re.compile(r"native|mutterspr|muttersprache", re.IGNORECASE)),
    ("C1", re.compile(r"fluent|flie(ß|ss)end|verhandlungssicher|sehr gut|excellent|"
                      r"business|proficien|exzellent", re.IGNORECASE)),
    ("B2", re.compile(r"\bgood\b|\bgute?n?\b|solid|conversational|working", re.IGNORECASE)),
    ("B1", re.compile(r"intermediate", re.IGNORECASE)),
    ("A2", re.compile(r"basic|grundkenntnis|beginner|elementary", re.IGNORECASE)),
]  # fmt: skip
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "ein": 1, "einem": 1, "zwei": 2, "drei": 3,
    "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10,
}  # fmt: skip
_NUMBER = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_YEARS = re.compile(
    _NUMBER + r"\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:or more\s+)?(?:years?|yrs|jahre?n?)\b",
    re.IGNORECASE,
)
_BULLET = re.compile(r"^[-*•·]\s+")  # "- " or "* ", not the "**" of bold text
# Sentence end: . ! ? followed by a capital letter ("mind. 3 Jahre" stays whole).
# " ".join(line.split()) above also turns non-breaking spaces into plain ones.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])")
_EXPERIENCE = re.compile(r"experience|erfahrung", re.IGNORECASE)
_CITY_ALIASES = {"munich": "münchen", "cologne": "köln", "nuremberg": "nürnberg"}


class Rule(StrEnum):
    GERMAN = "german"
    YEARS = "years"
    LOCATION = "location"


@dataclass(frozen=True)
class Reason:
    rule: Rule
    detail: str  # e.g. "requires German C2, you have B1"
    quote: str | None  # the ad's words, when the reason comes from the ad text


@dataclass(frozen=True)
class CandidateFacts:
    german_level: int | None  # index into CEFR; None = unknown (don't filter on it)
    years: float | None  # None = unknown
    years_source: str  # "stated in the CV" or "from the CV's dates"


@dataclass(frozen=True)
class FilterPrefs:
    locations: tuple[str, ...] = ()  # empty: anywhere
    remote_ok: bool = True  # remote jobs pass the location rule
    years_tolerance: int = 2


@dataclass(frozen=True)
class JobText:
    title: str
    location: str
    remote: RemoteType
    sections: list[tuple[ChunkSection, str]]  # the ad's chunks, in order


def candidate_facts(cv: ParsedCv, german_override: str | None = None) -> CandidateFacts:
    """German level and years from the CV. An unknown value never filters."""
    german: int | None = level_index(german_override) if german_override else None
    if german is None and cv.languages:
        spoken = [lang for lang in cv.languages if lang.name.casefold() in ("german", "deutsch")]
        # German listed: its level, or None (unknown, never filters) if unclear.
        # Languages listed but no German: -1, below A1.
        german = level_index(spoken[0].level or "") if spoken else -1
    if cv.stated_total_years is not None:
        return CandidateFacts(german, float(cv.stated_total_years), "stated in the CV")
    starts = [_year_month(job.start) for job in cv.experience if job.start]
    if not starts:
        return CandidateFacts(german, None, "unknown")
    today = date.today()
    first = min(starts)
    years = (today.year - first[0]) + (today.month - first[1]) / 12
    return CandidateFacts(german, round(years, 1), "from the CV's dates")


def level_index(text: str) -> int | None:
    """CEFR level index from "C1", "fluent", "verhandlungssicher", ...; None if unclear."""
    levels = [CEFR.index(m.upper()) for m in _CEFR_LEVEL.findall(text)]
    if levels:
        return max(levels)
    for level, words in _LEVEL_WORDS:
        if words.search(text):
            return CEFR.index(level)
    return None


def check_job(job: JobText, candidate: CandidateFacts, prefs: FilterPrefs) -> list[Reason]:
    """Why the job should be hidden; an empty list means it passes."""
    # One sentence at a time: the quote is then exactly the sentence that gave the
    # reason, and "a plus" in one sentence can't cancel a requirement in the next
    lines = [
        sentence
        for section, content in job.sections
        if section in REQUIREMENT_SECTIONS
        for line in content.splitlines()
        for sentence in _SENTENCE_END.split(_BULLET.sub("", " ".join(line.split())))
        if sentence
    ]
    reasons = [_german(lines, candidate), _years(lines, candidate, prefs), _location(job, prefs)]
    return [reason for reason in reasons if reason is not None]


def _german(lines: list[str], candidate: CandidateFacts) -> Reason | None:
    if candidate.german_level is None:
        return None
    required, quote = -1, None
    for line in lines:
        if not _GERMAN.search(line) or not _LANGUAGE_WORDS.search(line) or _NICE.search(line):
            continue
        # The level for German, not for English in the same line ("English C1, German B1")
        level = level_index(_german_part(line))
        if level is None:
            level = CEFR.index("B2")  # "German skills" with no level: working proficiency
        if level > required:
            required, quote = level, line
    if quote is None or required <= candidate.german_level:
        return None
    have = CEFR[candidate.german_level] if candidate.german_level >= 0 else "none listed"
    return Reason(Rule.GERMAN, f"requires German {CEFR[required]}, you have {have}", quote)


def _german_part(line: str) -> str:
    """The clause about German: from the German mention to the next language
    mention or the end. Keeps "English C1" from counting as a German level."""
    match = _GERMAN.search(line)
    start = match.start() if match else 0
    before = line[max(0, start - 40) : start]  # "fluent German", "C2 German"
    rest = line[start:]
    other = re.search(r"\benglish\b|englisch", rest[1:], re.IGNORECASE)
    return before[before.rfind(",") + 1 :] + (rest[: other.start() + 1] if other else rest)


def _years(lines: list[str], candidate: CandidateFacts, prefs: FilterPrefs) -> Reason | None:
    if candidate.years is None:
        return None
    required, quote = 0, None
    for line in lines:
        if not _EXPERIENCE.search(line) or _NICE.search(line):
            continue
        for match in _YEARS.finditer(line):
            word = match.group(1).casefold()
            years = int(word) if word.isdigit() else _NUMBER_WORDS[word]
            if years <= MAX_YEARS and years > required:
                required, quote = years, line
    if quote is None or required <= candidate.years + prefs.years_tolerance:
        return None
    return Reason(
        Rule.YEARS,
        f"asks for {required}+ years, you have {candidate.years:g} ({candidate.years_source})",
        quote,
    )


def _location(job: JobText, prefs: FilterPrefs) -> Reason | None:
    if not prefs.locations or (prefs.remote_ok and job.remote is RemoteType.REMOTE):
        return None
    place = _city(job.location)
    if any(_city(city) in place for city in prefs.locations):
        return None
    wanted = ", ".join(prefs.locations) + (" or remote" if prefs.remote_ok else "")
    return Reason(Rule.LOCATION, f"in {job.location or 'unknown'}, you chose {wanted}", None)


def _city(text: str) -> str:
    text = text.casefold()
    for english, german in _CITY_ALIASES.items():
        text = text.replace(english, german)
    return text


def _year_month(value: str) -> tuple[int, int]:
    year, _, month = value.partition("-")
    return int(year), int(month or 1)
