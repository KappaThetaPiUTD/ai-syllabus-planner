"""Step 1 of the pipeline: check the upload and pull the plain text out of it."""
from __future__ import annotations

import io
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError


class BadFile(ValueError):
    """The upload can't be used. The message is shown to the student as-is."""


def check_upload(data: bytes, suffix: str, max_pages: int) -> None:
    """Reject files that would waste an AI request or crash the parser."""
    if not data.strip():
        raise BadFile("That file is empty.")
    if suffix == ".txt":
        if b"\x00" in data[:4096]:
            raise BadFile("That .txt file isn't plain text.")
        return
    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise BadFile("That file isn't a real PDF (it may just be renamed). Export or download it as a PDF and try again.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise BadFile("That PDF is password-protected. Remove the password (or print it to a new PDF) and upload it again.")
        pages = len(reader.pages)
    except BadFile:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise BadFile(f"That PDF looks damaged and can't be opened ({str(exc)[:80]}).") from exc
    except Exception as exc:  # pypdf can raise many things on hostile files
        raise BadFile("That PDF can't be opened.") from exc
    if pages == 0:
        raise BadFile("That PDF has no pages.")
    if pages > max_pages:
        raise BadFile(f"That PDF has {pages} pages. A syllabus is rarely more than {max_pages}, so upload just the syllabus part.")


def extract_text(path: Path) -> str:
    """Return the selectable text of a PDF. Scanned (image-only) PDFs return ''.

    Gemini also gets the PDF itself, so it can still read scanned pages.
    """
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8", errors="ignore")
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        reader.decrypt("")
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # a single malformed page shouldn't kill the upload
            text = ""
        if text.strip():
            pages.append(f"--- Page {i} ---\n{text.strip()}")
    return "\n\n".join(pages)[:400_000]
