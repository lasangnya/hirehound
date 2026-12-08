"""Jobs clipped by the browser extension: the page the user is reading, sent
when they click. Works for LinkedIn (which we never scrape: the user opens the
page and clicks) and any careers page.

The text is whatever the page showed: untrusted, stored and shown, never followed.
"""

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field, HttpUrl

from api.models import JobSource
from api.sources.language import detect_language
from api.sources.schema import JobIn

MAX_TEXT = 50_000  # a long ad is ~10k characters; more is a whole page, not an ad
MIN_TEXT = 100  # less isn't an ad: the page wasn't read right

# /jobs/view/123 or /jobs/view/title-at-company-123
_LINKEDIN_VIEW = re.compile(r"/jobs/view/(?:[^/]*-)?(\d+)")
# Query parameters that only say where a click came from. Exact names (a
# prefix like "ref" would also drop "reference=JOB123", which may be the id)
_TRACKING = {"ref", "refid", "trk", "trackingid", "src", "gh_src", "lever-source", "fbclid"}
_TRACKING |= {"gclid", "mc_cid", "mc_eid"}


def _is_tracking(name: str) -> bool:
    name = name.casefold()
    return name in _TRACKING or name.startswith("utm_")


class ClipIn(BaseModel):
    """What the extension sends (the user can correct the fields first)."""

    url: HttpUrl
    title: str = Field(min_length=1, max_length=300)
    company: str = Field(min_length=1, max_length=200)
    location: str = Field(default="", max_length=200)
    text: str = Field(min_length=MIN_TEXT, max_length=MAX_TEXT)


def clip_identity(url: str) -> tuple[str, str]:
    """(source_id, canonical url): the same ad clipped twice gets the same id,
    so it's updated, not duplicated.

    LinkedIn shows one job under many URLs (/jobs/view/123, a search page with
    ?currentJobId=123, tracking parameters): the job number decides. Anywhere
    else: the URL without its fragment and tracking parameters."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    if host.endswith("linkedin.com"):
        job_number = dict(parse_qsl(parts.query)).get("currentJobId")
        if match := _LINKEDIN_VIEW.search(parts.path):
            job_number = match.group(1)
        if job_number and job_number.isdigit():
            return f"linkedin:{job_number}", f"https://www.linkedin.com/jobs/view/{job_number}/"
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _is_tracking(k)])
    canonical = urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, query, ""))
    return "url:" + hashlib.sha256(canonical.encode()).hexdigest()[:32], canonical


def clip_to_job(clip: ClipIn) -> JobIn:
    source_id, url = clip_identity(str(clip.url))
    return JobIn(
        source=JobSource.CLIP,
        source_id=source_id,
        url=url,  # pydantic turns the string into an HttpUrl
        title=clip.title.strip(),
        company=clip.company.strip(),
        location=clip.location.strip(),
        language=detect_language(clip.text),
        description=clip.text.strip(),
        raw={"url": str(clip.url)},  # the text is the description; no need to keep it twice
    )
