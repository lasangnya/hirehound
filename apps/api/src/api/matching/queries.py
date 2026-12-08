"""Search queries from a parsed CV: what to look for in the job ads.

Three kinds, all embedded for vector search; skills also go to keyword search,
because exact terms ("Kotlin", "FastAPI") are where keywords beat vectors.
"""

from dataclasses import dataclass
from enum import StrEnum

from api.cv.schema import ParsedCv

MAX_SKILLS = 25
MAX_HIGHLIGHTS = 10  # from the most recent roles first
SUMMARY_SKILLS = 12


class QueryKind(StrEnum):
    SUMMARY = "summary"  # headline + top skills: "is this my kind of role?"
    SKILL = "skill"
    EXPERIENCE = "experience"  # a bullet point from the CV


@dataclass(frozen=True)
class Query:
    kind: QueryKind
    text: str  # what gets embedded
    keywords: str | None = None  # for full-text search; None: vector search only


def build_queries(cv: ParsedCv) -> list[Query]:
    # Unique names; spoken languages a parser listed as skills too are left out
    # ("Experience with English" would match every English ad)
    spoken = {language.name.casefold() for language in cv.languages}
    names = (skill.name for skill in cv.skills if skill.name.casefold() not in spoken)
    skills = list(dict.fromkeys(names))[:MAX_SKILLS]
    summary = ". ".join(
        part
        for part in (cv.headline, "Skills: " + ", ".join(skills[:SUMMARY_SKILLS]) if skills else "")
        if part
    )
    queries = [Query(QueryKind.SUMMARY, summary)] if summary else []
    queries += [Query(QueryKind.SKILL, f"Experience with {name}", keywords=name) for name in skills]
    highlights = [h for job in cv.experience for h in job.highlights][:MAX_HIGHLIGHTS]
    queries += [Query(QueryKind.EXPERIENCE, h) for h in highlights]
    return queries
