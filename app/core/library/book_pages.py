"""
A book's pages, for the reader (ui/panels/book_reader.py) — no Qt widgets.

Three kinds of book, one shape (count, size, render, find):
  PdfPages     a PDF, drawn by PyMuPDF (already used by ingest) at any size,
               with text search
  ImagePages   the page pictures ingest saved (knowledge_base/<folder>/_images/
               <source>_p001.jpg…) — used when PyMuPDF isn't there (the phone)
  TextPages    a .txt / .md guide, laid out as pages by Qt's text layout

    pages = open_book("knowledge_base/survival/sas.pdf", "survival", "sas")
    pages.count, pages.size(0) → (w, h), pages.render(0, 900) → QImage
    pages.find(12, "tourniquet") → [(x0, y0, x1, y1) as fractions of the page]

Where you left off is kept per book in memory/reading.json.
"""

import json
import os
import threading
from pathlib import Path
from typing import List, Optional, Tuple

READING = Path("memory") / "reading.json"


def _pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        try:
            import fitz
            return fitz
        except ImportError:
            return None


class PdfPages:
    """Step 1: a PDF. Each thread opens its own copy (PyMuPDF isn't shared
    between threads), so pages can be drawn in the background."""
    threaded = True
    searchable = True

    def __init__(self, path: Path):
        self.path = str(path)
        self._local = threading.local()
        doc = self._doc()
        self.count = doc.page_count
        self._sizes = [(p.rect.width, p.rect.height) for p in doc]

    def _doc(self):
        doc = getattr(self._local, "doc", None)
        if doc is None:
            doc = _pymupdf().open(self.path)
            self._local.doc = doc
        return doc

    def size(self, i: int) -> Tuple[float, float]:
        return self._sizes[i]

    def render(self, i: int, width_px: int):
        from PySide6.QtGui import QImage
        mu = _pymupdf()
        page = self._doc()[i]
        zoom = max(0.2, width_px / page.rect.width)
        pix = page.get_pixmap(matrix=mu.Matrix(zoom, zoom), alpha=False)
        fmt = QImage.Format_RGB888 if pix.n == 3 else QImage.Format_Grayscale8
        return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()

    def find(self, i: int, text: str) -> List[Tuple[float, float, float, float]]:
        page = self._doc()[i]
        w, h = page.rect.width, page.rect.height
        return [(r.x0 / w, r.y0 / h, r.x1 / w, r.y1 / h) for r in page.search_for(text)]

    def text(self, i: int) -> str:
        return self._doc()[i].get_text()


class ImagePages:
    """Step 2: the pictures ingest saved of every page (no search: no text)."""
    threaded = True
    searchable = False

    def __init__(self, files: List[Path]):
        from PySide6.QtGui import QImageReader
        self.files = files
        self.count = len(files)
        first = QImageReader(str(files[0])).size()
        self._size = (max(1, first.width()), max(1, first.height()))

    def size(self, i: int):
        return self._size

    def render(self, i: int, width_px: int):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        img = QImage(str(self.files[i]))
        return img.scaledToWidth(max(50, width_px), Qt.SmoothTransformation) if not img.isNull() else img

    def find(self, i, text):
        return []

    def text(self, i):
        return ""


class TextPages:
    """Step 3: a text guide set as book pages (A5-ish, the reading font)."""
    threaded = False          # Qt's text layout stays on the window's thread
    searchable = True
    PAGE = (420.0, 595.0)     # points, A5
    MARGIN = 36.0

    def __init__(self, path: Path):
        from PySide6.QtGui import QTextDocument, QFont
        from PySide6.QtCore import QSizeF
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
        self.doc = QTextDocument()
        font = QFont()
        font.setPointSizeF(10.5)
        self.doc.setDefaultFont(font)
        if str(path).lower().endswith(".md"):
            self.doc.setMarkdown(raw)
        else:
            self.doc.setPlainText(raw)
        self.doc.setDocumentMargin(self.MARGIN)
        self.doc.setPageSize(QSizeF(*self.PAGE))
        self.count = max(1, self.doc.pageCount())

    def size(self, i):
        return self.PAGE

    def render(self, i: int, width_px: int, paper=None, ink=None):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter, QColor, QAbstractTextDocumentLayout, QPalette
        scale = width_px / self.PAGE[0]
        img = QImage(int(width_px), int(self.PAGE[1] * scale), QImage.Format_RGB32)
        img.fill(QColor(paper or "white"))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.scale(scale, scale)
        p.translate(0, -i * self.PAGE[1])
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.clip = QRectF(0, i * self.PAGE[1], self.PAGE[0], self.PAGE[1])
        if ink:
            ctx.palette.setColor(QPalette.Text, QColor(ink))
        self.doc.documentLayout().draw(p, ctx)
        p.end()
        return img

    def find(self, i: int, text: str):
        from PySide6.QtGui import QTextCursor
        out = []
        top, bottom = i * self.PAGE[1], (i + 1) * self.PAGE[1]
        cur = self.doc.find(text, QTextCursor(self.doc))
        layout = self.doc.documentLayout()
        while not cur.isNull():
            block = cur.block()
            rect = layout.blockBoundingRect(block)
            if top <= rect.top() < bottom:
                out.append((rect.left() / self.PAGE[0], (rect.top() - top) / self.PAGE[1],
                            rect.right() / self.PAGE[0], (rect.bottom() - top) / self.PAGE[1]))
            cur = self.doc.find(text, cur)
        return out

    def text(self, i):
        """The words on page i — line by line, so a paragraph that runs over a page
        break is split where the page breaks (read aloud, find)."""
        layout = self.doc.documentLayout()
        top, bottom = i * self.PAGE[1], (i + 1) * self.PAGE[1]
        out, block = [], self.doc.begin()
        while block.isValid():
            rect = layout.blockBoundingRect(block)
            if rect.bottom() >= top and rect.top() < bottom:
                lay, words = block.layout(), block.text()
                for j in range(lay.lineCount()):
                    line = lay.lineAt(j)
                    y = rect.top() + line.y()
                    if top <= y < bottom:
                        out.append(words[line.textStart():line.textStart() + line.textLength()])
                out.append("\n")
            elif rect.top() >= bottom:
                break
            block = block.next()
        return " ".join("".join(out).split(" ")).strip()


def page_pictures(domain: str, source: str, kb: Path = Path("knowledge_base")) -> List[Path]:
    """The pictures ingest saved of this book's pages, in order (all of them, or none)."""
    folder = kb / domain / "_images"
    if not folder.is_dir():
        return []
    import re
    numbered = []
    for f in folder.glob(f"{source}_p[0-9]*.jpg"):
        m = re.fullmatch(re.escape(source) + r"_p(\d+)\.jpg", f.name)
        if m:
            numbered.append((int(m.group(1)), f))
    return [f for _, f in sorted(numbered)]          # by number: p999 before p1000


def open_book(path: str, domain: str = "", source: str = ""):
    """The best way to show this book here: the PDF itself, its saved page
    pictures, or the text set as pages. None when there's nothing to show."""
    p = Path(path) if path else None
    if p and p.suffix.lower() == ".pdf" and p.exists() and _pymupdf():
        try:
            return PdfPages(p)
        except Exception:
            pass
    if domain and source:
        pics = page_pictures(domain, source)
        if pics:
            return ImagePages(pics)
    if p and p.suffix.lower() in (".txt", ".md") and p.exists():
        return TextPages(p)
    return None


# ── Where you left off ─────────────────────────────────────────────────────

def last_page(key: str) -> int:
    try:
        return int(json.loads(READING.read_text(encoding="utf-8")).get(key, 0))
    except Exception:
        return 0


def remember_page(key: str, page: int):
    try:
        data = json.loads(READING.read_text(encoding="utf-8")) if READING.exists() else {}
    except Exception:
        data = {}
    data[key] = int(page)
    try:
        READING.parent.mkdir(parents=True, exist_ok=True)
        tmp = READING.with_suffix(".saving")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, READING)
    except OSError:
        pass


def passage_phrases(passage: str, size: int = 4, most: int = 6) -> List[str]:
    """
    A few short runs of the passage's words, spread through it, to find it on
    the page (source to page). The library keeps passages as one tidied line,
    so a whole sentence rarely matches the page's own line breaks and hyphens;
    four words in a row usually do. Runs with numbers only or very short words
    are skipped (they match everywhere).
    """
    import re
    words = [w.strip(".,;:!?()[]\"'“”‘’") for w in (passage or "").split()]
    words = [w for w in words if w]
    if len(words) < size:
        return [" ".join(words)] if words else []
    starts = sorted({int(i * (len(words) - size) / max(1, most - 1)) for i in range(most)})
    out = []
    for i in starts:
        run = words[i:i + size]
        if sum(len(w) for w in run) < 12 or all(re.fullmatch(r"[\d.,%-]+", w) for w in run):
            continue
        phrase = " ".join(run)
        if phrase not in out:
            out.append(phrase)
    return out
