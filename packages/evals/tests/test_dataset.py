from pathlib import Path

import pytest
from api.matching.chunking import chunk_ad
from api.matching.filters import FilterPrefs, JobText, Rule, candidate_facts, check_job
from api.models import JobSource, RemoteType

from evals.dataset import (
    EvalJob,
    EvalSetError,
    JobLabel,
    Label,
    LabelledBy,
    load_set,
    parse_job,
    read_labels,
    write_job,
    write_labels,
)

SYNTHETIC = Path(__file__).resolve().parents[1] / "sets" / "synthetic"

AD = """---
title: Android Engineer
company: Example GmbH
location: Berlin
remote: hybrid
language: en
url: https://example.com/jobs/1
---
## Your profile
- Kotlin
"""


def _make_set(folder: Path, labels: str) -> None:
    source = load_set(SYNTHETIC)
    (folder / "set.json").write_text('{"name": "tiny"}')
    (folder / "cv.json").write_text(source.cv.model_dump_json())
    (folder / "jobs").mkdir()
    (folder / "jobs" / "android-1.md").write_text(AD)
    (folder / "labels.csv").write_text("job,label,labelled_by,note\n" + labels)


def test_parse_job_reads_header_and_ad(tmp_path: Path) -> None:
    path = tmp_path / "android-1.md"
    path.write_text(AD)
    job = parse_job(path)
    assert job.id == "android-1"
    assert job.remote is RemoteType.HYBRID
    assert str(job.url) == "https://example.com/jobs/1"  # the colon in the URL is kept
    assert job.description == "## Your profile\n- Kotlin"


def test_parse_job_rejects_unknown_header_key(tmp_path: Path) -> None:
    path = tmp_path / "x.md"
    path.write_text("---\ntitle: A\nsalary: 1\n---\ntext")
    with pytest.raises(EvalSetError, match="salary"):
        parse_job(path)


def test_parse_job_needs_a_header(tmp_path: Path) -> None:
    path = tmp_path / "x.md"
    path.write_text("just an ad")
    with pytest.raises(EvalSetError, match="header"):
        parse_job(path)


def test_job_round_trips_through_write_and_parse(tmp_path: Path) -> None:
    job = EvalJob(id="a-1", title="T", company="C", description="Ad text")
    write_job(tmp_path, job)
    assert parse_job(tmp_path / "a-1.md") == job


def test_to_job_in_uses_a_stable_source_id() -> None:
    job_in = EvalJob(id="a-1", title="T", company="C", description="Ad").to_job_in()
    assert job_in.source is JobSource.CLIP
    assert job_in.source_id == "eval:a-1"
    assert str(job_in.url) == "https://example.com/jobs/a-1"


def test_load_set_needs_a_label_for_every_job(tmp_path: Path) -> None:
    _make_set(tmp_path, "")
    with pytest.raises(EvalSetError, match="no label for android-1"):
        load_set(tmp_path)


def test_load_set_rejects_labels_for_unknown_jobs(tmp_path: Path) -> None:
    _make_set(tmp_path, "android-1,applied,user,\nios-2,skipped,user,\n")
    with pytest.raises(EvalSetError, match="ios-2"):
        load_set(tmp_path)


def test_load_set_rejects_a_job_labelled_twice(tmp_path: Path) -> None:
    _make_set(tmp_path, "android-1,applied,user,\nandroid-1,skipped,user,\n")
    with pytest.raises(EvalSetError, match="twice"):
        load_set(tmp_path)


def test_labels_round_trip_and_default_to_user(tmp_path: Path) -> None:
    path = tmp_path / "labels.csv"
    path.write_text("job,label,labelled_by,note\nb,skipped,,\n")
    assert read_labels(path)["b"].labelled_by is LabelledBy.USER
    labels = [JobLabel(job="a", label=Label.INTERVIEW, labelled_by=LabelledBy.CLAUDE, note="x, y")]
    write_labels(path, labels)
    assert read_labels(path) == {"a": labels[0]}


def test_picks_are_every_label_but_skipped() -> None:
    assert {label for label in Label if label.is_pick} == {
        Label.APPLIED,
        Label.INTERVIEW,
        Label.REJECTED,
    }


def test_synthetic_set_loads() -> None:
    eval_set = load_set(SYNTHETIC)
    assert len(eval_set.jobs) == 38
    assert len(eval_set.picks) == 12
    assert [job.id for job in eval_set.jobs] == sorted(job.id for job in eval_set.jobs)


def test_synthetic_set_meets_the_hard_filters_as_labelled() -> None:
    """Every pick passes the filters; the traps meant for them are hidden for
    the reason in their note. A filter change that breaks this changes what
    the matching eval measures, so it should be a deliberate one."""
    eval_set = load_set(SYNTHETIC)
    filters = eval_set.info.filters
    candidate = candidate_facts(eval_set.cv, filters.german_level)
    prefs = FilterPrefs(tuple(filters.locations), filters.remote_ok, filters.years_tolerance)
    hidden: dict[str, set[Rule]] = {}
    for job in eval_set.jobs:
        chunks = chunk_ad(job.title, job.company, job.location, job.description)
        sections = [(chunk.section, chunk.content) for chunk in chunks]
        job_text = JobText(job.title, job.location, job.remote, sections)
        if reasons := check_job(job_text, candidate, prefs):
            hidden[job.id] = {reason.rule for reason in reasons}

    assert not eval_set.picks & hidden.keys()
    assert hidden["senior-android-german-c1-berlin"] == {Rule.GERMAN}
    assert hidden["senior-android-munich-onsite"] == {Rule.LOCATION}
    assert hidden["staff-android-principal-berlin"] == {Rule.YEARS}
