"""
Library → Search view — your books, your notes and Wikipedia in one list
(core/library/search_all.py).

Results come in groups — In your books / Your notes / Wikipedia — and each
says where it's from ("Edible Wild Plants · p. 12 · plants"). Click one:
  book       the passage, the page itself as a picture, "Open the book"
  note       the passage from your note
  Wikipedia  the whole article

Desktop: results on the left, the reader on the right.
Phone:   results, then the reader full-screen with a back button.

Search runs on a background thread, 250 ms after you stop typing or straight
away on Enter. "Ask about this" hands the subject to the chat tab.
"""

import html
from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QTextBrowser, QSplitter, QStackedWidget,
    QFrame,
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QUrl

from core.app.platform_info import PHONE_LAYOUT
from core.library import wiki_lookup
from ui import icons, theme


def plain(text: str) -> str:
    """A snippet as plain words: no markdown marks (##, **, links, list dashes)."""
    import re
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text or "")   # [words](link) → words
    text = re.sub(r"(^|\s)#{1,6}\s+", r"\1", text)                  # heading marks
    text = re.sub(r"(\*\*|__|`)", "", text)                          # bold, code
    text = re.sub(r"(^|\s)[*_](\S)", r"\1\2", text)                   # *italic* opening
    text = re.sub(r"(\S)[*_](\s|$)", r"\1\2", text)                   # …and closing
    text = re.sub(r"(^|\s)[-•]\s+", r"\1", text)                     # list dashes
    text = re.sub(r"\|?\s*:?-{3,}:?\s*", " ", text)                    # table rules |---|
    text = re.sub(r"\s*\|\s*", " · ", text)                           # table cells
    words = " ".join(text.split())
    words = re.sub(r"(· )+", "· ", words).strip(" ·")
    return words if len(words) <= 220 else words[:220].rsplit(" ", 1)[0] + "…"


def _muted(words: str) -> str:
    """A grey line in the reader, in the current theme's colour."""
    return f"<p style='color:{theme.color('text_muted')}'>{words}</p>"


class _SearchWorker(QThread):
    group = Signal(int, str, list)   # request number, "book"/"note"/"wikipedia", its results
    done = Signal(int, dict)         # request number, everything (+ "_ms" timings)

    def __init__(self, number: int, query: str, knowledge):
        super().__init__()
        self.number, self.query, self.knowledge = number, query, knowledge

    def run(self):
        from core.library.search_all import search_everything
        try:
            results = search_everything(self.query, self.knowledge,
                                        on_group=lambda k, r: self.group.emit(self.number, k, r))
        except Exception:
            results = {}
        self.done.emit(self.number, results)


GROUPS = [("book", "In your books"), ("note", "Your notes"), ("wikipedia", "Wikipedia")]


class _ResultRow(QWidget):
    """Title, where it's from, then the matching words."""

    def __init__(self, title: str, snippet: str, where: str = ""):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("wikiResultTitle")
        layout.addWidget(t)
        if where:
            w = QLabel(where)
            w.setObjectName("wikiResultWhere")
            layout.addWidget(w)
        s = QLabel(plain(snippet))
        s.setObjectName("wikiResultSnippet")
        s.setWordWrap(True)
        layout.addWidget(s)


class _GroupHeader(QLabel):
    def __init__(self, text: str):
        super().__init__(text)
        self.setObjectName("wikiGroup")


class WikiSearchWidget(QWidget):
    ask_about = Signal(str)       # a subject → ask the chat tab about it
    ask_in = Signal(str, str)     # (book folder, subject) → ask the section that reads that folder
    read_book = Signal(str, str, str, str, int)   # file, title, folder, source key, page → the reader

    def __init__(self, knowledge=None, parent=None):
        super().__init__(parent)
        self.setObjectName("wikiPanel")
        self.knowledge = knowledge
        self._request = 0
        self._workers = []
        self._waiting = None          # (request number, query) to run when the current search ends
        self._shown = {}
        self._current_title = ""
        self._current_file = ""
        self._current_domain = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 4, 32, 24)        # (the page's margins — ui/page_frame)
        outer.setSpacing(8)

        # Step 1: search box
        row = QHBoxLayout()
        self._box = QLineEdit()
        self._box.setObjectName("wikiSearch")
        self._box.setPlaceholderText("Search your books, notes and Wikipedia")
        self._box.setClearButtonEnabled(True)
        theme.fix_height(self._box, "search")
        self._box.addAction(icons.icon("search", "text_faint"), QLineEdit.LeadingPosition)
        self._box.returnPressed.connect(self._search_now)
        self._box.textChanged.connect(lambda _: self._debounce.start())
        row.addWidget(self._box, 1)
        self._count = QLabel("")
        self._count.setObjectName("infoLabel")
        row.addWidget(self._count)
        outer.addLayout(row)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self._search_now)

        # Step 2: results list
        self._list = QListWidget()
        self._list.setObjectName("wikiResults")
        # Rows wrap to the list's width (they ran off its right edge)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setResizeMode(QListWidget.Adjust)
        self._list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self._list.viewport().installEventFilter(self)
        self._list.itemClicked.connect(self._open_item)
        self._list.itemActivated.connect(self._open_item)

        # Step 3: reader
        reader = QFrame()
        reader.setObjectName("wikiReader")
        rl = QVBoxLayout(reader)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        bar = QHBoxLayout()
        if PHONE_LAYOUT:
            back = QPushButton("Results")
            back.setObjectName("quietBtn")
            icons.put(back, "chevron-left")
            theme.fix_height(back, "action")
            back.clicked.connect(lambda: self._stack.setCurrentIndex(0))
            bar.addWidget(back)
        bar.addStretch()
        self._open_book = QPushButton("Read the book")
        self._open_book.setObjectName("navBtn")
        icons.put(self._open_book, "book-open")
        theme.fix_height(self._open_book, "action")
        self._open_book.hide()
        self._open_book.clicked.connect(lambda: self.read_book.emit(*self._current_book))
        bar.addWidget(self._open_book)
        self._ask = QPushButton("Ask about this")
        self._ask.setObjectName("primaryBtn")
        icons.put(self._ask, "message-circle", "on_accent")
        theme.fix_height(self._ask, "action")
        self._ask.setEnabled(False)
        self._ask.clicked.connect(self._on_ask)
        bar.addWidget(self._ask)
        rl.addLayout(bar)
        self._text = QTextBrowser()
        self._text.setObjectName("wikiText")
        self._text.setOpenExternalLinks(False)
        rl.addWidget(self._text, 1)

        if PHONE_LAYOUT:
            self._stack = QStackedWidget()
            self._stack.addWidget(self._list)
            self._stack.addWidget(reader)
            outer.addWidget(self._stack, 1)
        else:
            split = QSplitter(Qt.Horizontal)
            split.addWidget(self._list)
            split.addWidget(reader)
            split.setSizes([340, 760])
            split.setStretchFactor(1, 1)
            outer.addWidget(split, 1)

        self._show_start()
        # Dark ↔ light: the reader's grey lines are written into its HTML, so draw it again
        self._redraw = self._show_start
        # (a method of this widget: Qt drops the connection when the widget goes —
        # a lambda kept calling into a deleted one)
        theme.state.changed.connect(self._theme_changed)

    def _theme_changed(self):
        self._redraw()

    # ── States ─────────────────────────────────────────────────────────────

    def _show_start(self):
        n = wiki_lookup.article_count()
        self._count.setText(f"{n:,} articles" if n else "")
        self._redraw = self._show_start
        intro = _muted("Type anything above — a plant, a tool, a name. "
                       "Your books, your notes and Wikipedia are all searched; each result says "
                       "where it's from. Click one to read it here.")
        if n and wiki_lookup.full_text_ready():
            self._text.setHtml(intro)
        elif n:
            self._text.setHtml(
                intro + _muted("Wikipedia: titles only for now. To search "
                               "inside every article, build its index (a few minutes):") +
                "<pre>python tools/ingest.py --wiki-index</pre>")
        else:
            self._text.setHtml(
                intro + "<p><b>Wikipedia isn't set up yet</b> — only your books and notes "
                "are searched.</p>"
                + _muted("The smaller Simple English one (about 360 MB):") +
                "<pre>python tools/ingest.py --download-wikipedia --extract-only</pre>"
                + _muted("Or the 1 million most-linked English articles "
                         "(downloads about 27 GB once; the result is about 15 GB, "
                         "and building it needs about 45 GB free):") +
                "<pre>python tools/ingest.py --download-wikipedia-full</pre>")

    def focus_search(self):
        self._box.setFocus()

    # ── Search ─────────────────────────────────────────────────────────────

    def _search_now(self):
        self._debounce.stop()
        q = self._box.text().strip()
        if not q:
            self._list.clear()
            self._show_start()
            return
        self._request += 1
        self._count.setText("Searching…")
        self._shown = {}
        # One search at a time. Each pause in typing used to start another
        # one beside those still running — they all fought over the disk and
        # the newest finished last. Now a newer query waits for the running
        # one, and any typed in between are skipped.
        if any(w.isRunning() for w in self._workers):
            self._waiting = (self._request, q)
            return
        self._start_search(self._request, q)

    def _start_search(self, number: int, q: str):
        self._waiting = None
        w = _SearchWorker(number, q, self.knowledge)
        w.group.connect(self._on_group)
        w.done.connect(self._on_results)
        w.finished.connect(lambda w=w: self._search_finished(w))
        self._workers.append(w)
        w.start()

    def _search_finished(self, w):
        if w in self._workers:
            self._workers.remove(w)
        waiting = getattr(self, "_waiting", None)
        if waiting:
            self._start_search(*waiting)

    def _on_group(self, number: int, kind: str, results: list):
        """One group is ready: show what's in so far (books, notes, Wikipedia in that order)."""
        if number != self._request:
            return
        self._shown = dict(getattr(self, "_shown", {}), **{kind: results})
        self._draw_results(self._shown, final=False)

    def _on_results(self, number: int, results: dict):
        if number != self._request:
            return                    # an older search finished late — ignore it
        self._last_ms = results.get("_ms", {})
        self._draw_results(results, final=True)

    def _draw_results(self, results: dict, final: bool):
        self._list.clear()
        total = 0
        for kind, heading in GROUPS:
            group = results.get(kind) or []
            if not group:
                continue
            # Step 1: a heading row (not clickable)
            head = QListWidgetItem()
            head.setFlags(Qt.NoItemFlags)
            label = _GroupHeader(f"{heading} · {len(group)}")
            head.setSizeHint(label.sizeHint())
            self._list.addItem(head)
            self._list.setItemWidget(head, label)
            # Step 2: its results, each with where it's from
            for r in group:
                item = QListWidgetItem()
                item.setData(Qt.UserRole, r)
                where = r.get("where", "") if kind != "wikipedia" else ""
                row = _ResultRow(r["title"], r.get("snippet", ""), where)
                self._list.addItem(item)
                self._list.setItemWidget(item, row)
                total += 1
        if final:
            self._count.setText(f"{total} found" if total else "Nothing found")
            ms = results.get("_ms", {})
            self._count.setToolTip(" · ".join(f"{k} {v} ms" for k, v in ms.items()))
        else:
            self._count.setText("Searching…")
        self._fit_rows()

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if obj is self._list.viewport() and event.type() == QEvent.Resize:
            self._fit_rows()
        return False

    def _fit_rows(self):
        """Each row as tall as its words need at the list's current width."""
        from PySide6.QtCore import QSize
        width = self._list.viewport().width()
        for i in range(self._list.count()):
            item = self._list.item(i)
            row = self._list.itemWidget(item)
            if row is not None:
                lay = row.layout()
                h = lay.totalHeightForWidth(width) if lay and lay.hasHeightForWidth() else row.sizeHint().height()
                item.setSizeHint(QSize(width, h))

    # ── Read ───────────────────────────────────────────────────────────────

    def _open_item(self, item: QListWidgetItem):
        r = item.data(Qt.UserRole)
        if not isinstance(r, dict):
            return                    # a heading
        if PHONE_LAYOUT:              # first, so the page picture fits the real width
            self._stack.setCurrentIndex(1)
        if r.get("kind") == "wikipedia":
            self._show_article(Path(r["path"]))
        else:
            self._show_passage(r)

    def _show_article(self, path: Path):
        text = wiki_lookup.read_article(path)
        lines = text.splitlines()
        title = lines[0][2:].strip() if lines and lines[0].startswith("# ") else path.stem.replace("_", " ")
        body = "\n".join(lines[1:]) if lines and lines[0].startswith("# ") else text
        paras = [p.strip() for p in body.split("\n\n") if p.strip()]
        self._text.setHtml(
            f"<h2>{html.escape(title)}</h2>" +
            _muted("From: Wikipedia") +
            "".join(f"<p>{html.escape(' '.join(p.split()))}</p>" for p in paras)
        )
        self._redraw = lambda: self._show_article(path)
        self._current_title = title
        self._current_file = ""
        self._current_domain = ""
        self._open_book.hide()
        self._ask.setEnabled(True)

    def _on_ask(self):
        if self._current_domain:
            self.ask_in.emit(self._current_domain, self._current_title)
        else:
            self.ask_about.emit(self._current_title)

    def _show_passage(self, r: dict):
        """A book passage (with its page as a picture) or a note."""
        parts = [f"<h2>{html.escape(r['title'])}</h2>",
                 _muted(f"From: {html.escape(r.get('source', ''))}")]
        parts += [f"<p>{html.escape(' '.join(p.split()))}</p>"
                  for p in (r.get("content") or "").split("\n\n") if p.strip()]
        if r.get("image"):
            width = max(200, min(620, self._text.viewport().width() - 40))
            parts.append(_muted("The page:") +
                         f"<img src='{QUrl.fromLocalFile(str(Path(r['image']).resolve())).toString()}' "
                         f"width='{width}'>")
        self._text.setHtml("".join(parts))
        self._redraw = lambda: self._show_passage(r)
        self._current_title = self._box.text().strip() or r["title"]
        self._current_file = r.get("path", "")
        self._current_domain = r.get("domain", "") if r.get("kind") == "book" else ""
        # The book opens in the reader (in the app, at this page) — phone too
        self._current_book = (self._current_file, r.get("book_title") or r.get("title", ""),
                              self._current_domain, r.get("key", ""), int(r.get("page") or 0))
        self._open_book.setVisible(r.get("kind") == "book" and bool(self._current_file or r.get("key")))
        self._ask.setEnabled(True)
