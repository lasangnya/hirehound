import pytest

from api.cv.pdf import MAX_PAGES, CvReadError, extract_text
from tests.cv_samples import SAMPLE_CV_TEXT, make_pdf

ASCII_LINES = [line.encode("ascii", "ignore").decode() for line in SAMPLE_CV_TEXT.splitlines()]


def test_reads_the_text_of_a_pdf() -> None:
    text = extract_text(make_pdf(ASCII_LINES))

    assert "Senior Android Engineer" in text
    assert "Associate Android Developer (Google)" in text


def test_up_to_max_pages_is_fine() -> None:
    text = extract_text(make_pdf(ASCII_LINES, pages=MAX_PAGES))

    assert text.count("Senior Android Engineer") == MAX_PAGES * 2  # headline + role, per page


def test_more_than_max_pages_is_refused() -> None:
    with pytest.raises(CvReadError, match=f"6 pages, more than {MAX_PAGES}"):
        extract_text(make_pdf(ASCII_LINES, pages=MAX_PAGES + 1))


def test_scanned_pdf_without_text_is_refused() -> None:
    with pytest.raises(CvReadError, match="scanned"):
        extract_text(make_pdf(["Page 1"]))


def test_not_a_pdf_is_refused() -> None:
    with pytest.raises(CvReadError, match="not a readable PDF"):
        extract_text(b"this is not a pdf")
