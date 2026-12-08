"""Checking that a quote really appears in a text: the guard behind "never
invent facts". Used for CV parsing (quotes from the CV) and fit verdicts
(quotes from the job ad and from the CV).

Comparison keeps letters and digits only, lowercased: PDF and web text break
lines, hyphenate words and swap bullets or quote marks, and none of that
should make a real quote fail. HTML entities are decoded first: job ads often
store "&amp;" where the reader (and the model) sees "&".
"""

import html
import re

MIN_CHARS = 3  # after normalising: "Go" would otherwise "appear" inside "good"

_KEPT = re.compile(r"[^\W_]")  # a letter or digit: what normalize() keeps


def normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", html.unescape(text).casefold())


class QuoteSource:
    """A text to check quotes against. Normalises it once, checks many quotes."""

    def __init__(self, text: str) -> None:
        self._haystack = normalize(text)

    def contains(self, quote: str) -> bool:
        needle = normalize(quote)
        return len(needle) >= MIN_CHARS and needle in self._haystack


def find_span(text: str, quote: str) -> tuple[int, int] | None:
    """Where `quote` is in `text` as (start, end) offsets into `text`, compared
    the same lenient way as QuoteSource.contains(); None if it isn't there.

    `text` should be plain (entities already decoded): offsets point into it
    as given. The first occurrence wins.
    """
    needle = normalize(quote)
    if len(needle) < MIN_CHARS:
        return None
    # Normalise `text` keeping, for each kept character, its offset in `text`.
    # One character can become several ("ß" casefolds to "ss"): each points back.
    kept: list[str] = []
    origin: list[int] = []
    for offset, char in enumerate(text):
        if _KEPT.match(char):
            folded = char.casefold()
            kept.append(folded)
            origin.extend([offset] * len(folded))
    found = "".join(kept).find(needle)
    if found == -1:
        return None
    return origin[found], origin[found + len(needle) - 1] + 1
