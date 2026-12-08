from api.ad_text import BlockKind, ad_text

AD = """\
#### Join our Community of Solvers

Für unseren Bereich **[Consulting](https://example.com/consulting)** suchen wir dich.

# **Das erwartet dich**

- Public &amp; Infrastructure  projects
* Arbeit mit \\-Python\\-

**Ihr Profil**
1. 3+ Jahre Erfahrung
"""


def test_markdown_becomes_plain_blocks() -> None:
    ad = ad_text(AD)
    shown = [(b.kind, ad.text[b.start : b.end]) for b in ad.blocks]
    assert shown == [
        (BlockKind.HEADING, "Join our Community of Solvers"),  # markdown heading
        (BlockKind.TEXT, "Für unseren Bereich Consulting suchen wir dich."),
        (BlockKind.HEADING, "Das erwartet dich"),
        (BlockKind.BULLET, "Public & Infrastructure projects"),
        (BlockKind.BULLET, "Arbeit mit -Python-"),
        (BlockKind.HEADING, "Ihr Profil"),
        (BlockKind.BULLET, "3+ Jahre Erfahrung"),
    ]


def test_blocks_are_joined_by_newlines() -> None:
    ad = ad_text(AD)
    assert ad.text == "\n".join(ad.text[b.start : b.end] for b in ad.blocks)


def test_no_html_survives() -> None:
    ad = ad_text("&lt;script&gt;alert(1)&lt;/script&gt;")
    assert ad.text == "<script>alert(1)</script>"  # plain text; the web app escapes it
