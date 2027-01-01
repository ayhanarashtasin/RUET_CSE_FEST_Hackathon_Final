"""The text layer of a PDF. A scan has none: then a model reads the file itself (intake.read_file)."""

import pymupdf


def pdf_text(data: bytes) -> str:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as file:
            return "\n".join(page.get_text() for page in file).strip()
    except Exception:  # broken, empty or not a PDF: whatever a caller sends must not stop the case
        return ""
