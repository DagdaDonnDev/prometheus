"""
An app Prometheus wrote, running (core/apps.py) — in the right bar beside the
chat, or full size on the Tools page once installed.

Step 1: open(tool) starts it in the sandbox (apps.AppProcess, its own process)
Step 2: what it asks for ({"ui": …}) is built from real widgets: text, boxes to
        type in, buttons, lists, tables, a character screen for games
Step 3: clicks, keys and picks go back to it with what's typed in its boxes;
        its changes ({"set": …}) update the widgets in place
Step 4: if it crashes or stops answering, only this panel says so — Restart
        starts it again; Prometheus carries on
The head: its name, Restart, Code (what it runs), Close; Install as tool under the how-to line.
"""

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QDoubleValidator, QFontDatabase
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
                               QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget, QAbstractItemView, QHeaderView)

from core import apps
from ui import icons, theme

# Keys a game hears (Qt key → the name the app gets)
KEYS = {Qt.Key_Up: "up", Qt.Key_Down: "down", Qt.Key_Left: "left", Qt.Key_Right: "right",
        Qt.Key_Space: "space", Qt.Key_Return: "enter", Qt.Key_Enter: "enter", Qt.Key_Escape: "escape",
        Qt.Key_Backspace: "backspace", Qt.Key_Tab: "tab"}


class _Bridge(QObject):
    """From the app's reader thread to the window's thread."""
    message = Signal(object)
    ended = Signal(str)


class _Screen(QPlainTextEdit):
    """
    A game's character screen: fixed-width text; arrow keys, space, enter and letters go to
    the app. A board (app.board) also shows a cursor cell — on a raised fill, the text colour
    unchanged — and a click on a cell moves the cursor there (`clicked`).
    """
    key = Signal(str)
    clicked = Signal(int, int)

    def __init__(self, width: int, height: int, board: bool = False):
        super().__init__()
        self.board = board
        self.cell = None
        self.setObjectName("appScreen")
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setTextInteractionFlags(Qt.NoTextInteraction)
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        self.setFont(font)
        self.cols = max(4, min(width, 120))
        self.rows = max(2, min(height, 60))
        self._fit()

    def _fit(self):
        """
        Exactly cols × rows characters, measured with the font the style sheet gives it
        (the theme's font and size replace the one set above — measured before that, a
        10-row minesweeper showed 9½ rows) plus the frame, padding and document margins.
        """
        from PySide6.QtGui import QFontMetricsF
        self.ensurePolished()
        fm = QFontMetricsF(self.font())
        m = self.contentsMargins()
        doc = self.document().documentMargin()
        extra_w = m.left() + m.right() + 2 * doc + 6
        extra_h = m.top() + m.bottom() + 2 * doc + 6
        self.setFixedSize(int(fm.horizontalAdvance("M" * self.cols) + extra_w + 0.999),
                          int(fm.lineSpacing() * self.rows + extra_h + 0.999))

    def changeEvent(self, e):
        # A theme or text-size change gives it a new font: measure again
        from PySide6.QtCore import QEvent
        if e.type() in (QEvent.FontChange, QEvent.StyleChange) and hasattr(self, "rows"):
            self._fit()
        super().changeEvent(e)

    def show_lines(self, lines):
        text = "\n".join(lines) if isinstance(lines, list) else str(lines or "")
        if text != self.toPlainText():
            self.setPlainText(text)
            self._draw_cursor()

    def set_cursor(self, x: int, y: int):
        self.cell = (int(x), int(y))
        self._draw_cursor()

    def _draw_cursor(self):
        """The cursor cell on the accent fill (the character keeps the text colour)."""
        from PySide6.QtGui import QTextCursor, QTextCharFormat, QColor
        from PySide6.QtWidgets import QTextEdit
        if not self.board or self.cell is None:
            self.setExtraSelections([])
            return
        x, y = self.cell
        block = self.document().findBlockByNumber(y)
        if not block.isValid():
            self.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        cur = QTextCursor(block)
        cur.movePosition(QTextCursor.Right, QTextCursor.MoveAnchor, min(x, max(0, block.length() - 1)))
        cur.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, 1)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(theme.color("accent_fill")))
        sel.cursor, sel.format = cur, fmt
        self.setExtraSelections([sel])

    def mousePressEvent(self, e):
        if self.board:
            c = self.cursorForPosition(e.position().toPoint())
            self.setFocus()
            self.clicked.emit(c.positionInBlock(), c.blockNumber())
            e.accept()
            return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        name = KEYS.get(e.key())
        if name is None and e.text() and e.text().isprintable():
            name = e.text().lower()
        if name:
            self.key.emit(name)
            e.accept()
            return
        super().keyPressEvent(e)

    def focusNextPrevChild(self, nxt):
        return False                                 # Tab is a key for the game, not "next box"


class AppPanel(QFrame):
    closed = Signal()                                # the × (the window hides the bar)
    installed = Signal(str, bool)                    # slug, on (the Tools page lists it)

    def __init__(self, beside_chat: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("appPanel")
        self.setFocusPolicy(Qt.ClickFocus)            # keys go to the app while you're in it
        self.tool = None
        self.proc = None
        self._widgets = {}                           # id → (kind, widget)
        self._bridge = _Bridge()
        self._bridge.message.connect(self._apply)
        self._bridge.ended.connect(self._ended)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # The head
        head = QHBoxLayout()
        head.setSpacing(theme.GAP)
        self._title = QLabel("")
        self._title.setObjectName("sectionTitle")
        self._title.setMinimumWidth(40)
        mark = QLabel()
        icons.label(mark, "app-window")
        head.addWidget(mark)
        head.addWidget(self._title, 1)
        self._restart = QPushButton()
        icons.put(self._restart, "rotate-ccw", tip="Start it again")
        self._restart.clicked.connect(self.restart)
        self._code_btn = QPushButton()
        self._code_btn.setCheckable(True)
        icons.put(self._code_btn, "code-xml", tip="Show what it runs")
        self._code_btn.toggled.connect(self._show_code)
        self._install = QPushButton("Install as tool")
        icons.put(self._install, "package-plus")
        self._install.clicked.connect(self._toggle_install)
        for b in (self._restart, self._code_btn):
            theme.fix_square(b, "row")
            head.addWidget(b)
        theme.fix_height(self._install, "row")
        self._close = QPushButton()
        icons.put(self._close, "x", tip="Close the app")
        theme.fix_square(self._close, "row")
        self._close.clicked.connect(self.close_app)
        self._close.setVisible(beside_chat)
        head.addWidget(self._close)
        outer.addLayout(head)

        self._how = QLabel("")
        self._how.setObjectName("hint")
        self._how.setWordWrap(True)
        outer.addWidget(self._how)
        # Install on a row of its own (in the head it was cut to "Install as" at the bar's width)
        row = QHBoxLayout()
        row.addWidget(self._install)
        row.addStretch()
        outer.addLayout(row)

        # Its screen
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._holder = QWidget()
        self._body = QVBoxLayout(self._holder)
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(8)
        self._body.addStretch(1)
        scroll.setWidget(self._holder)
        outer.addWidget(scroll, 1)

        self._code = QPlainTextEdit()
        self._code.setReadOnly(True)
        self._code.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self._code.hide()
        outer.addWidget(self._code, 1)

        self._message = QLabel("")
        self._message.setObjectName("infoLabel")
        self._message.setWordWrap(True)
        self._message.hide()
        outer.addWidget(self._message)
        self._error = QLabel("")
        self._error.setObjectName("checkNote")           # warning bar, words in the text colour
        self._error.setWordWrap(True)
        self._error.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._error.hide()
        outer.addWidget(self._error)

    # ── Step 1 ─────────────────────────────────────────────────────────────

    def has_app(self) -> bool:
        return self.tool is not None

    def open(self, tool: "apps.Tool"):
        self.stop()
        self.tool = tool
        self._title.setText(tool.title)
        self._title.setToolTip(tool.asked or tool.title)
        self._how.setText(tool.how)
        self._how.setVisible(bool(tool.how))
        self._code.setPlainText(tool.code())
        self._failed = ""                            # an error while running → no Install until fixed
        self._show_install()
        self._start()

    def _start(self):
        self._clear()
        self._error.hide()
        self._message.hide()
        self.proc = apps.AppProcess(self.tool, self._bridge.message.emit, self._bridge.ended.emit)
        self.proc.start()

    def restart(self):
        if self.tool is not None:
            self.stop()
            self._start()

    def stop(self):
        if self.proc is not None:
            p, self.proc = self.proc, None
            p.stop()

    def close_app(self):
        self.stop()
        self.tool = None
        self._clear()
        self.closed.emit()

    # ── Steps 2-3 ──────────────────────────────────────────────────────────

    def _clear(self):
        while self._body.count() > 1:
            item = self._body.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._widgets = {}

    def _values(self) -> dict:
        """What's typed in its boxes, by id."""
        out = {}
        for id_, (kind, w) in self._widgets.items():
            if kind in ("input", "number"):
                out[id_] = w.text()
        return out

    def _send(self, event: str, extra: dict = None):
        if self.proc is not None:
            values = self._values()
            values.update(extra or {})
            self.proc.send(event, values)

    def _apply(self, msg: dict):
        if self.proc is None:
            return
        if "ui" in msg:
            self._build(msg["ui"])
        for id_, value in (msg.get("set") or {}).items():
            self._set(id_, value)
        for id_, (x, y) in (msg.get("cursor") or {}).items():
            if id_ in self._widgets and self._widgets[id_][0] == "screen":
                self._widgets[id_][1].set_cursor(x, y)
        if msg.get("message"):
            self._message.setText(str(msg["message"]))
            self._message.show()
        if msg.get("error"):
            self._error.setText(("It stopped while " if msg.get("fatal") else "Something went wrong ")
                                + str(msg["error"])[:600])
            self._error.show()
            self._mark_failed("it had an error while running")

    def _build(self, widgets):
        self._clear()
        at = 0
        screen = None
        for spec in widgets:
            kind, id_ = spec.get("kind"), spec.get("id")
            w = None
            if kind == "label":
                w = QLabel()
                w.setWordWrap(True)
            elif kind in ("input", "number"):
                box = QWidget()
                lay = QVBoxLayout(box)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setSpacing(2)
                if spec.get("label"):
                    lay.addWidget(QLabel(str(spec["label"])))
                edit = QLineEdit()
                if kind == "number":
                    edit.setValidator(QDoubleValidator())
                theme.fix_height(edit, "row")
                edit.returnPressed.connect(lambda i=id_: self._send("enter", {"field": i}))
                lay.addWidget(edit)
                self._body.insertWidget(at, box)
                at += 1
                self._widgets[id_] = (kind, edit)
                self._set(id_, spec.get("value"))
                continue
            elif kind == "button":
                w = QPushButton(str(spec.get("text", id_)))
                theme.fix_height(w, "row")
                w.setFocusPolicy(Qt.NoFocus)          # pressing it leaves the keys with the game
                w.clicked.connect(lambda _=False, i=id_: self._send(i))
            elif kind == "list":
                w = QListWidget()
                w.setMinimumHeight(120)
                w.itemClicked.connect(lambda item, i=id_, lw=w: self._send("select", {"id": i, "index": lw.row(item)}))
            elif kind == "table":
                headers = [str(h) for h in spec.get("headers", [])]
                w = QTableWidget(0, len(headers))
                w.setHorizontalHeaderLabels(headers)
                w.setEditTriggers(QAbstractItemView.NoEditTriggers)
                w.setSelectionBehavior(QAbstractItemView.SelectRows)
                w.verticalHeader().setVisible(False)
                w.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
                w.setMinimumHeight(140)
                w.cellClicked.connect(lambda r, c, i=id_: self._send("select", {"id": i, "index": r}))
            elif kind == "text":
                w = QPlainTextEdit()
                w.setReadOnly(True)
                w.setMinimumHeight(80)
            elif kind == "screen":
                w = _Screen(int(spec.get("width", 30)), int(spec.get("height", 15)), bool(spec.get("cursor")))
                w.key.connect(lambda k, i=id_: self._send("key", {"key": k, "id": i}))
                w.clicked.connect(lambda x, y, i=id_: self._send("key", {"key": "click", "x": x, "y": y, "id": i}))
                screen = screen or w
            if w is None:
                continue
            self._body.insertWidget(at, w, 0, Qt.AlignHCenter if kind == "screen" else Qt.Alignment())
            at += 1
            self._widgets[id_] = (kind, w)
            self._set(id_, spec.get("value"))
        theme.fit_controls(self._holder)
        if screen is not None:
            screen.setFocus()                          # a game hears the keys straight away

    def _set(self, id_, value):
        if id_ not in self._widgets:
            return
        kind, w = self._widgets[id_]
        if kind == "label":
            w.setText(str(value if value is not None else ""))
        elif kind in ("input", "number"):
            text = "" if value is None else (f"{value:g}" if isinstance(value, float) else str(value))
            if w.text() != text and not w.hasFocus():
                w.setText(text)
        elif kind == "list":
            w.clear()
            w.addItems([str(v) for v in (value or [])])
        elif kind == "table":
            rows = value or []
            w.setRowCount(len(rows))
            for r, row in enumerate(rows):
                for c, cell in enumerate(row[:w.columnCount()]):
                    w.setItem(r, c, QTableWidgetItem(str(cell)))
        elif kind == "text":
            w.setPlainText(str(value or ""))
        elif kind == "screen":
            w.show_lines(value or [])

    # ── Keys: while you're in the app, they're the app's ──────────────────

    def keyPressEvent(self, e):
        """A key that reached the panel itself (not typed into one of its boxes) goes to the app."""
        name = KEYS.get(e.key())
        if name is None and e.text() and e.text().isprintable():
            name = e.text().lower()
        if name and self.proc is not None:
            screens = [w for k, w in self._widgets.values() if k == "screen"]
            self._send("key", {"key": name, **({"id": next(i for i, (k, w) in self._widgets.items()
                                                            if w is screens[0])} if screens else {})})
            e.accept()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        """A click anywhere in the app: its screen (or the panel) takes the keys."""
        screens = [w for k, w in self._widgets.values() if k == "screen"]
        (screens[0] if screens else self).setFocus()
        super().mousePressEvent(e)

    # ── Step 4 ─────────────────────────────────────────────────────────────

    def _ended(self, why: str):
        if not why or self.tool is None:
            return
        self.proc = None
        self._error.setText(f"The app {why}. Press restart to start it again — Prometheus is fine.")
        self._error.show()
        self._mark_failed(f"it {why.removeprefix('it ')}")

    # ── The head ───────────────────────────────────────────────────────────

    def _show_code(self, on: bool):
        self._code.setVisible(on)
        self._holder.parentWidget().parentWidget().setVisible(not on)

    def _mark_failed(self, why: str):
        """
        It didn't work here, so it won't on the Tools page either (owner, 2026-12-11: "if it
        cant work on the right bar it definitely wont work … in the tools sections"): no
        Install until a fixed version — ask for one in the chat.
        """
        if not getattr(self, "_failed", ""):
            self._failed = why
            self._show_install()

    def _show_install(self):
        on = bool(self.tool and self.tool.installed)
        failed = getattr(self, "_failed", "")
        self._install.setText("On the Tools page" if on else "Install as tool")
        icons.put(self._install, "check" if on else "package-plus")
        self._install.setEnabled(on or not failed)
        self._install.setToolTip("Take it off the Tools page" if on else
                                 (f"Not while it has problems ({failed}) — ask for a fix in the chat"
                                  if failed else "Keep it on the Tools page"))

    def _toggle_install(self):
        if self.tool is None:
            return
        on = not self.tool.installed
        if apps.install(self.tool.slug, on):
            self.tool.installed = on
            self._show_install()
            self.installed.emit(self.tool.slug, on)


class AppWriter(QThread):
    """
    Steps 1-4 of core/apps.make off the window's thread: the speaker writes it,
    the static check and a test run, then the librarian reviews it.
    """
    progress = Signal(str)
    done = Signal(object)                            # apps.Made

    def __init__(self, llm, config, asked: str, earlier: str = ""):
        super().__init__()
        self.llm, self.config, self.asked, self.earlier = llm, config, asked, earlier

    def run(self):
        from core.ai.llm import CODE_TOKENS, CODE_TOKENS_LOW
        low = getattr(self.config, "low_power_active", False)
        speaker = getattr(self.config, "speaker_model", "")
        writer = getattr(self.config, "app_model", "") or speaker      # Settings › Model › Writes apps
        # The checker: the librarian — a different model from the writer — unless
        # there's only one (then the writer checks its own work, better than nothing)
        two = getattr(self.config, "two_models", False) and not getattr(self.llm, "thrashing", False)
        checker = getattr(self.config, "librarian_model", "") if two else speaker
        if checker == writer and speaker != writer:
            checker = speaker                                       # never the writer checking itself

        def write(system, prompt):
            return self.llm.complete(system, prompt, temperature=0.2, timeout=400, model=writer,
                                     max_tokens=CODE_TOKENS_LOW if low else CODE_TOKENS)

        def check(system, prompt):
            return self.llm.complete(system, prompt, temperature=0.0, max_tokens=80, timeout=120, model=checker)
        try:
            from core.app import hardware
            inputs = hardware.inputs()                       # keyboard, mouse, touch… (the controls it uses)
        except Exception:
            inputs = None
        try:
            made = apps.make(self.asked, write, check, self.earlier, say=self.progress.emit, inputs=inputs)
        except Exception as e:
            made = apps.Made(False, problem=f"something went wrong writing it: {e}")
        self.done.emit(made)
