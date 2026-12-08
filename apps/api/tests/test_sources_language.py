from api.sources.language import detect_language
from tests.ba_samples import ENGLISH_TEXT, GERMAN_TEXT


def test_english_ad() -> None:
    assert detect_language(ENGLISH_TEXT) == "en"


def test_german_ad_even_with_an_english_heading() -> None:
    assert detect_language("# Your Tasks\n\n" + GERMAN_TEXT) == "de"


def test_too_little_text_is_unclear() -> None:
    assert detect_language("Full Stack AI Engineer (m/w/d)") is None


def test_evenly_mixed_text_is_unclear() -> None:
    assert detect_language(ENGLISH_TEXT + " " + GERMAN_TEXT) is None
