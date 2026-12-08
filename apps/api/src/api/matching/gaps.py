"""Skill gaps across the best matches: which missing skills come up most.

    uv run python -m api.matching.gaps            gaps across the top 20 verdicts
    uv run python -m api.matching.gaps --top 50

It counts the `missing` items of verdicts already stored (each one checked
against the ad when it was made), grouped by skill. Names of the same skill
are merged first (skill_names.py): a small LLM call, only for names never seen
before, so a report on known names is free.
"""

import argparse
import asyncio
import sys
import uuid
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import get_settings
from api.db import get_sessionmaker
from api.llm import LlmClient, build_llm_client
from api.matching.skill_names import canonical_names, skill_key
from api.matching.verdict import FitVerdict, Importance
from api.models import Job, Match, Profile


@dataclass(frozen=True)
class GapJob:
    """One job that asks for the skill, with the ad's words."""

    job_id: uuid.UUID
    title: str
    company: str
    score: int  # the job's fit score
    requirement: str
    ad_quote: str
    importance: Importance


@dataclass
class SkillGap:
    skill: str
    must: int = 0  # jobs where it's a must-have
    nice: int = 0  # jobs where it's only nice to have
    unlocks: int = 0  # jobs where it's the only missing must-have
    jobs: list[GapJob] = field(default_factory=list)


@dataclass
class GapReport:
    jobs: int  # verdicts looked at
    gaps: list[SkillGap]
    cost_usd: Decimal = Decimal(0)  # for merging new skill names; 0 when all were known


def skill_name(item_skill: str, requirement: str) -> str:
    return item_skill.strip() or requirement.strip()  # skill is "" in older verdicts


def gap_report(
    verdicts: list[tuple[Job, FitVerdict]], merged: Mapping[str, str] | None = None
) -> GapReport:
    """Pure counting, so it's easy to test. `verdicts`: best first. `merged`:
    {skill_key(name): the name to count it under}; names not in it count as
    written."""
    merged = merged or {}
    gaps: dict[str, SkillGap] = {}
    spellings: dict[str, Counter[str]] = {}
    for job, verdict in verdicts:
        # A job may list one skill twice ("Go", "5+ years of Go"): count the job
        # once per skill, as a must-have if any of its items is one
        per_skill: dict[str, list[GapJob]] = {}
        for item in verdict.missing:
            written = skill_name(item.skill, item.requirement)
            name = merged.get(skill_key(written), written)
            key = skill_key(name)
            if not key:
                continue
            spellings.setdefault(key, Counter())[name] += 1
            per_skill.setdefault(key, []).append(
                GapJob(
                    job_id=job.id,
                    title=job.title,
                    company=job.company,
                    score=verdict.score,
                    requirement=item.requirement,
                    ad_quote=item.ad_quote,
                    importance=item.importance,
                )
            )
        musts = {k for k, items in per_skill.items() if any(i.importance == "must" for i in items)}
        for key, items in per_skill.items():
            gap = gaps.setdefault(key, SkillGap(skill=""))
            if key in musts:
                gap.must += 1
                if musts == {key}:
                    gap.unlocks += 1
            else:
                gap.nice += 1
            # One entry per job: its must-have item if it has one
            items.sort(key=lambda i: i.importance != Importance.MUST)
            gap.jobs.append(items[0])

    for key, gap in gaps.items():
        gap.skill = spellings[key].most_common(1)[0][0]  # the usual way it's written
    ranked = sorted(gaps.values(), key=lambda g: (-g.must, -g.unlocks, -g.nice, g.skill.casefold()))
    return GapReport(jobs=len(verdicts), gaps=ranked)


async def skill_gaps(
    session: AsyncSession, llm: LlmClient, profile: Profile, *, top: int = 20
) -> GapReport:
    """Gaps across the `top` best fresh verdicts for this CV."""
    rows = await session.execute(
        select(Job, Match)
        .join(Match, Match.job_id == Job.id)
        .where(Match.profile_id == profile.id, Match.computed_at >= Job.updated_at)
        .order_by(Match.score.desc(), Match.computed_at.desc())
        .limit(top)
    )
    verdicts = [(job, FitVerdict.model_validate(m.verdict)) for job, m in rows]
    names = [skill_name(i.skill, i.requirement) for _, v in verdicts for i in v.missing]
    merged, cost = await canonical_names(session, llm, names)
    report = gap_report(verdicts, merged)
    report.cost_usd = cost
    return report


async def main(top: int) -> int:
    async with get_sessionmaker()() as session:
        profile = await session.scalar(select(Profile).where(Profile.is_active))
        if profile is None:
            print("No active profile: import your CV first (python -m api.cv.import_cv).")
            return 1
        report = await skill_gaps(session, build_llm_client(get_settings()), profile, top=top)
    if not report.jobs:
        print("No verdicts yet: run the matching first (python -m api.matching.verdict).")
        return 0
    print(f"Skill gaps across your {report.jobs} best matches:\n")
    for gap in report.gaps:
        unlocks = f", the only gap in {gap.unlocks}" if gap.unlocks else ""
        print(f"- {gap.skill}: must-have in {gap.must}, nice in {gap.nice}{unlocks}")
    print(f"\nCost: ${report.cost_usd} (merging new skill names)")
    return 0


if __name__ == "__main__":
    args = argparse.ArgumentParser(description="Skill gaps across the best matches.")
    args.add_argument("--top", type=int, default=20)
    sys.exit(asyncio.run(main(args.parse_args().top)))
