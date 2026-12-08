"""
The book reader — books open inside the app, as pages, like a book.

Computer: two pages side by side, an open book (the first page on its own on
the right, like a cover). Phone (or a narrow window): one page at a time.

    ┌──────────────────────────────────────────────────────────┐
    │ ⌂ Title                     [find in book…] ↑↓   Ask · ⤢ │
    │                                                          │
    │        ┌──────────┐┌──────────┐                          │
    │        │  page 12 ││  page 13 │      ← click the left page│
    │        │          ││          │        to go back, the   │
    │        └──────────┘└──────────┘        right to go on    │
    │                 12–13 of 340                             │
    │   ‹   [ 12 ] of 340   ›          −  Fit  +               │
    └──────────────────────────────────────────────────────────┘

Turn pages: ← / → (or Page Up / Down, Space), the ‹ › buttons, clicking a
page, the wheel, or a swipe on a phone. Home / End: first / last page.
Type a number to jump. Find in book: Enter finds the next page with the
words (highlighted on the page), Shift+Enter the one before. Ctrl+wheel or
− / + zoom; Fit shows whole pages again. It opens where you left off.

Pages are drawn on a background thread (core/library/book_pages.py), so
turning never waits — a page not drawn yet shows as blank paper for a
moment, and the next spread is drawn ahead of time.
"""

import queue
from collections import OrderedDict

from PySide6.QtCore import Qt, QThread, Signal, QRectF, QPointF, QTimer, QUrl
from ui.threads import keep_alive
from PySide6.QtGui import QColor, QPainter, QPen, QDesktopServices, QIntValidator, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QVBoxLayout, QLabel, QLineEdit, QPushButton, QWidget, QScrollArea, QFrame,
)

from core.app.platform_info import PHONE_LAYOUT
from core.library import book_pages
from ui import icons, theme

CACHE = 12             # pages kept drawn
GUTTER = 6             # px between the two pages of a spread
MARGIN = 24            # px round the book


class _Painter(QThread):
    """Draws pages one at a time from a queue; newest asks first."""
    drawn = Signal(object, object)          # (page, width), QImage

    def __init__(self, pages):
        super().__init__()
        self.pages = pages
        self.jobs = queue.LifoQueue()
        self._stop = False

    def ask(self, page: int, width: int):
        self.jobs.put((page, width))

    def stop(self):
        self._stop = True
        self.jobs.put(None)
        self.wait(2000)

    def run(self):
        while not self._stop:
            job = self.jobs.get()
            if job is None:
                break
            page, width = job
            try:
                self.drawn.emit(job, self.pages.render(page, width))
            except Exception:
                pass


class _Spread(QWidget):
    """The open book: one or two pages, drawn to fit (or zoomed)."""
    turn = Signal(int)                       # -1 back, +1 on

    def __init__(self, reader):
        super().__init__()
        self.reader = reader
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self._press = None

    def page_rects(self):
        """[(page index or None, QRectF on screen)] for the spread showing."""
        r = self.reader
        pages = r.spread()
        w0, h0 = r.pages.size(next(p for p in pages if p is not None))
        aspect = h0 / w0
        avail_w = self.width() - 2 * MARGIN - GUTTER * (len(pages) - 1)
        avail_h = self.height() - 2 * MARGIN - 22
        page_w = min(avail_w / len(pages), avail_h / aspect) * r.zoom
        page_h = page_w * aspect
        total = page_w * len(pages) + GUTTER * (len(pages) - 1)
        x = max(MARGIN, (self.width() - total) / 2)
        y = max(MARGIN, (self.height() - 22 - page_h) / 2)
        out = []
        for i, p in enumerate(pages):
            out.append((p, QRectF(x + i * (page_w + GUTTER), y, page_w, page_h)))
        return out

    def content_size(self, viewport):
        """How big the book is at this zoom (the scroll area scrolls past the window)."""
        if self.reader.zoom <= 1.0:
            return viewport
        return viewport * self.reader.zoom

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.color("bg")))
        paper = theme.paper_color("paper")
        shadow = theme.paper_color("shadow")
        find = theme.paper_color("find")
        rects = self.page_rects()
        dpr = self.devicePixelRatioF()
        for page, rect in rects:
            if page is None:
                continue
            # Step 1: a soft shadow under the paper, then the page (or blank paper till it's drawn)
            for k in range(4, 0, -1):
                s = QColor(shadow)
                s.setAlpha(int(shadow.alpha() / (k + 1)))
                p.fillRect(rect.adjusted(-k, -k + 2, k, k + 2), s)
            img = self.reader.image(page, int(rect.width() * dpr))
            if img is not None:
                p.drawImage(rect, img)
            else:
                p.fillRect(rect, paper)
            # Step 2: what "find in book" matched on this page — like a
            # highlighter pen (multiplied, so the words stay readable)
            p.save()
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
            for x0, y0, x1, y1 in self.reader.hits.get(page, []):
                p.fillRect(QRectF(rect.left() + x0 * rect.width() - 1, rect.top() + y0 * rect.height(),
                                  (x1 - x0) * rect.width() + 2, (y1 - y0) * rect.height()), find)
            p.restore()
        # Step 3: the fold between two pages
        if len(rects) == 2 and all(pg is not None for pg, _ in rects):
            mid = (rects[0][1].right() + rects[1][1].left()) / 2
            p.setPen(QPen(shadow, GUTTER))
            p.drawLine(QPointF(mid, rects[0][1].top()), QPointF(mid, rects[0][1].bottom()))
        # Step 4: page numbers under the book
        nums = [str(pg + 1) for pg, _ in rects if pg is not None]
        p.setFont(theme.qfont("caption"))
        p.setPen(QColor(theme.color("text_muted")))
        bottom = max(r.bottom() for _, r in rects) + 16
        p.drawText(QRectF(0, bottom - 12, self.width(), 18), Qt.AlignHCenter,
                   f"{'–'.join(nums)} of {self.reader.pages.count}")
        p.end()

    # ── Turning ────────────────────────────────────────────────────────────

    def mousePressEvent(self, e):
        self._press = e.position()

    def mouseReleaseEvent(self, e):
        if self._press is None:
            return
        d = e.position() - self._press
        self._press = None
        if abs(d.x()) > 60 and abs(d.x()) > abs(d.y()):          # a swipe
            self.turn.emit(-1 if d.x() > 0 else 1)
            return
        if abs(d.x()) + abs(d.y()) < 8:                           # a click: left half back, right half on
            self.turn.emit(-1 if e.position().x() < self.width() / 2 else 1)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.reader.zoom_by(1.15 if e.angleDelta().y() > 0 else 1 / 1.15)
        elif self.reader.zoom <= 1.0:
            self.turn.emit(-1 if e.angleDelta().y() > 0 else 1)
        else:
            e.ignore()                                            # zoomed in: the scroll area scrolls

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Right, Qt.Key_PageDown, Qt.Key_Space, Qt.Key_Down) and self.reader.zoom <= 1.0 \
                or k in (Qt.Key_Right, Qt.Key_PageDown):
            self.turn.emit(1)
        elif k in (Qt.Key_Left, Qt.Key_PageUp, Qt.Key_Up) and self.reader.zoom <= 1.0 \
                or k in (Qt.Key_Left, Qt.Key_PageUp):
            self.turn.emit(-1)
        elif k == Qt.Key_Home:
            self.reader.go_to(0)
        elif k == Qt.Key_End:
            self.reader.go_to(self.reader.pages.count - 1)
        else:
            super().keyPressEvent(e)


class BookReader(QWidget):
    ask_about = Signal(str, str)              # domain, what to ask about

    def __init__(self, pages, title: str, path: str = "", domain: str = "", start: int = None,
                 key: str = "", back=None, tts=None, parent=None):
        super().__init__(parent)
        self._back = back                      # "‹ Library" (the reader opens inside the Library)
        # Read aloud (roadmap item 11): the voice reads page after page
        self.tts = tts
        self._reading = False
        self._heard_speaking = False
        self._quiet_ticks = 0
        self._empty_pages = 0
        self._listen = QTimer(self)
        self._listen.setInterval(400)
        self._listen.timeout.connect(self._reading_tick)
        self.setObjectName("bookReader")
        self.pages, self.title, self.path, self.domain = pages, title, path, domain
        self.key = key or path or title
        self.page = start if start is not None else book_pages.last_page(self.key)
        self.page = max(0, min(self.pages.count - 1, self.page))
        self.zoom = 1.0
        self.hits = {}                         # page → highlight boxes for the words being found
        self._found = []                       # pages with them, in order
        self._scan = None                      # (words, next page to look at)
        self._cache = OrderedDict()
        self._asked = set()
        if getattr(self, "_painter", None):   # another book's painter: let it finish
            self._painter.stop()
            keep_alive(self._painter)
        self._painter = None
        if pages.threaded:
            self._painter = _Painter(pages)
            self._painter.drawn.connect(self._drawn)
            self._painter.start()
        self._build()
        self._show()

    # ── Layout ─────────────────────────────────────────────────────────────

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Step 1: the top — the title, find in book, Ask about this, open elsewhere
        top = QFrame()
        top.setObjectName("assessmentHeader")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(12, 8, 12, 8)
        tl.setSpacing(theme.GAP)
        if self._back:
            back = QPushButton("" if PHONE_LAYOUT else "Library")
            back.setObjectName("quietBtn")
            icons.put(back, "chevron-left", tip="Back to the library (Esc)")
            theme.fix_height(back, "row")
            back.clicked.connect(self._back)
            tl.addWidget(back)
            QShortcut(QKeySequence(Qt.Key_Escape), self, self._back)
        head = icons.heading(self.title, "book-open")
        head.setMinimumWidth(80)
        tl.addWidget(head, 1)
        self._find = QLineEdit()
        self._find.setObjectName("chatSearch")
        self._find.setPlaceholderText("Find in this book" if self.pages.searchable else "Pictures of pages — no text to search")
        self._find.setEnabled(self.pages.searchable)
        self._find.setClearButtonEnabled(True)
        self._find.addAction(icons.icon("search", "text_faint"), QLineEdit.LeadingPosition)
        self._find.setMaximumWidth(16777215 if PHONE_LAYOUT else 280)
        theme.fix_height(self._find, "row")
        self._find.returnPressed.connect(lambda: self._find_next(1))
        self._find.textChanged.connect(self._new_words)
        QShortcut(QKeySequence("Shift+Return"), self._find, lambda: self._find_next(-1))
        self._found_lbl = QLabel("")
        self._found_lbl.setObjectName("hint")
        if not PHONE_LAYOUT:
            tl.addWidget(self._find)
            tl.addWidget(self._found_lbl)
        if self.domain:
            ask = QPushButton("" if PHONE_LAYOUT else "Ask about this")
            ask.setObjectName("navBtn")
            icons.put(ask, "message-circle", tip="Ask about this book in its section")
            theme.fix_height(ask, "row")
            ask.clicked.connect(lambda: self.ask_about.emit(self.domain, self.title))
            tl.addWidget(ask)
        # Read aloud: page after page, turning the pages; Pause keeps the place
        self._read_btn = QPushButton("" if PHONE_LAYOUT else "Read aloud")
        self._read_btn.setObjectName("navBtn")
        self._read_btn.setCheckable(True)
        icons.put(self._read_btn, "book-audio", tip="Read the book aloud from this page")
        theme.fix_height(self._read_btn, "row")
        voice = self.tts is not None and getattr(self.tts, "available", False)
        self._read_btn.setEnabled(voice and self.pages.searchable)
        if not voice:
            self._read_btn.setToolTip("The voice isn't set up on this computer")
        elif not self.pages.searchable:
            self._read_btn.setToolTip("Pictures of pages — no text to read")
        self._read_btn.toggled.connect(self._read_toggled)
        tl.addWidget(self._read_btn)
        if self.path and not PHONE_LAYOUT:
            ext = QPushButton()
            ext.setObjectName("smallBtn")
            theme.fix_square(ext, "row")
            icons.put(ext, "external-link", tip="Open in another app")
            ext.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)))
            tl.addWidget(ext)
        lay.addWidget(top)
        if PHONE_LAYOUT:
            row = QHBoxLayout()
            row.setContentsMargins(8, 6, 8, 0)
            row.addWidget(self._find, 1)
            row.addWidget(self._found_lbl)
            lay.addLayout(row)

        # Step 2: the book itself
        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setWidgetResizable(False)
        self._scroll.setAlignment(Qt.AlignCenter)
        self.view = _Spread(self)
        self.view.turn.connect(self.turn)
        self._scroll.setWidget(self.view)
        lay.addWidget(self._scroll, 1)

        # Step 3: the foot — back / page number / on, and zoom
        foot = QFrame()
        foot.setObjectName("assessmentHeader")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(12, 6, 12, 6)
        fl.setSpacing(theme.GAP)

        def square(icon, tip, slot):
            b = QPushButton()
            b.setObjectName("smallBtn")
            theme.fix_square(b, "row")
            icons.put(b, icon, tip=tip)
            b.clicked.connect(slot)
            return b
        fl.addStretch()
        fl.addWidget(square("chevron-left", "Back a page (←)", lambda: self.turn(-1)))
        self._page_box = QLineEdit()
        self._page_box.setValidator(QIntValidator(1, max(1, self.pages.count)))
        self._page_box.setAlignment(Qt.AlignCenter)
        self._page_box.setFixedWidth(64)
        theme.fix_height(self._page_box, "row")
        self._page_box.setToolTip("Type a page number and press Enter")
        self._page_box.returnPressed.connect(lambda: self.go_to(int(self._page_box.text() or 1) - 1))
        fl.addWidget(self._page_box)
        of = QLabel(f"of {self.pages.count}")
        of.setObjectName("hint")
        fl.addWidget(of)
        fl.addWidget(square("chevron-right", "On a page (→)", lambda: self.turn(1)))
        fl.addStretch()
        fl.addWidget(square("minus", "Smaller (Ctrl+wheel)", lambda: self.zoom_by(1 / 1.25)))
        fit = QPushButton("Fit")
        fit.setObjectName("quietBtn")
        theme.fix_height(fit, "row")
        fit.setToolTip("Whole pages again")
        fit.clicked.connect(lambda: self.zoom_by(0))
        fl.addWidget(fit)
        fl.addWidget(square("plus", "Bigger (Ctrl+wheel)", lambda: self.zoom_by(1.25)))
        lay.addWidget(foot)

    # ── Pages ──────────────────────────────────────────────────────────────

    def two_up(self) -> bool:
        """An open book when there's room for two pages; one at a time otherwise."""
        if PHONE_LAYOUT or self.pages.count < 2 or self.zoom > 1.0:
            return False
        w, h = self.pages.size(0)
        vw, vh = self._scroll.viewport().width(), self._scroll.viewport().height()
        return vw >= 2 * (vh - 2 * MARGIN - 22) * w / h * 0.9 or vw > 1000

    def spread(self):
        """The pages showing: [page] or, as an open book, [left, right] — page 1
        on its own on the right, then 2–3, 4–5…"""
        if not self.two_up():
            return [self.page]
        if self.page == 0:
            return [None, 0]
        left = self.page if self.page % 2 == 1 else self.page - 1
        return [left, left + 1 if left + 1 < self.pages.count else None]

    def turn(self, step: int):
        pages = [p for p in self.spread() if p is not None]
        target = (max(pages) + 1) if step > 0 else (min(pages) - (2 if self.two_up() else 1))
        if self.two_up() and step < 0 and min(pages) == 1:
            target = 0
        self.go_to(max(0, min(self.pages.count - 1, target)))

    def go_to(self, page: int):
        self.page = max(0, min(self.pages.count - 1, page))
        book_pages.remember_page(self.key, self.page)
        self._show()

    def zoom_by(self, factor: float):
        self.zoom = 1.0 if factor == 0 else max(1.0, min(4.0, self.zoom * factor))
        self._show()

    def _show(self):
        vp = self._scroll.viewport().size()
        self.view.resize(self.view.content_size(vp))
        self._page_box.setText(str(self.page + 1))
        self.view.update()
        self.view.setFocus()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._show()

    def image(self, page: int, width: int):
        """A drawn page, or None while it's being drawn (asked for here, with
        the next pages ahead)."""
        width = max(100, int(round(width / 50.0) * 50))            # fewer redraws while resizing
        key = (page, width)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if not self.pages.threaded:
            img = self.pages.render(page, width, theme.PAPER["paper"], theme.PAPER["ink"]) \
                if isinstance(self.pages, book_pages.TextPages) else self.pages.render(page, width)
            self._keep(key, img)
            return img
        for ahead in (page, page + 1, page + 2, page - 1):
            k = (ahead, width)
            if 0 <= ahead < self.pages.count and k not in self._cache and k not in self._asked:
                self._asked.add(k)
                self._painter.ask(*k)
        # Meanwhile: the same page drawn at another size, if there is one
        return next((img for (pg, _), img in reversed(self._cache.items()) if pg == page), None)

    def _drawn(self, key, img):
        self._asked.discard(key)
        if img is not None and not img.isNull():
            self._keep(key, img)
            self.view.update()

    def _keep(self, key, img):
        self._cache[key] = img
        while len(self._cache) > CACHE:
            self._cache.popitem(last=False)

    # ── Find in this book ──────────────────────────────────────────────────

    def _new_words(self, _text):
        self.hits, self._found, self._scan = {}, [], None
        self._found_lbl.setText("")
        self.view.update()

    def _find_next(self, step: int):
        words = self._find.text().strip()
        if not words or not self.pages.searchable:
            return
        if self._scan is None:
            # Step 1: look through the whole book a few pages at a time (the
            # window keeps answering), going to the first match from here
            self._scan = [words, 0, step]
            self._found_lbl.setText("Looking…")
            QTimer.singleShot(0, self._scan_some)
            return
        self._jump(step)

    def _scan_some(self):
        if self._scan is None:
            return
        words, at, step = self._scan
        end = min(self.pages.count, at + 25)
        for pg in range(at, end):
            boxes = self.pages.find(pg, words)
            if boxes:
                self.hits[pg] = boxes
                self._found.append(pg)
        self._scan[1] = end
        if end < self.pages.count:
            self._found_lbl.setText(f"Looking… {len(self._found)} pages so far")
            QTimer.singleShot(0, self._scan_some)
        else:
            self._found_lbl.setText(f"{len(self._found)} page{'s' if len(self._found) != 1 else ''}"
                                    if self._found else "Not in this book")
            self._jump(step, first=True)

    def _jump(self, step: int, first: bool = False):
        if not self._found:
            return
        showing = [p for p in self.spread() if p is not None]
        if step > 0:
            after = [p for p in self._found if p > max(showing) or (first and p >= min(showing))]
            target = after[0] if after else self._found[0]
        else:
            before = [p for p in self._found if p < min(showing)]
            target = before[-1] if before else self._found[-1]
        self.go_to(target)
        n = self._found.index(target) + 1
        self._found_lbl.setText(f"{n} of {len(self._found)} pages")

    def mark_passage(self, passage: str, page: int = None) -> bool:
        """
        Source to page: show where an answer's passage is and mark it.
        Step 1: a few short runs of its words (book_pages.passage_phrases)
        Step 2: look on its page and the ones either side — or, with no page
                (a hand-written guide), through the book
        Step 3: the first page with them → go there, marked like a Find
        Returns False when the words weren't found (the page still shows).
        """
        phrases = book_pages.passage_phrases(passage)
        if not phrases or not self.pages.searchable:
            return False
        if page is not None:
            order = [page, page + 1, page - 1]
        else:
            order = range(min(self.pages.count, 400))
        for pg in order:
            if not 0 <= pg < self.pages.count:
                continue
            boxes = []
            for phrase in phrases:
                boxes += self.pages.find(pg, phrase)
            if boxes:
                self.hits, self._found, self._scan = {pg: boxes}, [pg], None
                self._found_lbl.setText("The part the answer used is marked")
                self.go_to(pg)
                self.view.update()
                return True
        self._found_lbl.setText("Couldn't find the exact words here")
        return False

    # ── Read aloud ──────────────────────────────────────────────────────────

    def _read_toggled(self, on: bool):
        """Step 1: on → read from the page showing; off → stop (the page is remembered)."""
        if on:
            self._reading = True
            self._read_btn.setText("" if PHONE_LAYOUT else "Pause")
            self._empty_pages = 0
            self._speak_page()
        else:
            self.stop_reading()

    def _speak_page(self):
        """Step 2: this page's text, sentence by sentence, to the voice."""
        import re
        text = self.pages.text(self.page) or ""
        text = re.sub(r"-\n(\w)", r"\1", text)                 # hyphen-broken words joined
        text = " ".join(text.split())
        self._heard_speaking, self._quiet_ticks = False, 0
        if len(text) < 3:
            self._empty_pages += 1
            if self._empty_pages >= 5:
                self.stop_reading()
                return
            self._next_page()
            return
        self._empty_pages = 0
        self.tts.stop()
        self.tts.begin_reply()
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            self.tts.on_token(sentence + " ")
        self.tts.flush()
        self._listen.start()

    def _reading_tick(self):
        """Step 3: once the voice has spoken and gone quiet, on to the next page."""
        if not self._reading:
            self._listen.stop()
            return
        if self.tts.is_speaking():
            self._heard_speaking, self._quiet_ticks = True, 0
            return
        self._quiet_ticks += 1
        if self._quiet_ticks >= (2 if self._heard_speaking else 15):    # (15 × 0.4 s: it never started)
            self._listen.stop()
            self._next_page()

    def _next_page(self):
        if self.page >= self.pages.count - 1:
            self.stop_reading()
            return
        self.go_to(self.page + 1)
        self._speak_page()

    def stop_reading(self):
        self._reading = False
        self._listen.stop()
        if self.tts is not None:
            self.tts.stop()
        if self._read_btn.isChecked():
            self._read_btn.blockSignals(True)
            self._read_btn.setChecked(False)
            self._read_btn.blockSignals(False)
        self._read_btn.setText("" if PHONE_LAYOUT else "Read aloud")

    def close_reader(self):
        self.stop_reading()
        if self._painter:
            self._painter.stop()
            keep_alive(self._painter)          # it may be part-way through a page
            self._painter = None
