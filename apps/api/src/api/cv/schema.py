"""What the CV parser extracts. This schema is sent to the LLM as JSON Schema,
so the field descriptions are instructions to the model too.

Rule: nothing here may be invented. Optional fields are null when the CV
doesn't say; `evidence` and `highlights` are exact quotes, checked in parser.py.
"""

from enum import StrEnum

from pydantic import BaseModel, Field

# "2021" or "2021-03"; the CV often gives only the year. The year must be 19xx or
# 20xx: a model once turned "01/2027" into "0107", which plain \d{4} accepted.
YEAR_MONTH = r"^(19|20)\d{2}(-(0[1-9]|1[0-2]))?$"
DATE_HELP = 'YYYY or YYYY-MM; "MM/YYYY" in the CV becomes "YYYY-MM" (01/2027 -> 2027-01)'


class SkillCategory(StrEnum):
    LANGUAGE = "language"  # programming language: Kotlin, Python
    FRAMEWORK = "framework"  # Jetpack Compose, React, FastAPI
    TOOL = "tool"  # Git, Docker, Figma
    PLATFORM = "platform"  # Android, AWS, GCP
    DATA = "data"  # PostgreSQL, Kafka
    PRACTICE = "practice"  # CI/CD, TDD, accessibility
    DOMAIN = "domain"  # fintech, e-commerce
    SOFT = "soft"  # mentoring, stakeholder management


class Skill(BaseModel):
    name: str = Field(description="Short canonical name, e.g. 'Kotlin', 'Jetpack Compose'")
    category: SkillCategory
    years: int | None = Field(
        description="Years of experience ONLY if the CV states them for this skill "
        "(e.g. '5 years of Kotlin'). Never estimate or calculate: otherwise null."
    )
    evidence: str = Field(
        description="An exact quote from the CV (a few words up to one sentence) "
        "showing this skill. Copy it character for character."
    )


class Experience(BaseModel):
    title: str
    company: str
    location: str | None
    start: str | None = Field(pattern=YEAR_MONTH, description=f"{DATE_HELP}; null if not given")
    end: str | None = Field(pattern=YEAR_MONTH, description=f"{DATE_HELP}; null if current")
    is_current: bool
    highlights: list[str] = Field(
        description="The role's bullet points or sentences, copied exactly from the CV. "
        "You may leave some out; never reword, shorten or merge them."
    )


class Education(BaseModel):
    institution: str
    degree: str | None = Field(description="e.g. 'BSc', 'MSc'")
    field: str | None = Field(description="e.g. 'Computer Science'")
    start: str | None = Field(pattern=YEAR_MONTH, description=DATE_HELP)
    end: str | None = Field(
        pattern=YEAR_MONTH, description=f"{DATE_HELP}; the expected date if not finished yet"
    )


class SpokenLanguage(BaseModel):
    name: str = Field(description="In English, e.g. 'German'")
    level: str | None = Field(description="As written in the CV, e.g. 'C1', 'native', 'basic'")


class ParsedCv(BaseModel):
    headline: str | None = Field(
        description="The CV's own title line, e.g. 'Senior Android Engineer', as written"
    )
    stated_total_years: int | None = Field(
        description="Total years of experience ONLY if the CV states it ('8+ years'): "
        "never calculate it from dates"
    )
    skills: list[Skill]
    experience: list[Experience] = Field(description="Most recent first")
    education: list[Education]
    languages: list[SpokenLanguage] = Field(description="Spoken languages, not programming")
    certifications: list[str]
