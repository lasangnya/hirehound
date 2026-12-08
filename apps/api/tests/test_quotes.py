from api.quotes import QuoteSource

SOURCE = QuoteSource("Led the migra-\ntion to Jetpack Compose, cutting crash rate by 40%.")


def test_ignores_case_punctuation_and_line_breaks() -> None:
    assert SOURCE.contains("led the MIGRATION to jetpack compose")
    assert SOURCE.contains("crash-rate by 40 %")


def test_words_not_in_the_text_fail() -> None:
    assert not SOURCE.contains("Led the migration to Flutter")


def test_too_short_to_prove_anything() -> None:
    assert not SOURCE.contains("Le")  # "le" is in "Led", but proves nothing
    assert not SOURCE.contains("...")
