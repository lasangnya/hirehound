"""LinkedIn job alert emails -> job *leads*.

An alert lists jobs as cards: title, company, location, a link, maybe a line
like "Actively recruiting". There's no ad text, and Hirehound never fetches
LinkedIn pages, so each job is stored as a lead (source linkedin_email):
listed in the web app, kept out of matching, until the user opens it and
clips it with the extension. The clip has the same source id
("linkedin:<job number>", from clip_identity) and turns the lead into a full job.

The email's layout isn't documented and changes, so the parser leans on the
one stable thing: each job's links contain /jobs/view/<number>. A card is the
text from a job's first link up to the next job's first link; its first line
is the title, then company and location. Text that isn't a job's: the header
comes before the first card; the footer starts with other links ("See all
jobs", "Unsubscribe"): a link that isn't a job's, or an action link like
"View job", ends the card.

The email is untrusted input like an ad: only its text is kept, never followed.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser

from api.models import JobSource, RemoteType
from api.sources.clip import clip_identity
from api.sources.schema import JobIn

_JOB_LINK = re.compile(r"linkedin\.com/(?:comm/)?jobs/view/(?:[^/?#]*-)?(\d+)")
_BLOCKS = {"p", "div", "td", "tr", "table", "li", "br", "h1", "h2", "h3", "h4"}
_SKIP = {"style", "script", "head", "title"}
_SPACES = re.compile(r"\s+")
# Link texts that aren't a title
_GENERIC = {"view job", "view", "apply", "apply now", "see job", "save", "see more", "view jobs"}
_WORK_MODE = re.compile(r"\s*\((remote|hybrid|on-site|onsite)\)\s*$", re.I)
_MODES = {"remote": RemoteType.REMOTE, "hybrid": RemoteType.HYBRID,
          "on-site": RemoteType.ON_SITE, "onsite": RemoteType.ON_SITE}  # fmt: skip
MAX_LINES = 5  # title, company, location and a couple of notes; more is the footer
MAX_LINE = 150


@dataclass
class Card:
    job_number: str
    lines: list[str] = field(default_factory=list)


class _Cards(HTMLParser):
    """Text lines in order, each with the job number of the link it's in: None
    outside links, "" inside a link that isn't a job's."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[tuple[str, str | None]] = []
        self._text: list[str] = []
        self._link: list[str | None] = []  # job numbers of the open <a> tags
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skipping += 1
        elif tag == "a":
            self._flush()
            match = _JOB_LINK.search(dict(attrs).get("href") or "")
            self._link.append(match.group(1) if match else "")
        elif tag in _BLOCKS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag == "a":
            self._flush()
            if self._link:
                self._link.pop()
        elif tag in _BLOCKS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._text.append(data)

    def _flush(self) -> None:
        text = _SPACES.sub(" ", "".join(self._text)).strip()
        self._text = []
        if text:
            job = next((number for number in reversed(self._link) if number), None)
            if job is None and self._link:
                job = ""  # in a link, to something other than a job
            self.lines.append((text, job))

    def close(self) -> None:
        super().close()
        self._flush()


def parse_alert(html: str) -> list[Card]:
    """The job cards in an alert email, in order, one per job number."""
    parser = _Cards()
    parser.feed(html)
    parser.close()

    cards: dict[str, Card] = {}
    current: Card | None = None
    for text, job in parser.lines:
        if job == "":
            current = None  # another link ("See all jobs", "Unsubscribe"): the card is over
        elif job is not None and job not in cards:
            current = cards[job] = Card(job)
        elif job is not None and current is not None and job != current.job_number:
            current = None  # a second link of an earlier job, after another one: ignore
        if current is not None and text.casefold() in _GENERIC:
            current = None  # "View job", "Apply": the end of a card
            continue
        if current is None or len(current.lines) >= MAX_LINES:
            continue
        if text not in current.lines:  # the same title in an image link and a text link
            current.lines.append(text[:MAX_LINE])
    return [card for card in cards.values() if card.lines]


def card_to_job(card: Card, *, message_id: str, received: datetime | None) -> JobIn:
    """A lead. Raises ValueError if the card has no title."""
    title, *details = card.lines
    company, location = "", ""
    if details and " · " in details[0]:  # "Example GmbH · Berlin, Germany (Hybrid)"
        company, location = (part.strip() for part in details[0].split(" · ", 1))
        notes = details[1:]
    else:  # company and location on their own lines
        company = details[0] if details else ""
        location = details[1] if len(details) > 1 else ""
        notes = details[2:]
    remote = RemoteType.UNKNOWN
    if mode := _WORK_MODE.search(location):
        remote = _MODES[mode.group(1).casefold()]
        location = location[: mode.start()].strip()
    source_id, url = clip_identity(f"https://www.linkedin.com/jobs/view/{card.job_number}/")
    return JobIn(
        source=JobSource.LINKEDIN_EMAIL,
        source_id=source_id,
        url=url,
        title=title,
        company=company or "Unknown",
        location=location,
        remote=remote,
        posted_at=received,  # when the alert came: close to when the job was posted
        # Only what the email showed: a lead, not an ad. Matching skips it.
        description="\n".join(card.lines),
        raw={"message_id": message_id, "lines": card.lines, "notes": notes},
    )


def received_at(internal_date: str | None) -> datetime | None:
    """Gmail's internalDate (epoch milliseconds, as a string) as a datetime."""
    if not internal_date or not internal_date.isdigit():
        return None
    return datetime.fromtimestamp(int(internal_date) / 1000, UTC)
