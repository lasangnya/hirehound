"""Text out of a CV PDF, with pypdf (pure Python, no system libraries)."""

from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MIN_CHARS = 200  # less than this from a whole CV means there's no text layer
MAX_PAGES = 5  # a CV is 1-3 pages; more is likely the wrong file (and costs tokens)


class CvReadError(ValueError):
    pass


def extract_text(source: Path | bytes) -> str:
    """Raises CvReadError for broken, encrypted, too long or scanned (image-only) PDFs."""
    try:
        reader = PdfReader(BytesIO(source) if isinstance(source, bytes) else source)
        if reader.is_encrypted:
            raise CvReadError("the PDF is password-protected: export it without a password")
        # Checked before extracting any text: a long PDF is never read or sent to the LLM
        if len(reader.pages) > MAX_PAGES:
            raise CvReadError(
                f"the PDF has {len(reader.pages)} pages, more than {MAX_PAGES}: "
                "is this the right file? A CV should be a few pages."
            )
        pages = [page.extract_text() or "" for page in reader.pages]
    except PdfReadError as error:
        raise CvReadError(f"not a readable PDF: {error}") from error

    text = "\n\n".join(page.strip() for page in pages).strip()
    if len(text) < MIN_CHARS:
        raise CvReadError(
            f"only {len(text)} characters of text found: the PDF is probably a scanned "
            "image. Export the CV as a text PDF (e.g. from Word or Google Docs)."
        )
    return text
