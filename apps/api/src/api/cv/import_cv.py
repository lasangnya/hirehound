"""Import your CV: read the PDF, parse it with the LLM, save it as the active profile.

    uv run python -m api.cv.import_cv data/cv.pdf
    uv run python -m api.cv.import_cv data/cv.pdf --label "CV Dec 2026" --dry-run

Keep the PDF in data/ (gitignored). Needs Postgres running and an LLM set up
(see .env.example). Prints what was extracted and what failed the quote check.
"""

import argparse
import asyncio
import sys
from datetime import date
from pathlib import Path

from api.config import get_settings
from api.cv.parser import ParseOutcome, parse_cv
from api.cv.pdf import CvReadError, extract_text
from api.cv.profiles import save_active_profile
from api.db import get_sessionmaker
from api.llm import LlmError, build_llm_client


async def main(path: Path, label: str, dry_run: bool) -> None:
    cv_text = extract_text(path)
    print(f"Read {len(cv_text)} characters from {path.name}")

    outcome = await parse_cv(build_llm_client(get_settings()), cv_text)
    print(outcome.cv.model_dump_json(indent=2))
    report(outcome)

    if dry_run:
        print("\nDry run: nothing saved.")
        return
    async with get_sessionmaker()() as session:
        profile = await save_active_profile(
            session, label=label, cv_text=cv_text, parsed=outcome.cv
        )
        await session.commit()
    print(f"\nSaved as the active profile {profile.id} ({label!r})")


def report(outcome: ParseOutcome) -> None:
    cv, llm = outcome.cv, outcome.llm
    print(
        f"\n{len(cv.skills)} skills, {len(cv.experience)} roles, "
        f"{len(cv.education)} education entries, {len(cv.languages)} languages"
    )
    if outcome.dropped:
        print(f"\nDropped {len(outcome.dropped)} item(s) whose quote isn't in the CV:")
        for item in outcome.dropped:
            print(f"  - {item}")
    print(
        f"\nmodel={llm.model} fallback={llm.used_fallback} "
        f"tokens={llm.input_tokens} in / {llm.output_tokens} out "
        f"cost=${llm.cost_usd} latency={llm.latency_ms} ms"
    )


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("pdf", type=Path)
    args.add_argument("--label", default=f"CV imported {date.today().isoformat()}")
    args.add_argument("--dry-run", action="store_true", help="parse and print, don't save")
    options = args.parse_args()
    try:
        asyncio.run(main(options.pdf, options.label, options.dry_run))
    except (CvReadError, LlmError, FileNotFoundError) as error:
        sys.exit(f"CV import failed: {type(error).__name__}: {error}")
