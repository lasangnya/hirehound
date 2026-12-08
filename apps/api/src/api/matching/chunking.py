"""Split a job ad into sections (chunks) by its headings. No LLM: rules only,
so it's free, fast, and the same ad always gives the same chunks.

Ads mark headings in many ways ("# Your Tasks", "**Ihr Profil**", "OUR OFFER",
or a plain short line "Das bringst du mit"); `heading()` recognises them, and
`classify()` maps the heading to a ChunkSection with English and German phrases.
"""

import re
from dataclasses import dataclass

from api.models import ChunkSection

MAX_CHARS = 1500  # about 350 tokens; longer sections are split
SHORT_LINE = 60  # a plain line this short may be a heading

# Checked in this order: the first section with a matching phrase wins.
# Order matters: "von Vorteil" (nice to have) before "Vorteile" (benefits),
# "about us" (about) before "about you" (requirements).
_PHRASES: list[tuple[ChunkSection | None, tuple[str, ...]]] = [
    # None = drop: contact and how-to-apply sections hold names, phone numbers
    # and emails, which are useless for matching
    (None, ("kontakt", "contact", "ansprechpartner", "bewerbung", "how to apply",
            "interessiert", "neugierig", "interested")),
    (ChunkSection.NICE_TO_HAVE, ("nice to have", "nice-to-have", "von vorteil", "wünschenswert",
                                 "bonus", "plus", "ideally", "optional")),
    (ChunkSection.BENEFITS, ("benefit", "wir bieten", "we offer", "our offer", "what we offer",
                             "vorteile", "perks", "bieten wir", "unser angebot", "why join")),
    (ChunkSection.ABOUT, ("über uns", "about us", "who we are", "wer wir sind", "das sind wir",
                          "unternehmen", "the company", "our company")),
    (ChunkSection.RESPONSIBILITIES, ("aufgaben", "task", "responsibilit", "verantwortlich",
                                     "what you will do", "what you'll do", "you will do",
                                     "role", "rolle", "tätigkeiten", "was dich erwartet",
                                     "was sie erwartet", "what to expect", "mission",
                                     "you to do", "love to do")),
    (ChunkSection.REQUIREMENTS, ("profil", "profile", "requirement", "qualifi", "anforderung",
                                 "voraussetzung", "bringst du mit", "bringen sie mit",
                                 "du mitbringst", "sie mitbringen", "what you bring",
                                 "about you", "who you are", "you have", "skills", "kenntnisse",
                                 "looking for", "love to meet you", "suchen wir")),
]  # fmt: skip


@dataclass(frozen=True)
class Chunk:
    section: ChunkSection
    heading: str | None
    content: str


def classify(heading: str) -> ChunkSection | None:
    """Section for a heading; None means "drop this section"."""
    text = heading.casefold()
    for section, phrases in _PHRASES:
        if any(phrase in text for phrase in phrases):
            return section
    return ChunkSection.OTHER


def chunk_ad(title: str, company: str, location: str, description: str) -> list[Chunk]:
    """An overview chunk, then one chunk per section (long ones split)."""
    overview = Chunk(ChunkSection.OVERVIEW, None, f"{title}\n{company} · {location}".strip(" ·"))
    chunks = [overview]
    for heading, lines in _sections(description):
        section = classify(heading) if heading else ChunkSection.OTHER
        if section is None:
            continue
        for piece in _split_long(lines):
            chunks.append(Chunk(section, heading, piece))
    return chunks


def embedding_text(chunk: Chunk, title: str) -> str:
    """What gets embedded: the chunk with its context, so "Python, SQL" on its
    own still says which role and which part of the ad it is. The stored
    content stays exactly as in the ad (quotes must match later)."""
    if chunk.section is ChunkSection.OVERVIEW:
        return chunk.content
    return f"{title} – {chunk.heading or chunk.section.value}\n{chunk.content}"


def _sections(description: str) -> list[tuple[str | None, list[str]]]:
    """(heading, body lines) in order; text before the first heading has None."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for raw in description.splitlines():
        line = raw.strip()
        heading = heading_of(line)
        if heading is not None:
            sections.append((heading, []))
        elif line and not is_contact_line(line):
            sections[-1][1].append(line)
    return [(heading, lines) for heading, lines in sections if lines]


def heading_of(line: str) -> str | None:
    """The heading text if `line` is a heading, else None."""
    if not line:
        return None
    if match := re.fullmatch(r"#{1,6}\s+(.+?)\s*:?", line):  # "## Ihr Profil:"
        return match.group(1).strip("*_ ")
    if match := re.fullmatch(r"\*\*([^*]+?):?\*\*:?", line):  # "**Ihr Profil**"
        return match.group(1).strip()
    is_sentence = line.endswith((".", "!", ",", ";")) and not line.endswith(("...", "…"))
    if len(line) > SHORT_LINE or is_sentence or line[0] in "-•*":
        return None
    text = line.rstrip(":.… ").strip()  # "WE'D LOVE TO MEET YOU IF..." -> heading
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 4 and all(c.isupper() for c in letters):  # "OUR OFFER"
        return text
    if classify(text) is not ChunkSection.OTHER:  # "Das bringst du mit"
        return text
    return None


# Contact details sometimes sit under no heading (or a heading we don't know),
# so the contact sections dropped above don't catch them: drop such lines too.
# A recruiter's email or phone number is never evidence of fit.
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE_LABEL = re.compile(r"\b(tel|telefon|phone|mobil|mobile|fon)\b\.?\s*:?\s*[+\d(]", re.I)
# "+49 30 1234567", "030 / 123 45 67", "0171-1234567": starts with + or a 0 that
# begins a number (not the 0s inside "60000"); no dots, so dates don't match
_PHONE = re.compile(r"(?<![\w.,])(\+|0)[\d ()/-]{6,}\d")


def is_contact_line(line: str) -> bool:
    """True for a line with an email address or a phone number."""
    if _EMAIL.search(line) or _PHONE_LABEL.search(line):
        return True
    # A phone number has 7 to 15 digits (E.164 allows at most 15)
    return any(7 <= sum(c.isdigit() for c in m.group()) <= 15 for m in _PHONE.finditer(line))


def _split_long(lines: list[str]) -> list[str]:
    """Join lines into pieces of at most MAX_CHARS. Each new piece repeats the
    previous line, so a sentence cut at the border still appears whole."""
    pieces: list[str] = []
    current: list[str] = []
    for line in lines:
        if current and len("\n".join([*current, line])) > MAX_CHARS:
            pieces.append("\n".join(current))
            current = [current[-1]]  # overlap
        current.append(line)
    pieces.append("\n".join(current))
    return pieces
