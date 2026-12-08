"""Labelled eval sets: a CV, a pool of job ads, and what the user did with each ad.

A set is a folder:

    set.json        name, and the hard-filter settings the search runs with
    cv.json         the parsed CV (api.cv.schema.ParsedCv), so evals don't re-parse it
    jobs/<id>.md    one ad each: a header between --- lines, then the ad text
    labels.csv      job,label,labelled_by,note: one row per ad in jobs/

The synthetic set (sets/synthetic) is committed. The real one is built from the
user's own jobs and labels and lives in data/evals/real (gitignored): same format.
"""

import csv
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from api.cv.schema import ParsedCv
from api.models import JobSource, RemoteType
from api.sources.schema import JobIn
from pydantic import BaseModel, Field, HttpUrl

JOB_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # also the file name: jobs/<id>.md
HEADER_FIELDS = {"title", "company", "location", "remote", "language", "url"}


class Label(StrEnum):
    """What the user did with an ad (the spec's four outcomes)."""

    APPLIED = "applied"
    INTERVIEW = "interview"  # applied and got an interview
    REJECTED = "rejected"  # applied, the employer said no: still the user's pick
    SKIPPED = "skipped"  # read it and decided not to apply

    @property
    def is_pick(self) -> bool:
        """A job the user chose to apply to: what matching should rank high."""
        return self is not Label.SKIPPED


class LabelledBy(StrEnum):
    USER = "user"
    CLAUDE = "claude"  # a draft label, for the user to check


class FilterSettings(BaseModel):
    """The search's hard filters for this set (see api.matching.filters)."""

    locations: list[str] = Field(default_factory=list)  # empty: anywhere
    remote_ok: bool = True
    years_tolerance: int = 2
    german_level: str | None = None  # overrides the CV's German level


class SetInfo(BaseModel):
    name: str
    description: str = ""
    filters: FilterSettings = Field(default_factory=FilterSettings)


class EvalJob(BaseModel):
    id: str = Field(pattern=JOB_ID.pattern)
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str = ""
    remote: RemoteType = RemoteType.UNKNOWN
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    url: HttpUrl | None = None
    description: str = Field(min_length=1)

    def to_job_in(self) -> JobIn:
        """As the app stores jobs. Source "clip": the eval pool holds ads added
        by hand, which is what a clip is."""
        return JobIn(
            source=JobSource.CLIP,
            source_id=f"eval:{self.id}",
            url=self.url or HttpUrl(f"https://example.com/jobs/{self.id}"),
            title=self.title,
            company=self.company,
            location=self.location,
            remote=self.remote,
            language=self.language,
            description=self.description,
            raw={"eval_job": self.id},
        )


class JobLabel(BaseModel):
    job: str
    label: Label
    labelled_by: LabelledBy = LabelledBy.USER
    note: str = ""


@dataclass(frozen=True)
class EvalSet:
    info: SetInfo
    cv: ParsedCv
    jobs: list[EvalJob]  # sorted by id, so every run loads them in the same order
    labels: dict[str, JobLabel]  # by job id; every job has exactly one

    @property
    def picks(self) -> set[str]:
        return {job for job, label in self.labels.items() if label.label.is_pick}


class EvalSetError(ValueError):
    """The set's files are wrong; the message says which file and why."""


def load_set(folder: Path) -> EvalSet:
    info = SetInfo.model_validate_json((folder / "set.json").read_text())
    cv = ParsedCv.model_validate_json((folder / "cv.json").read_text())
    jobs = [parse_job(path) for path in sorted((folder / "jobs").glob("*.md"))]
    if not jobs:
        raise EvalSetError(f"{folder / 'jobs'}: no ads (*.md)")
    labels = read_labels(folder / "labels.csv")

    ids = {job.id for job in jobs}
    unlabelled = sorted(ids - labels.keys())
    unknown = sorted(labels.keys() - ids)
    if unlabelled:
        raise EvalSetError(f"labels.csv: no label for {', '.join(unlabelled)}")
    if unknown:
        raise EvalSetError(f"labels.csv: labels for jobs not in jobs/: {', '.join(unknown)}")
    return EvalSet(info=info, cv=cv, jobs=jobs, labels=labels)


def parse_job(path: Path) -> EvalJob:
    """jobs/<id>.md: `key: value` lines between two `---` lines, then the ad."""
    text = path.read_text()
    match = re.match(r"---\n(.*?)\n---\n(.*)", text, re.DOTALL)
    if not match:
        raise EvalSetError(f"{path}: must start with a --- header ---")
    header: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or key not in HEADER_FIELDS:
            raise EvalSetError(f"{path}: bad header line {line!r} (keys: {sorted(HEADER_FIELDS)})")
        header[key] = value.strip()
    return EvalJob.model_validate(
        {**header, "id": path.stem, "description": match.group(2).strip()}
    )


def read_labels(path: Path) -> dict[str, JobLabel]:
    labels: dict[str, JobLabel] = {}
    with path.open(newline="") as file:
        for row in csv.DictReader(file):
            label = JobLabel.model_validate({k: v for k, v in row.items() if v})
            if label.job in labels:
                raise EvalSetError(f"{path}: {label.job} is labelled twice")
            labels[label.job] = label
    return labels


def write_labels(path: Path, labels: list[JobLabel]) -> None:
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(JobLabel.model_fields))
        writer.writeheader()
        for label in sorted(labels, key=lambda item: item.job):
            writer.writerow(label.model_dump(mode="json"))


def write_job(folder: Path, job: EvalJob) -> None:
    header = job.model_dump(mode="json", exclude={"id", "description"}, exclude_none=True)
    lines = [f"{key}: {value}" for key, value in header.items() if value != ""]
    text = "---\n" + "\n".join(lines) + "\n---\n" + job.description + "\n"
    (folder / f"{job.id}.md").write_text(text)


def write_set_info(folder: Path, info: SetInfo, cv: ParsedCv) -> None:
    (folder / "set.json").write_text(info.model_dump_json(indent=2) + "\n")
    (folder / "cv.json").write_text(json.dumps(cv.model_dump(mode="json"), indent=2) + "\n")
