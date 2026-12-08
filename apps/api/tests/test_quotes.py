from api.quotes import QuoteSource, find_span

SOURCE = QuoteSource("Led the migra-\ntion to Jetpack Compose, cutting crash rate by 40%.")


def test_ignores_case_punctuation_and_line_breaks() -> None:
    assert SOURCE.contains("led the MIGRATION to jetpack compose")
    assert SOURCE.contains("crash-rate by 40 %")


def test_words_not_in_the_text_fail() -> None:
    assert not SOURCE.contains("Led the migration to Flutter")


def test_too_short_to_prove_anything() -> None:
    assert not SOURCE.contains("Le")  # "le" is in "Led", but proves nothing
    assert not SOURCE.contains("...")


def test_html_entities_count_as_their_character() -> None:
    assert QuoteSource("Public &amp; Infrastructure").contains("Public & Infrastructure")
    assert QuoteSource("Public & Infrastructure").contains("Public &amp; Infrastructure")


def test_find_span_points_into_the_original_text() -> None:
    text = "Profil:\n- 3+ Jahre mit Python,\n  TypeScript und SQL"
    start, end = find_span(text, "3+ jahre mit python, typescript") or (0, 0)
    assert text[start:end] == "3+ Jahre mit Python,\n  TypeScript"


def test_find_span_survives_characters_that_casefold_longer() -> None:
    text = "Sehr gute Deutschkenntnisse, Spaß an Teamarbeit"
    start, end = find_span(text, "SPASS an teamarbeit") or (0, 0)
    assert text[start:end] == "Spaß an Teamarbeit"


def test_find_span_missing_or_too_short() -> None:
    assert find_span("Kotlin and Go", "Rust") is None
    assert find_span("Kotlin and Go", "Go") is None
