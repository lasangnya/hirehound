"""Company job boards: Greenhouse, Lever and Ashby, for the companies you follow
(HIREHOUND_JOBS_BOARDS). These are the companies' own ads, from public APIs
made for listing them, with no key. Checked against their docs 2026-12-12:

    Greenhouse  GET boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true
    Lever       GET api.lever.co/v0/postings/{board}?mode=json   (EU: api.eu.lever.co)
    Ashby       GET api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true

Each returns every open job with its full text in one request. The ads are
HTML: html_to_text turns them into the plain text the rest of the app reads.
A board lists the company's jobs everywhere, so in_germany() decides which
are kept (the spec's "Germany, or remote").

Ad text is untrusted input: stored and shown as text, never followed.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

from api.config import Board
from api.models import JobSource, RemoteType
from api.sources.html_text import html_to_text
from api.sources.language import detect_language
from api.sources.schema import JobIn

logger = logging.getLogger(__name__)

PAUSE_S = 0.3  # before each request: public services, be polite
RETRY_STATUSES = {429, 500, 502, 503, 504}

Sleep = Callable[[float], Awaitable[None]]


class BoardError(Exception):
    pass


def board_url(board: Board) -> tuple[str, dict[str, str]]:
    """The listing request for a board: URL and query parameters."""
    match board.ats:
        case "greenhouse":
            url = f"https://boards-api.greenhouse.io/v1/boards/{board.board}/jobs"
            return url, {"content": "true"}
        case "lever":
            host = "api.eu.lever.co" if board.eu else "api.lever.co"
            return f"https://{host}/v0/postings/{board.board}", {"mode": "json"}
        case "ashby":
            url = f"https://api.ashbyhq.com/posting-api/job-board/{board.board}"
            return url, {"includeCompensation": "true"}


class BoardsClient:
    def __init__(
        self,
        http: httpx2.AsyncClient | None = None,
        *,
        max_retries: int = 2,
        sleep: Sleep = asyncio.sleep,  # tests pass a fake
    ) -> None:
        self._http = http or httpx2.AsyncClient(timeout=30)
        self._max_retries = max_retries
        self._sleep = sleep

    async def __aenter__(self) -> "BoardsClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._http.aclose()

    async def postings(self, board: Board) -> list[dict[str, Any]]:
        """The board's open jobs, as the source sends them (one dict per job)."""
        url, params = board_url(board)
        data = await self._get(url, params)
        jobs = data if board.ats == "lever" else (data or {}).get("jobs")
        if not isinstance(jobs, list):
            raise BoardError(f"{board.ats} {board.board}: no list of jobs in the answer")
        return [job for job in jobs if isinstance(job, dict)]

    async def _get(self, url: str, params: dict[str, str]) -> Any:
        """GET with retries on 429/5xx and network errors (1 s, 2 s, ...)."""
        for attempt in range(self._max_retries + 1):
            await self._sleep(PAUSE_S if attempt == 0 else 2**attempt / 2)
            try:
                response = await self._http.get(url, params=params)
            except httpx2.TransportError as error:
                problem = f"{type(error).__name__}: {error}"
            else:
                if response.status_code == 200:
                    return response.json()
                problem = f"HTTP {response.status_code} for {url}"
                if response.status_code not in RETRY_STATUSES:
                    raise BoardError(problem)  # 404: wrong board name; retrying won't help
            logger.warning("boards: %s (attempt %d)", problem, attempt + 1)
        raise BoardError(f"{problem}, after {self._max_retries + 1} attempts")


# --- Which jobs are kept: in Germany, or remote without a region outside Europe

_GERMANY = {"de", "deu", "germany", "deutschland"}
_EUROPE = re.compile(r"\b(europe|european|emea|eu|cet|dach|germany|deutschland)\b", re.I)
_ANYWHERE = re.compile(r"^\W*(remote|anywhere|worldwide|global|home ?office)?\W*$", re.I)


def in_germany(
    places: list[str], countries: list[str], remote: RemoteType, keep: list[str]
) -> bool:
    """True for a job in Germany (by country code, name, or one of `keep`'s
    places), or a remote one whose places name no region or a European one.
    "Remote - US" is not kept; "Remote", "Remote (EMEA)" and "Berlin or remote" are."""
    if any(country.strip().casefold() in _GERMANY for country in countries):
        return True
    words = [*(re.escape(place) for place in keep), "germany", "deutschland"]
    named = re.compile(r"\b(" + "|".join(words) + r")\b", re.I)
    if any(named.search(place) for place in places):
        return True
    is_remote = remote is RemoteType.REMOTE or any("remote" in p.casefold() for p in places)
    if not is_remote:
        return False
    return all(_ANYWHERE.match(place) for place in places) or any(
        _EUROPE.search(place) for place in places
    )


# --- Each board's jobs in the common schema. The parts we use; the rest stays in raw.


class Mapped(BaseModel):
    """A job in the common schema, with what in_germany() needs to decide."""

    job: JobIn
    places: list[str]
    countries: list[str]


def to_job(board: Board, posting: dict[str, Any]) -> Mapped:
    """Raises ValueError (pydantic's ValidationError is one) if it can't be mapped."""
    match board.ats:
        case "greenhouse":
            return _greenhouse(board, _Greenhouse.model_validate(posting), posting)
        case "lever":
            return _lever(board, _Lever.model_validate(posting), posting)
        case "ashby":
            return _ashby(board, _Ashby.model_validate(posting), posting)


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _GhPlace(_Loose):
    name: str | None = None
    location: str | None = None  # offices only: "Berlin, Germany"


class _Greenhouse(_Loose):
    id: int
    title: str
    absolute_url: str
    location: _GhPlace | None = None
    offices: list[_GhPlace] = Field(default_factory=list)
    content: str = ""  # entity-escaped HTML
    # Not updated_at: it moves on every edit of the posting, and as posted_at it
    # made each edit look like a new ad. The docs list first_published on the
    # single-job endpoint only, but the list sends it too (checked 2026-12-12).
    first_published: datetime | None = None
    language: str | None = None


def _greenhouse(board: Board, ad: _Greenhouse, raw: dict[str, Any]) -> Mapped:
    places = [ad.location.name if ad.location else None]
    places += [office.location or office.name for office in ad.offices]
    unique = _unique(places)
    remote = RemoteType.REMOTE if any("remote" in p.casefold() for p in unique) else (
        RemoteType.UNKNOWN)  # fmt: skip
    text = html_to_text(ad.content, escaped=True)
    job = _job(
        JobSource.GREENHOUSE, board, f"{board.board}/{ad.id}", ad.absolute_url, ad.title,
        unique, remote, text, ad.first_published, raw, fallback_language=ad.language,
    )  # fmt: skip
    return Mapped(job=job, places=unique, countries=[])


class _LeverCategories(_Loose):
    location: str | None = None
    allLocations: list[str] = Field(default_factory=list)  # noqa: N815 (the API's names)
    commitment: str | None = None


class _LeverList(_Loose):
    text: str = ""
    content: str = ""  # <li> items


class _LeverSalary(_Loose):
    currency: str | None = None
    interval: str | None = None  # "per-year-salary", "per-month-salary", ...
    min: float | None = None
    max: float | None = None


class _Lever(_Loose):
    id: str
    text: str  # the title
    hostedUrl: str  # noqa: N815
    categories: _LeverCategories = Field(default_factory=_LeverCategories)
    country: str | None = None  # ISO 3166-1 alpha-2
    workplaceType: str | None = None  # noqa: N815 (on-site, remote, hybrid, unspecified)
    description: str = ""
    lists: list[_LeverList] = Field(default_factory=list)
    additional: str = ""
    salaryRange: _LeverSalary | None = None  # noqa: N815
    createdAt: int | None = None  # noqa: N815 (epoch ms; sent, though not in the docs)


_WORKPLACE = {
    "remote": RemoteType.REMOTE,
    "hybrid": RemoteType.HYBRID,
    "on-site": RemoteType.ON_SITE,
    "onsite": RemoteType.ON_SITE,
}


def _lever(board: Board, ad: _Lever, raw: dict[str, Any]) -> Mapped:
    places = _unique([ad.categories.location, *ad.categories.allLocations])
    sections = "".join(f"<h3>{_text(s.text)}</h3><ul>{s.content}</ul>" for s in ad.lists)
    text = html_to_text(ad.description + sections + ad.additional)
    posted = datetime.fromtimestamp(ad.createdAt / 1000, UTC) if ad.createdAt else None
    remote = _WORKPLACE.get((ad.workplaceType or "").casefold(), RemoteType.UNKNOWN)
    job = _job(
        JobSource.LEVER, board, ad.id, ad.hostedUrl, ad.text, places, remote, text, posted, raw
    )
    salary = ad.salaryRange
    if salary and salary.interval == "per-year-salary" and salary.currency:
        job = _with_salary(job, salary.min, salary.max, salary.currency)
    return Mapped(job=job, places=places, countries=[ad.country] if ad.country else [])


class _AshbyAddress(_Loose):
    addressLocality: str | None = None  # noqa: N815
    addressCountry: str | None = None  # noqa: N815


class _AshbyPostal(_Loose):
    postalAddress: _AshbyAddress | None = None  # noqa: N815


class _AshbySecondary(_Loose):
    location: str | None = None
    address: _AshbyAddress | None = None


class _AshbyComponent(_Loose):
    compensationType: str | None = None  # noqa: N815 ("Salary", "EquityPercentage", ...)
    interval: str | None = None  # "1 YEAR"
    currencyCode: str | None = None  # noqa: N815
    minValue: float | None = None  # noqa: N815
    maxValue: float | None = None  # noqa: N815


class _AshbyCompensation(_Loose):
    summaryComponents: list[_AshbyComponent] = Field(default_factory=list)  # noqa: N815


class _Ashby(_Loose):
    id: str | None = None  # sent (checked 2026-12-12), though not in the docs
    title: str
    jobUrl: str  # noqa: N815
    location: str | None = None
    secondaryLocations: list[_AshbySecondary] = Field(default_factory=list)  # noqa: N815
    address: _AshbyPostal | None = None
    workplaceType: str | None = None  # noqa: N815 (OnSite, Remote, Hybrid)
    isListed: bool = True  # noqa: N815
    descriptionHtml: str = ""  # noqa: N815
    publishedAt: datetime | None = None  # noqa: N815
    compensation: _AshbyCompensation | None = None


def _ashby(board: Board, ad: _Ashby, raw: dict[str, Any]) -> Mapped:
    if not ad.isListed:
        raise ValueError("not listed on the board (reachable by direct link only)")
    places = _unique([ad.location, *(s.location for s in ad.secondaryLocations)])
    addresses = [ad.address.postalAddress if ad.address else None]
    addresses += [s.address for s in ad.secondaryLocations]
    countries = _unique([a.addressCountry for a in addresses if a])
    remote = {"remote": RemoteType.REMOTE, "hybrid": RemoteType.HYBRID,
              "onsite": RemoteType.ON_SITE}.get((ad.workplaceType or "").casefold(),
                                                 RemoteType.UNKNOWN)  # fmt: skip
    source_id = ad.id or ad.jobUrl.rstrip("/").rsplit("/", 1)[-1]
    text = html_to_text(ad.descriptionHtml)
    job = _job(
        JobSource.ASHBY, board, source_id, ad.jobUrl, ad.title, places, remote, text,
        ad.publishedAt, raw,
    )  # fmt: skip
    yearly = [
        c for c in (ad.compensation.summaryComponents if ad.compensation else [])
        if c.compensationType == "Salary" and c.interval == "1 YEAR" and c.currencyCode
    ]  # fmt: skip
    if yearly:
        job = _with_salary(job, yearly[0].minValue, yearly[0].maxValue, yearly[0].currencyCode)
    return Mapped(job=job, places=places, countries=countries)


def _job(
    source: JobSource,
    board: Board,
    source_id: str,
    url: str,
    title: str,
    places: list[str],
    remote: RemoteType,
    text: str,
    posted: datetime | None,
    raw: dict[str, Any],
    *,
    fallback_language: str | None = None,
) -> JobIn:
    if not text:
        raise ValueError("no ad text")
    language = detect_language(text) or (
        fallback_language if fallback_language and re.fullmatch(r"[a-z]{2}", fallback_language)
        else None
    )  # fmt: skip
    return JobIn(
        source=source,
        source_id=source_id,
        url=url,  # pydantic turns the string into an HttpUrl
        title=title.strip(),
        company=board.company,
        location="; ".join(places),
        remote=remote,
        language=language,
        posted_at=posted,
        description=text,
        raw=raw,
    )


def _with_salary(job: JobIn, low: float | None, high: float | None, currency: str | None) -> JobIn:
    """A yearly salary range, if it's a valid one (else the job without it)."""
    if not currency:
        return job
    try:
        return JobIn.model_validate(
            job.model_dump() | {
                "salary_min": round(low) if low else None,
                "salary_max": round(high) if high else None,
                "salary_currency": currency.upper() if (low or high) else None,
            }
        )  # fmt: skip
    except ValueError:
        return job


def _unique(values: list[str | None]) -> list[str]:
    """Non-empty values, stripped, each once, in order."""
    return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))


def _text(value: str) -> str:
    """Plain text put back into HTML: its own < and & mustn't become tags."""
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
