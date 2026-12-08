"""Is an ad in English or German? A cheap check that counts common words.

Good enough for job ads (long, one language, many function words) and needs
no library or model. Mixed ads ("Your Tasks" headings over German text) go to
whichever language has clearly more common words.
"""

import re


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_COMMON = {
    "en": _words(
        "the and you with for our are your will that this have from who what "
        "experience team we be as in of to is an on or"
    ),
    "de": _words(
        "und die der das mit für sie wir ihre bei von zu ist ein eine den dem "
        "des auf oder sich nicht als auch im werden"
    ),
}
MIN_HITS = 5  # fewer common words than this: too little text to tell
MARGIN = 1.5  # the winner needs 1.5x the hits of the other language


def detect_language(text: str) -> str | None:
    """Returns "en", "de", or None when unclear."""
    words = re.findall(r"[a-zäöüß]+", text.casefold())
    hits = {lang: sum(word in common for word in words) for lang, common in _COMMON.items()}
    best, other = sorted(hits, key=hits.__getitem__, reverse=True)
    if hits[best] < MIN_HITS or hits[best] < MARGIN * hits[other]:
        return None
    return best
