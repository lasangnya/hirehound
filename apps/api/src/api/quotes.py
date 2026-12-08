"""Checking that a quote really appears in a text: the guard behind "never
invent facts". Used for CV parsing (quotes from the CV) and fit verdicts
(quotes from the job ad and from the CV).

Comparison keeps letters and digits only, lowercased: PDF and web text break
lines, hyphenate words and swap bullets or quote marks, and none of that
should make a real quote fail.
"""

import re

MIN_CHARS = 3  # after normalising: "Go" would otherwise "appear" inside "good"


def normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


class QuoteSource:
    """A text to check quotes against. Normalises it once, checks many quotes."""

    def __init__(self, text: str) -> None:
        self._haystack = normalize(text)

    def contains(self, quote: str) -> bool:
        needle = normalize(quote)
        return len(needle) >= MIN_CHARS and needle in self._haystack
