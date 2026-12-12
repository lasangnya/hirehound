"""Ad HTML -> plain text with "## " headings and "- " bullets."""

from api.ad_text import BlockKind, ad_text
from api.sources.html_text import html_to_text

AD = """
<div><h2>About the role</h2>
<p>You'll build our <a href="https://x.example">mobile app</a> &amp; its API.</p>
<p><strong>What you bring</strong></p>
<ul><li>5+ years of <b>Kotlin</b></li><li>Jetpack Compose</ul>
<p>Line one<br>line two</p>
<script>alert("hi")</script><style>p { color: red }</style>
</div>
"""


def test_structure_is_kept_and_markup_dropped() -> None:
    assert html_to_text(AD).splitlines() == [
        "## About the role",
        "You'll build our mobile app & its API.",
        "## What you bring",
        "- 5+ years of Kotlin",
        "- Jetpack Compose",  # an unclosed <li> still ends with its list
        "Line one",
        "line two",
    ]


def test_entity_escaped_html_is_decoded_first() -> None:
    escaped = (
        "&lt;p&gt;Fish &amp;amp; chips&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Kotlin&lt;/li&gt;&lt;/ul&gt;"
    )
    assert html_to_text(escaped, escaped=True) == "Fish & chips\n- Kotlin"


def test_a_bold_sentence_is_not_a_heading() -> None:
    assert html_to_text("<p><b>We are hiring in Berlin.</b></p>") == "We are hiring in Berlin."


def test_the_ad_view_reads_the_result_as_blocks() -> None:
    kinds = [block.kind for block in ad_text(html_to_text(AD)).blocks]
    assert kinds[:4] == [BlockKind.HEADING, BlockKind.TEXT, BlockKind.HEADING, BlockKind.BULLET]
