from api.matching.chunking import (
    MAX_CHARS,
    Chunk,
    chunk_ad,
    classify,
    embedding_text,
    is_contact_line,
)
from api.models import ChunkSection as S

ENGLISH_AD = """\
We are a small product company in Berlin.

# Your Tasks
- Build AI features end to end
- Own the React frontend

**Your Profile**
- 3+ years with Python and TypeScript

Nice to have:
- Experience with LLMs

OUR OFFER
- 30 days of holiday

Contact
Jane Example, jane@example.com, +49 30 000000
"""

GERMAN_AD = """\
Deine Aufgaben
* Du entwickelst unsere Plattform weiter.

Das bringst du mit
* Erfahrung mit Kotlin

Von Vorteil
* Kenntnisse in Kubernetes

Was wir bieten
* Hybrides Arbeiten

Ansprechpartnerin
Erika Beispiel
"""


def sections(chunks: list[Chunk]) -> list[tuple[S, str | None]]:
    return [(c.section, c.heading) for c in chunks]


def test_english_headings_in_many_styles() -> None:
    chunks = chunk_ad("AI Engineer", "Example GmbH", "Berlin", ENGLISH_AD)

    assert sections(chunks) == [
        (S.OVERVIEW, None),
        (S.OTHER, None),  # text before the first heading
        (S.RESPONSIBILITIES, "Your Tasks"),  # markdown heading
        (S.REQUIREMENTS, "Your Profile"),  # bold line
        (S.NICE_TO_HAVE, "Nice to have"),  # plain short line with a colon
        (S.BENEFITS, "OUR OFFER"),  # all caps
    ]
    assert chunks[0].content == "AI Engineer\nExample GmbH · Berlin"


def test_contact_sections_are_dropped() -> None:
    text = " ".join(c.content for c in chunk_ad("AI Engineer", "X", "Berlin", ENGLISH_AD))
    assert "jane@example.com" not in text


def test_german_headings_and_von_vorteil_is_not_a_benefit() -> None:
    chunks = chunk_ad("Entwickler", "Beispiel AG", "München", GERMAN_AD)

    assert sections(chunks)[1:] == [
        (S.RESPONSIBILITIES, "Deine Aufgaben"),
        (S.REQUIREMENTS, "Das bringst du mit"),
        (S.NICE_TO_HAVE, "Von Vorteil"),  # checked before "Vorteile" (benefits)
        (S.BENEFITS, "Was wir bieten"),
    ]
    assert "Erika" not in " ".join(c.content for c in chunks)


def test_an_ad_without_headings_is_one_section() -> None:
    chunks = chunk_ad("Dev", "X", "", "Just one paragraph about the job.")

    assert sections(chunks) == [(S.OVERVIEW, None), (S.OTHER, None)]
    assert chunks[0].content == "Dev\nX"  # empty location left out


def test_sentences_and_bullets_are_not_headings() -> None:
    ad = (
        "Your profile\nFamiliarity with AWS is a plus.\n- Skills: Python\n"
        "WE'D LOVE TO MEET YOU IF...\n- curious"
    )
    chunks = chunk_ad("Dev", "X", "Berlin", ad)

    assert sections(chunks)[1:] == [
        (S.REQUIREMENTS, "Your profile"),
        (S.REQUIREMENTS, "WE'D LOVE TO MEET YOU IF"),  # "..." still a heading
    ]
    assert chunks[1].content == "Familiarity with AWS is a plus.\n- Skills: Python"


def test_long_sections_are_split_with_one_line_of_overlap() -> None:
    lines = [f"- requirement number {i} " + "x" * 80 for i in range(40)]
    chunks = chunk_ad("Dev", "X", "Berlin", "Your Profile\n" + "\n".join(lines))
    pieces = [c for c in chunks if c.section is S.REQUIREMENTS]

    assert len(pieces) > 1
    assert all(len(p.content) <= MAX_CHARS for p in pieces)
    first, second = pieces[0].content.splitlines(), pieces[1].content.splitlines()
    assert second[0] == first[-1]  # the overlap line
    assert {line for p in pieces for line in p.content.splitlines()} == set(lines)


def test_unknown_headings_are_other() -> None:
    assert classify("Inclusive by design") is S.OTHER
    assert classify("Kontaktperson") is None


def test_embedding_text_adds_title_and_heading() -> None:
    chunk = Chunk(S.REQUIREMENTS, "Your Profile", "- Python")

    assert embedding_text(chunk, "AI Engineer") == "AI Engineer – Your Profile\n- Python"
    assert embedding_text(Chunk(S.OVERVIEW, None, "AI Engineer\nX"), "AI Engineer") == (
        "AI Engineer\nX"
    )


def test_contact_lines_without_a_heading_are_dropped() -> None:
    ad = (
        "Your Profile\n- 3+ years of Python\n"
        "Questions? Write to jobs@example.com\n"
        "Erika Beispiel, Tel. 030 1234567\n"
        "- Mobile +49 171 2345678\n"
    )
    chunks = chunk_ad("Dev", "ACME", "Berlin", ad)
    assert [c.content for c in chunks[1:]] == ["- 3+ years of Python"]


def test_salaries_dates_and_years_are_not_phone_numbers() -> None:
    for line in [
        "Salary: 60000 - 65000 EUR per year",
        "Start: 01.01.2027 or later",
        "Gehalt 55.000 - 70.000 €",
        "Experience from 2019 - 2024 with C++ 17",
    ]:
        assert not is_contact_line(line), line
