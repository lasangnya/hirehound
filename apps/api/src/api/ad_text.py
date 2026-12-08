"""A job ad as plain text for reading: markdown marks removed, entities decoded,
split into blocks (heading, bullet, paragraph) with their offsets.

The web app shows these blocks and highlights quotes in them by offset
(quotes.find_span), so the offsets must point into exactly this text. Ads are
untrusted: the result is plain text, never HTML; the web app renders it as text.
"""

import html
import re
from dataclasses import dataclass
from enum import StrEnum

from api.matching.chunking import heading_of


class BlockKind(StrEnum):
    HEADING = "heading"
    BULLET = "bullet"
    TEXT = "text"


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    start: int  # offsets into AdText.text; `end` is exclusive
    end: int


@dataclass(frozen=True)
class AdText:
    text: str  # the blocks joined by "\n"
    blocks: list[Block]


_BULLET = re.compile(r"(?:[-*•·▪–]|\d{1,2}[.)])\s+(.*)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # [text](url) -> text
_EMPHASIS = re.compile(r"\*\*|__|`")
_ESCAPE = re.compile(r"\\(?=[^\w\s])")  # "\-" -> "-"
_SPACES = re.compile(r"[ \t\u00a0]+")


def ad_text(description: str) -> AdText:
    lines: list[tuple[BlockKind, str]] = []
    for raw in html.unescape(description).splitlines():
        line = raw.strip()
        if not line:
            continue
        if (heading := heading_of(line)) is not None:
            kind, content = BlockKind.HEADING, heading
        elif bullet := _BULLET.fullmatch(line):
            kind, content = BlockKind.BULLET, bullet.group(1)
        else:
            kind, content = BlockKind.TEXT, line
        if plain := _plain(content):
            lines.append((kind, plain))

    blocks: list[Block] = []
    offset = 0
    for kind, content in lines:
        blocks.append(Block(kind, offset, offset + len(content)))
        offset += len(content) + 1  # the "\n" between blocks
    return AdText("\n".join(content for _, content in lines), blocks)


def _plain(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = _EMPHASIS.sub("", text)
    text = _ESCAPE.sub("", text)
    return _SPACES.sub(" ", text).strip(" #")
