"""
Walkie-talkie (Chat › the radio at the bottom of the rail): texting between the person on
this computer and the one on the phone — no AI. Laid out like a terminal (owner,
2026-12-11: "look more like a terminal would with the [user_name]>"; "a spinning / - \\ |
when someone is typing"):

  Step 1: the log — one line a message, "[name]> text", typewriter letters, a day line
          ("-- Thu 11 Dec --") when the day changes; no heading over it
  Step 2: "[them]> ▀▀ " — a spinner (core/hub/spinners: loop by default, or the classic
          | / - \\, bounce, scan, wave, slide; Settings › Phone and Hub) under the log while
          the other side is typing
  Step 3: the box, starting with your own "[name]>"; Enter sends; typing tells the
          other side (`typing` signal, at most once a second)
  Step 4: their new messages type themselves out in front of you (owner: "as if its typing
          it out infront of you"): "[name]> " at once, then the words a few letters at a
          time — never longer than TYPE_MAX_MS; yours, and the history, show at once
"""

import time

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QWidget

from ui import page_frame, theme

# The typewriter letters, whatever the theme (it's a terminal)
MONO = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo", "monospace"]
from core.hub import spinners
SPIN_MS = spinners.STEP_MS   # how fast the spinner turns (12 a second)
TYPING_FOR = 4.0             # seconds "typing" lasts after the last key (or until the message comes)
CHAR_MS = 28                 # a letter every this many ms when a message types itself out…
TYPE_MAX_MS = 2500           # …but a long one never takes longer than this


def _mono() -> QFont:
    f = QFont()
    f.setFamilies(MONO)
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(theme.font_px("reading"))
    return f


def _mono_css(extra: str = "") -> str:
    # (the style sheet sets every widget's font — the typewriter letters are set here too)
    return (f"font-family: 'Cascadia Mono', 'Consolas', 'DejaVu Sans Mono', 'Menlo', monospace; "
            f"font-size: {theme.font_px('reading')}px; {extra}")


def line_for(item: dict) -> str:
    """One message as a terminal line: "[name]> text" (more lines indented under it)."""
    name = (item.get("name") or item.get("from") or "?").strip()
    prompt = f"[{name}]> "
    text = str(item.get("text", "")).replace("\r", "")
    return prompt + ("\n" + " " * len(prompt)).join(text.split("\n"))


class WalkieView(QWidget):
    send = Signal(str)
    typing = Signal()                            # you're typing (at most once a second)

    def __init__(self, me: str = "hub", my_name: str = "", parent=None):
        super().__init__(parent)
        self.me = me                             # "hub" (this computer) or "phone"
        self.my_name = (my_name or me).strip()
        self._ids = set()
        self._day = None
        self._told = 0.0
        self._them = ""                          # who's typing on the other side
        self._them_until = 0.0
        self._turn = 0
        self.spinner_style = spinners.DEFAULT
        self._pending = []                       # (prefix, body) still to type out
        self._body = ""                          # what's left of the one typing now
        self._step = 1                           # letters a tick for that one
        self._typer = QTimer(self)
        self._typer.setInterval(CHAR_MS)
        self._typer.timeout.connect(self._type_tick)
        outer = page_frame.body_layout(self)

        # Step 1: the log — a read-only terminal
        self.log = QPlainTextEdit()
        self.log.setObjectName("walkieLog")
        self.log.setReadOnly(True)
        self.log.setFrameShape(QFrame.NoFrame)
        self.log.setFont(_mono())
        self.log.setStyleSheet(_mono_css())
        self.log.setPlaceholderText("Nothing yet. What the phone sends shows up here; type below and press Enter.")
        outer.addWidget(self.log, 1)

        # Step 2: the other side typing
        self.spinner = QLabel("")
        self.spinner.setStyleSheet(_mono_css())
        self.spinner.hide()
        outer.addWidget(self.spinner)
        self._spin = QTimer(self)
        self._spin.setInterval(SPIN_MS)
        self._spin.timeout.connect(self._turn_spinner)

        # Step 3: the prompt and the box
        holder = QFrame()
        holder.setObjectName("composer")
        row = QHBoxLayout(holder)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(0)
        self.prompt = QLabel()
        self.prompt.setStyleSheet(_mono_css())
        row.addWidget(self.prompt)
        self.box = QLineEdit()
        self.box.setObjectName("walkieBox")
        self.box.setStyleSheet(_mono_css("border: none; background: transparent; padding: 0;"))
        self.box.setPlaceholderText("type and press Enter")
        self.box.returnPressed.connect(self._send)
        self.box.textEdited.connect(self._typed)
        theme.fix_height(self.box, "search")
        row.addWidget(self.box, 1)
        self.status = QLabel("")
        self.status.setObjectName("infoLabel")
        row.addWidget(self.status)
        outer.addWidget(holder)
        self.set_name(self.my_name)

    # ── You ─────────────────────────────────────────────────────────────────

    def set_name(self, name: str):
        self.my_name = (name or self.me).strip()
        self.prompt.setText(f"[{self.my_name}]> ")

    def set_status(self, words: str):
        self.status.setText(words)

    def _typed(self, _text):
        now = time.time()
        if now - self._told >= 1.0:
            self._told = now
            self.typing.emit()

    def _send(self):
        text = self.box.text().strip()
        if text:
            self.box.clear()
            self._told = 0.0
            self.send.emit(text)

    # ── Them ────────────────────────────────────────────────────────────────

    def they_are_typing(self, name: str):
        """The other side pressed a key: the spinner turns for a few seconds."""
        self._them = (name or "phone").strip()
        self._them_until = time.time() + TYPING_FOR
        self._turn_spinner()
        if not self._spin.isActive():
            self._spin.start()

    def _turn_spinner(self):
        if time.time() > self._them_until:
            self._spin.stop()
            self.spinner.hide()
            return
        self._turn += 1
        self.spinner.setText(f"[{self._them}]> {spinners.frame(self.spinner_style, self._turn)}")
        self.spinner.show()

    def show_messages(self, items, animate: bool = False):
        """All of them (opening the page) — or just new ones; each shown once. With
        `animate`, theirs type themselves out (Step 4); anything else first finishes
        whatever is still typing, so the order never changes."""
        for item in items:
            if item["id"] in self._ids:
                continue
            self._ids.add(item["id"])
            day = time.strftime("%a %d %b", time.localtime(item.get("time", time.time())))
            head = ""
            if day != self._day:
                head = f"-- {day} --\n"
                self._day = day
            line = line_for(item)
            theirs = item.get("from") != self.me
            if theirs:                                   # their message is here: they've stopped typing
                self._them_until = 0.0
                self._turn_spinner()
            prompt = line[:line.index("> ") + 2]
            if animate and theirs:
                self._pending.append((head + prompt, line[len(prompt):]))
                if not self._typer.isActive():
                    self._type_tick()
                    self._typer.start()
            else:
                self.finish_typing()
                self._append(head + line)

    def _append(self, text: str):
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.End)
        if not self.log.document().isEmpty():
            cursor.insertText("\n")
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def _add_to_end(self, text: str):
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def _type_tick(self):
        """Step 4: the next few letters (or the next message's "[name]> ")."""
        if not self._body:
            if not self._pending:
                self._typer.stop()
                return
            prompt, self._body = self._pending.pop(0)
            self._append(prompt)
            # long messages go faster, so none takes longer than TYPE_MAX_MS
            self._step = max(1, -(-len(self._body) * CHAR_MS // TYPE_MAX_MS))
            return
        piece, self._body = self._body[:self._step], self._body[self._step:]
        self._add_to_end(piece)

    def finish_typing(self):
        """Whatever is still typing out, written in full now."""
        self._typer.stop()
        if self._body:
            self._add_to_end(self._body)
            self._body = ""
        while self._pending:
            prompt, body = self._pending.pop(0)
            self._append(prompt + body)

    def typing_out(self) -> bool:
        return bool(self._body or self._pending)

    def text(self) -> str:
        return self.log.toPlainText()
