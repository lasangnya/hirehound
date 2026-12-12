"""Fetch fresh jobs and store them: the Bundesagentur search, each company
job board you follow (Greenhouse, Lever, Ashby), and the LinkedIn alert
emails in your Gmail label (as leads). One pass per call.

    uv run python -m api.sources.fetch

What to fetch comes from settings (HIREHOUND_JOBS_* in .env). Each source is
logged in ingest_runs (one row per board): fetched, new, updated, unchanged,
skipped, failed. A failing source doesn't stop the others.
"""

import asyncio
import logging
import sys
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Board, Settings, get_settings
from api.db import get_sessionmaker
from api.models import IngestRun, Job, JobSource, RunStatus
from api.sources import boards, linkedin_alerts
from api.sources.bundesagentur import BundesagenturClient, BundesagenturError, to_job
from api.sources.gmail import GmailClient, GmailCredentials, GmailError
from api.sources.store import save_job, upsert_job

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SearchQuery:
    terms: list[str]
    location: str | None
    radius_km: int
    days: int
    max_per_term: int
    english_only: bool

    @classmethod
    def from_settings(cls, settings: Settings) -> "SearchQuery":
        return cls(
            terms=settings.jobs_search_terms,
            location=settings.jobs_location,
            radius_km=settings.jobs_radius_km,
            days=settings.jobs_posted_within_days,
            max_per_term=settings.jobs_max_per_term,
            english_only=settings.jobs_english_only,
        )


async def fetch_bundesagentur(
    session: AsyncSession, client: BundesagenturClient, query: SearchQuery
) -> IngestRun:
    """Search, fetch details for new or changed ads, filter, upsert. Each job is
    committed on its own, so one bad ad (or a crash) doesn't lose the others."""
    run = IngestRun(source=JobSource.BUNDESAGENTUR, status=RunStatus.RUNNING, query=asdict(query))
    run.fetched = run.new = run.updated = run.unchanged = run.skipped = run.failed = 0
    session.add(run)
    await session.commit()

    seen: set[str] = set()  # the same ad can match several terms
    try:
        for term in query.terms:
            ads = client.search(
                term,
                location=query.location,
                radius_km=query.radius_km,
                days=query.days,
                limit=query.max_per_term,
            )
            async for ad in ads:
                if ad.referenznummer in seen:
                    continue
                seen.add(ad.referenznummer)
                run.fetched += 1

                stored_change = await _stored_change_date(session, ad.referenznummer)
                if stored_change is not None and stored_change == ad.aenderungsdatum:
                    run.unchanged += 1  # no need to download the details again
                    continue
                try:
                    job = to_job(await client.details(ad.referenznummer))
                except (BundesagenturError, ValueError) as error:
                    # ValueError covers pydantic's ValidationError (bad or missing fields)
                    logger.warning("skipping ad %s: %s", ad.referenznummer, error)
                    run.failed += 1
                    continue
                if query.english_only and job.language != "en":
                    run.skipped += 1
                    continue
                if await upsert_job(session, job):
                    run.new += 1
                else:
                    run.updated += 1
                await session.commit()
    except BundesagenturError as error:  # the search itself failed
        run.status, run.error = RunStatus.ERROR, str(error)
    else:
        run.status = RunStatus.OK
    run.finished_at = func.now()
    await session.commit()
    await session.refresh(run)
    return run


async def _stored_change_date(session: AsyncSession, refnr: str) -> str | None:
    return await session.scalar(
        select(Job.raw["aenderungsdatum"].astext).where(
            Job.source == JobSource.BUNDESAGENTUR, Job.source_id == refnr
        )
    )


async def fetch_board(
    session: AsyncSession,
    client: boards.BoardsClient,
    board: Board,
    *,
    keep_places: list[str],
    english_only: bool,
) -> IngestRun:
    """One company board: every open job, kept if in Germany (or remote in
    Europe), stored only if new or changed. Committed per job, like the search."""
    source = JobSource(board.ats)
    run = IngestRun(source=source, status=RunStatus.RUNNING, query=board.model_dump())
    run.fetched = run.new = run.updated = run.unchanged = run.skipped = run.failed = 0
    session.add(run)
    await session.commit()

    try:
        postings = await client.postings(board)
    except boards.BoardError as error:
        run.status, run.error = RunStatus.ERROR, str(error)
    else:
        for posting in postings:
            run.fetched += 1
            try:
                mapped = boards.to_job(board, posting)
            except ValueError as error:  # pydantic's ValidationError is one
                logger.warning("skipping a %s job (%s): %s", board.ats, board.board, error)
                run.failed += 1
                continue
            job = mapped.job
            elsewhere = not boards.in_germany(mapped.places, mapped.countries, job.remote,
                                              keep_places)  # fmt: skip
            if elsewhere or (english_only and job.language != "en"):
                run.skipped += 1
                continue
            match await save_job(session, job):
                case "new":
                    run.new += 1
                case "updated":
                    run.updated += 1
                case "unchanged":
                    run.unchanged += 1
            await session.commit()
        run.status = RunStatus.OK
    run.finished_at = func.now()
    await session.commit()
    await session.refresh(run)
    return run


async def fetch_linkedin_alerts(
    session: AsyncSession, client: GmailClient, *, label: str, days: int, limit: int
) -> IngestRun:
    """The alert emails in `label` from the last `days` days -> leads. A job
    that was clipped already (same LinkedIn number) isn't made a lead again."""
    query = {"label": label, "days": days}
    run = IngestRun(source=JobSource.LINKEDIN_EMAIL, status=RunStatus.RUNNING, query=query)
    run.fetched = run.new = run.updated = run.unchanged = run.skipped = run.failed = 0
    session.add(run)
    await session.commit()

    try:
        label_id = await client.label_id(label)
        async for message in client.messages(label_id, days=days, limit=limit):
            html = message.html()
            cards = linkedin_alerts.parse_alert(html) if html else []
            if not cards:
                logger.warning("gmail message %s: no LinkedIn jobs found in it", message.id)
                run.failed += 1  # not an alert, or the email's layout changed
                continue
            received = linkedin_alerts.received_at(message.internalDate)
            for card in cards:
                run.fetched += 1
                try:
                    job = linkedin_alerts.card_to_job(card, message_id=message.id,
                                                      received=received)  # fmt: skip
                except ValueError as error:
                    logger.warning("skipping a card in message %s: %s", message.id, error)
                    run.failed += 1
                    continue
                if await _clipped(session, job.source_id):
                    run.skipped += 1  # already a full job
                    continue
                match await save_job(session, job):
                    case "new":
                        run.new += 1
                    case "updated":
                        run.updated += 1
                    case "unchanged":
                        run.unchanged += 1
                await session.commit()
    except GmailError as error:
        run.status, run.error = RunStatus.ERROR, str(error)
    else:
        run.status = RunStatus.OK
    run.finished_at = func.now()
    await session.commit()
    await session.refresh(run)
    return run


async def _clipped(session: AsyncSession, source_id: str) -> bool:
    found = await session.scalar(
        select(Job.id).where(Job.source == JobSource.CLIP, Job.source_id == source_id)
    )
    return found is not None


def gmail_credentials(settings: Settings) -> GmailCredentials | None:
    """None until Gmail is set up (docs/GMAIL.md): then the alerts are skipped."""
    if not (settings.gmail_client_id and settings.gmail_client_secret
            and settings.gmail_refresh_token and settings.gmail_label):  # fmt: skip
        return None
    return GmailCredentials(
        client_id=settings.gmail_client_id,
        client_secret=settings.gmail_client_secret,
        refresh_token=settings.gmail_refresh_token,
    )


async def run_once(settings: Settings) -> list[IngestRun]:
    """One pass over every source, logged. Used by main() and the worker."""
    query = SearchQuery.from_settings(settings)
    runs: list[IngestRun] = []
    async with BundesagenturClient() as client, get_sessionmaker()() as session:
        runs.append(await fetch_bundesagentur(session, client, query))
    if settings.jobs_boards:
        async with boards.BoardsClient() as client, get_sessionmaker()() as session:
            for board in settings.jobs_boards:
                runs.append(
                    await fetch_board(
                        session,
                        client,
                        board,
                        keep_places=settings.jobs_board_locations,
                        english_only=settings.jobs_english_only,
                    )  # fmt: skip
                )
    if (credentials := gmail_credentials(settings)) and settings.gmail_label:
        async with GmailClient(credentials) as gmail, get_sessionmaker()() as session:
            runs.append(
                await fetch_linkedin_alerts(
                    session,
                    gmail,
                    label=settings.gmail_label,
                    days=settings.gmail_days,
                    limit=settings.gmail_max_messages,
                )  # fmt: skip
            )
    for run in runs:
        name = run.source.value
        if "board" in run.query:
            name += f" {run.query['board']}"
        logger.info(
            "%s %s: %d fetched, %d new, %d updated, %d unchanged, %d skipped, %d failed",
            name, run.status, run.fetched, run.new, run.updated, run.unchanged, run.skipped,
            run.failed,
        )  # fmt: skip
        if run.error:
            logger.error("%s run failed: %s", name, run.error)
    return runs


async def main() -> int:
    runs = await run_once(get_settings())
    return 0 if all(run.status is RunStatus.OK for run in runs) else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.exit(asyncio.run(main()))
