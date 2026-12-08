import json
import os
from pathlib import Path

import psycopg
import pytest
from api.config import Settings

from evals.dataset import load_set
from evals.matching import (
    SYNTHETIC,
    EvalError,
    EvalReport,
    RunScore,
    compare_with_baseline,
    job_summary,
    precision_at_k,
    run_eval,
)
from evals.replay import Mode


def test_precision_counts_picks_in_the_first_k() -> None:
    assert precision_at_k(["a", "x", "b"], {"a", "b"}, k=2) == 0.5
    assert precision_at_k(["a", "b", "c"], {"c"}, k=2) == 0.0


def test_precision_divides_by_k_even_with_fewer_results() -> None:
    assert precision_at_k(["a"], {"a"}, k=10) == 0.1


def _database_reachable() -> bool:
    try:
        url = Settings().database_url.get_secret_value()
    except Exception:  # no database_url configured
        return False
    dsn = url.replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        psycopg.connect(dsn, connect_timeout=3).close()
    except psycopg.OperationalError:
        return False
    return True


@pytest.mark.skipif(
    not os.environ.get("CI") and not _database_reachable(),
    reason="no database: docker compose up -d",
)
async def test_synthetic_set_replays_from_the_committed_cache() -> None:
    """The cache matches the set, prompts and models: no miss, both runs scored.
    (Fails after changing a prompt, an ad or the CV until the cache is re-recorded.)"""
    report = await run_eval(SYNTHETIC, Mode.REPLAY)
    assert [run.name for run in report.runs] == ["search", "reranked"]
    assert all(len(run.ranked) == 10 for run in report.runs)


def _report(search: float, reranked: float) -> EvalReport:
    report = EvalReport(load_set(SYNTHETIC))
    report.runs = [RunScore("search", search, []), RunScore("reranked", reranked, [])]
    return report


def _baseline(tmp_path: Path, scores: dict[str, float]) -> Path:
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"synthetic": scores}))
    return path


def test_check_passes_at_or_above_the_baseline(tmp_path: Path) -> None:
    path = _baseline(tmp_path, {"search_precision_at_10": 0.9, "reranked_precision_at_10": 0.9})
    # 0.1 * 9 is 0.9000000000000001 or 0.8999999999999999 in floating point: still equal
    results = compare_with_baseline(_report(0.1 * 9, 1.0), path)
    assert all(item.passed for item in results)


def test_check_fails_below_the_baseline(tmp_path: Path) -> None:
    path = _baseline(tmp_path, {"search_precision_at_10": 0.9, "reranked_precision_at_10": 1.0})
    results = {item.metric: item.passed for item in compare_with_baseline(_report(0.9, 0.9), path)}
    assert results == {"search_precision_at_10": True, "reranked_precision_at_10": False}


def test_check_needs_a_baseline_for_the_set(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"other": {}}))
    with pytest.raises(EvalError, match="no baseline for set 'synthetic'"):
        compare_with_baseline(_report(1.0, 1.0), path)


def test_job_summary_marks_failures(tmp_path: Path) -> None:
    path = _baseline(tmp_path, {"search_precision_at_10": 0.9})
    report = _report(0.8, 1.0)
    summary = job_summary(report, compare_with_baseline(report, path))
    assert "| search_precision_at_10 | 0.80 | 0.90 | ❌ |" in summary
    assert "| reranked_precision_at_10 | 1.00 | – | ✅ |" in summary


def test_readme_shows_the_baseline_scores() -> None:
    """The README's eval table must match baseline.json: raising the baseline
    without updating the README (or the other way round) fails here."""
    readme = (SYNTHETIC.parents[3] / "README.md").read_text()
    scores = json.loads((SYNTHETIC.parents[1] / "baseline.json").read_text())["synthetic"]
    row = (
        f"| Synthetic (38 ads, 12 picks) | Precision at 10 | "
        f"{scores['search_precision_at_10']:.2f} | {scores['reranked_precision_at_10']:.2f} |"
    )
    assert row in readme
