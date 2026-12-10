"""
Reading scanned books (owner, 2026-12-10: "4" — the PDFs that are only
pictures of pages, which the library listed as "no text to search"). No Qt.

RapidOCR (rapidocr_onnxruntime: PaddleOCR's models on ONNX Runtime) runs
offline on the processor; its models come inside the package. Measured here:
about 1.4 s a page at 200 dpi on 4 cores, a clean scan read almost word for
word ("2,000" came back as "2,0o0").

read_pdf(path, progress) → [(page number, text)], pages in order; a page that
already has a text layer keeps it (no recognition needed). Lines are put in
reading order: top to bottom, and left to right on the same line.
available() → False when the package isn't installed (tools/ingest.py then
records the book as before, and Settings › This copy offers to install it).
"""

from pathlib import Path
from typing import Callable, List, Optional, Tuple

DPI = 200                      # enough for book print; higher is slower, not better
_engine = None


def available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _ocr():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        _engine = RapidOCR()
    return _engine


def _in_reading_order(result) -> str:
    """RapidOCR's [(box, text, score)] → lines top to bottom; pieces on one line left to right."""
    items = []
    for box, text, score in result or []:
        if not text or (score is not None and float(score) < 0.5):
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append((min(ys), max(ys), min(xs), text))
    items.sort(key=lambda t: (t[0], t[2]))
    lines, current, bottom = [], [], None
    for top, low, left, text in items:
        if current and bottom is not None and top > bottom - (low - top) * 0.5:
            lines.append(" ".join(t for _, t in sorted(current)))
            current = []
        current.append((left, text))
        bottom = low if bottom is None or not current[:-1] else max(bottom, low)
    if current:
        lines.append(" ".join(t for _, t in sorted(current)))
    return "\n".join(lines)


def read_page(png: bytes) -> str:
    result, _ = _ocr()(png)
    return _in_reading_order(result)


def read_pdf(path: Path, progress: Optional[Callable[[int, int], None]] = None,
             dpi: int = DPI, max_pages: Optional[int] = None) -> List[Tuple[int, str]]:
    """
    Step 1: each page — its own text if it has some, else a picture of it at `dpi`
    Step 2: the picture read (read_page); progress(page, pages) after each
    Step 3: [(page number from 1, text)] for pages with words on them
    """
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    doc = fitz.open(str(path))
    total = len(doc) if max_pages is None else min(len(doc), max_pages)
    out = []
    try:
        for i in range(total):
            page = doc[i]
            text = page.get_text()
            if len(text.split()) < 20:
                text = read_page(page.get_pixmap(dpi=dpi).tobytes("png"))
            if text.strip():
                out.append((i + 1, text))
            if progress:
                progress(i + 1, total)
    finally:
        doc.close()
    return out
