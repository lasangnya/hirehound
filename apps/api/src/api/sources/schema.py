"""The common job schema. Every source (Bundesagentur, Greenhouse, the clip
extension, ...) maps its ads to JobIn; storage and matching only know JobIn.

Ad text is untrusted input: it's stored and shown, never followed.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, HttpUrl, model_validator

from api.models import JobSource, RemoteType


class JobIn(BaseModel):
    source: JobSource
    source_id: str = Field(min_length=1, max_length=255)  # the ad's id at the source
    url: HttpUrl  # where the user reads (and applies to) the ad
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str  # "Berlin" or "Berlin; München"; "" if unknown
    remote: RemoteType = RemoteType.UNKNOWN
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")  # ISO 639-1
    seniority: str | None = None
    salary_min: int | None = Field(default=None, ge=0)  # per year
    salary_max: int | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    posted_at: datetime | None = None  # timezone-aware
    description: str = Field(min_length=1)  # full ad text (Markdown or plain)
    raw: dict[str, Any]  # the source's original payload, for re-parsing later

    @model_validator(mode="after")
    def salary_range_is_ordered(self) -> "JobIn":
        if self.salary_min and self.salary_max and self.salary_min > self.salary_max:
            raise ValueError("salary_min is greater than salary_max")
        return self
