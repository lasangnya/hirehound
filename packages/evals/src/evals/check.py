"""Check an eval set and print a summary (no database, no LLM).

uv run python -m evals.check sets/synthetic
uv run python -m evals.check ../../data/evals/real
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from evals.dataset import EvalSetError, LabelledBy, load_set


def main(folder: Path) -> int:
    try:
        eval_set = load_set(folder)
    except (EvalSetError, ValidationError, FileNotFoundError) as error:
        print(f"{folder}: {error}")
        return 1
    labels = Counter(label.label.value for label in eval_set.labels.values())
    drafts = sum(label.labelled_by is LabelledBy.CLAUDE for label in eval_set.labels.values())
    print(f"{eval_set.info.name}: {len(eval_set.jobs)} jobs, {len(eval_set.picks)} picks")
    print("  " + ", ".join(f"{name} {count}" for name, count in sorted(labels.items())))
    if drafts:
        print(f"  {drafts} labelled by Claude, not the user (labelled_by=claude)")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check an eval set.")
    parser.add_argument("folder", type=Path)
    sys.exit(main(parser.parse_args().folder))
