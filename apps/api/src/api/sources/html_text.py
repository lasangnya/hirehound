"""Ad HTML (from job boards) -> the plain text the rest of the app reads.

Greenhouse, Lever and Ashby send ads as HTML. The chunker and the ad view
read plain text with light Markdown marks ("## Heading", "- bullet"), the
same as Bundesagentur ads, so the HTML is turned into that here, once, when
the ad is stored. Nothing is ever rendered: only text and structure are kept;
scripts, styles, images and link targets are dropped.

Uses the standard library's HTMLParser: it tolerates broken HTML (unclosed
tags are common in ads) and needs no dependency.
"""

import html
import re
from html.parser import HTMLParser

_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
# Tags that start a new line (a block). Inline tags (b, span, a) don't.
_BLOCKS = _HEADINGS | {"p", "div", "li", "ul", "ol", "br", "tr", "section", "article",
                       "blockquote", "header", "footer", "table", "dl", "dt", "dd"}  # fmt: skip
_SKIP = {"script", "style", "noscript", "template", "head", "svg"}  # their text isn't the ad
_SPACES = re.compile(r"[ \t\r\n ]+")


class _Converter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)  # "&amp;" -> "&" in text
        self.lines: list[str] = []
        self._line: list[str] = []
        self._prefix = ""  # "## " or "- " for the line being collected
        self._skipping = 0  # depth inside <script> and the like
        self._bold_only = True  # the line so far is all <b>/<strong>: a heading
        self._bold = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skipping += 1
        elif tag in _BLOCKS:
            self._end_line()
            if tag in _HEADINGS:
                self._prefix = "## "
            elif tag == "li":
                self._prefix = "- "
        elif tag in ("b", "strong"):
            self._bold += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag in _BLOCKS:
            self._end_line()
        elif tag in ("b", "strong"):
            self._bold = max(0, self._bold - 1)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            self._end_line()

    def handle_data(self, data: str) -> None:
        if self._skipping:
            return
        if data.strip() and not self._bold:
            self._bold_only = False
        self._line.append(data)

    def _end_line(self) -> None:
        text = _SPACES.sub(" ", "".join(self._line)).strip()
        if text:
            prefix = self._prefix
            # "<p><strong>What you'll do</strong></p>": a heading in all but name
            if not prefix and self._bold_only and len(text) <= 80 and not text.endswith("."):
                prefix = "## "
            self.lines.append(prefix + text)
        self._line, self._prefix, self._bold_only = [], "", True

    def close(self) -> None:
        super().close()
        self._end_line()


def html_to_text(markup: str, *, escaped: bool = False) -> str:
    """Plain text, one block per line, headings as "## ", list items as "- ".

    `escaped`: the HTML itself arrives entity-encoded ("&lt;p&gt;", as from
    Greenhouse), so it's decoded once before parsing.
    """
    if escaped:
        markup = html.unescape(markup)
    converter = _Converter()
    converter.feed(markup)
    converter.close()
    return "\n".join(converter.lines)
