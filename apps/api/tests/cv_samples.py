"""Synthetic CV for tests (a fictional person; never put real CVs in the repo)."""

from pathlib import Path

SAMPLE_CV_TEXT = (Path(__file__).parent / "fixtures" / "sample_cv.txt").read_text()


def make_pdf(lines: list[str], pages: int = 1) -> bytes:
    """A minimal PDF with these lines of text (ASCII only) on each page, built
    by hand so tests need no PDF-writing library and no binary fixture."""

    def escape(line: str) -> str:
        return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text_ops = "".join(f"({escape(line)}) Tj T* " for line in lines)
    stream = f"BT /F1 10 Tf 12 TL 40 800 Td {text_ops}ET".encode("latin-1")
    # Objects: 1 catalog, 2 page list, 3 font, 4 content (shared), then one per page
    page_ids = range(5, 5 + pages)
    kids = b" ".join(b"%d 0 R" % i for i in page_ids)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, pages),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    ] + [
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 3 0 R >> >> /Contents 4 0 R >>"
    ] * pages
    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return pdf
