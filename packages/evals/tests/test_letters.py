import json
from pathlib import Path

import pytest

from evals.dataset import EvalSetError
from evals.judge import Criterion, LetterGrade, Score
from evals.letters import (
    CalibrationLetter,
    CalibrationResult,
    LetterReport,
    LetterResult,
    load_calibration,
    stock_phrases,
    word_count,
)
from evals.matching import SYNTHETIC


def grade(grounded: int = 5, specific: int = 5, tone: int = 5, form: int = 5) -> LetterGrade:
    return LetterGrade(
        grounded=Score(reason="", score=grounded),
        specific=Score(reason="", score=specific),
        tone=Score(reason="", score=tone),
        form=Score(reason="", score=form),
    )


def letter(grade_: LetterGrade, unsupported: int = 0, words: int = 250) -> LetterResult:
    return LetterResult(
        job="j", letter="", grade=grade_, unsupported=unsupported, flagged=[],
        redrafted=False, words=words, stock=[],
    )  # fmt: skip


def test_scores_are_shares_from_zero_to_one() -> None:
    report = LetterReport(
        "synthetic-letters",
        letters=[letter(grade()), letter(grade(grounded=1, tone=3), unsupported=2, words=320)],
    )
    scores = report.scores()

    assert scores["letter_grounded"] == 0.5  # (1.0 + 0.0) / 2
    assert scores["letter_tone"] == 0.75  # (1.0 + 0.5) / 2
    assert scores["letter_judge_score"] == round((1.0 + (0 + 4 + 2 + 4) / 16) / 2, 4)
    assert scores["letters_fact_checked"] == 0.5
    assert scores["letters_in_length"] == 0.5


def test_a_failed_fact_check_doesnt_count_as_checked() -> None:
    assert not letter(grade(), unsupported=-1).fact_checked


def test_a_defect_counts_as_caught_only_on_its_own_criterion() -> None:
    defect = CalibrationLetter(name="x-invented", job="x", defect=Criterion.GROUNDED, text="")
    # Lower on tone, equal on grounded: the judge missed the invented fact
    missed = CalibrationResult(defect, grade(tone=2), good=grade())
    caught = CalibrationResult(defect, grade(grounded=2), good=grade())
    assert not missed.caught
    assert caught.caught


def test_word_count_and_stock_phrases() -> None:
    assert (
        word_count("I've built a Compose-based app, in 2024.") == 7
    )  # hyphen and apostrophe words count once
    text = "I am writing to express my interest. Ich bin hochmotiviert."
    assert stock_phrases(text) == ["i am writing to express", "hochmotiviert"]


def test_the_synthetic_calibration_set_has_a_good_twin_for_every_defect() -> None:
    letters = load_calibration(SYNTHETIC)

    defects = sorted(c.defect.value for c in letters if c.defect)
    assert defects == ["form", "grounded", "grounded", "specific", "tone", "tone"]
    assert {c.job for c in letters if c.defect is None} == {c.job for c in letters}


def test_a_defect_letter_without_a_good_twin_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "letter-calibration"
    folder.mkdir()
    (folder / "x.md").write_text("---\njob: some-job\ndefect: tone\n---\nDear team")

    with pytest.raises(EvalSetError, match="no good letter"):
        load_calibration(tmp_path)


def test_readme_shows_the_letter_baseline() -> None:
    """Like the matching row: raising the baseline means updating the README."""
    readme = (SYNTHETIC.parents[3] / "README.md").read_text()
    s = json.loads((SYNTHETIC.parents[1] / "baseline.json").read_text())["synthetic-letters"]
    row = (
        f"| Synthetic (12 letters) | {s['letter_judge_score']:.2f} | {s['letter_grounded']:.2f} | "
        f"{s['letter_specific']:.2f} | {s['letter_tone']:.2f} | {s['letter_form']:.2f} | "
        f"{s['letters_fact_checked']:.2f} | {s['judge_calibration']:.2f} |"
    )
    assert row in readme
