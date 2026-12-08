"""
You › Journal (roadmap item 5): write down what happened — or hold the mic and
say it; Whisper writes it into the box to fix before saving.

Step 1: the box, with the day, place and today's weather filled in (all editable)
Step 2: Save entry → core/you/journal.Journal (memory/journal.sqlite)
Step 3: the timeline below — Today / Yesterday / This week / Earlier, a search box,
        and per entry: Read aloud (the voice), Edit, Delete
"""

from datetime import date

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from core.you.journal import Journal, group
from ui import icons, theme


class _Heard(QObject):
    """What Whisper heard, from its thread back to the page."""
    text = Signal(str)


class JournalPage(QWidget):
    changed = Signal()

    def __init__(self, stt=None, tts=None, day=lambda: 0, place=lambda: "", where=lambda: None,
                 weather=lambda: "", journal: Journal = None, parent=None):
        super().__init__(parent)
        self.journal = journal or Journal()
        self.stt, self.tts = stt, tts
        self._day, self._place, self._where, self._weather = day, place, where, weather
        self._heard = _Heard()
        self._heard.text.connect(self._insert_heard)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(icons.heading("Journal", "notebook-pen", "heading"))
        top.addStretch()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search the journal")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(320)
        self._search.textChanged.connect(lambda *_: self._later.start())
        top.addWidget(self._search)
        outer.addLayout(top)
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(250)
        self._later.timeout.connect(self._fill)

        # Step 1: the box
        box = QFrame()
        box.setObjectName("card")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(14, 12, 14, 12)
        bv.setSpacing(8)
        self._text = QPlainTextEdit()
        self._text.setPlaceholderText("What happened today? Type, or hold the mic and talk.")
        self._text.setFixedHeight(110)
        bv.addWidget(self._text)
        meta = QHBoxLayout()
        meta.setSpacing(8)
        self._day_label = QLabel("")
        self._day_label.setObjectName("infoValue")
        meta.addWidget(self._day_label)
        self._place_box = QLineEdit()
        self._place_box.setPlaceholderText("Where (optional)")
        meta.addWidget(self._place_box, 2)
        self._weather_box = QLineEdit()
        self._weather_box.setPlaceholderText("Weather (optional)")
        meta.addWidget(self._weather_box, 2)
        self._mic = QPushButton()
        self._mic.setObjectName("voiceBtn")
        theme.fix_square(self._mic, "action")
        icons.put(self._mic, "mic", kind="toolbar", tip="Hold to talk — let go and it's written in the box")
        self._mic.pressed.connect(self._talk)
        self._mic.released.connect(self._stop_talking)
        meta.addWidget(self._mic)
        self._save = QPushButton("Save entry")
        self._save.setObjectName("primaryBtn")
        icons.put(self._save, "notebook-pen", "on_accent")
        theme.fix_height(self._save, "action")
        self._save.clicked.connect(self._add)
        meta.addWidget(self._save)
        bv.addLayout(meta)
        self._status = QLabel("")
        self._status.setObjectName("infoValue")
        self._status.hide()
        bv.addWidget(self._status)
        outer.addWidget(box)

        # Step 3: the timeline
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._list = QWidget()
        self._lv = QVBoxLayout(self._list)
        self._lv.setContentsMargins(0, 0, 0, 0)
        self._lv.setSpacing(8)
        self._scroll.setWidget(self._list)
        outer.addWidget(self._scroll, 1)
        theme.fit_controls(self)
        self.refresh()

    # ── Showing ─────────────────────────────────────────────────────────────

    def refresh(self):
        """Fresh day / place / weather for the next entry, and the timeline."""
        day = self._day() or 0
        self._day_label.setText(f"Day {day}" if day else "")
        if not self._place_box.text():
            self._place_box.setText(self._place() or "")
        if not self._weather_box.text():
            self._weather_box.setText(self._weather() or "")
        voice = self.stt is not None and getattr(self.stt, "available", False)
        self._mic.setEnabled(voice)
        if not voice:
            self._mic.setToolTip("Speech to text isn't ready (Settings › Updates › This copy › Voice)")
        self._fill()

    def _fill(self):
        while self._lv.count():
            item = self._lv.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        query = self._search.text().strip()
        entries = self.journal.all(query)
        if not entries:
            empty = QLabel("Nothing found." if query else
                           "Nothing written yet. What you write stays on this device — Prometheus can look "
                           "back through it when you ask (\"when did we last find water?\").")
            empty.setObjectName("infoValue")
            empty.setWordWrap(True)
            self._lv.addWidget(empty)
        for heading, items in group(entries, date.today()):
            h = QLabel(heading)
            h.setObjectName("groupHeading")
            self._lv.addWidget(h)
            for e in items:
                self._lv.addWidget(self._entry_card(e))
        self._lv.addStretch()

    def _entry_card(self, e):
        card = QFrame()
        card.setObjectName("card")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(6)
        meta = QLabel(e.meta())
        meta.setObjectName("infoValue")
        v.addWidget(meta)
        text = QLabel(e.text)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(text)
        row = QHBoxLayout()
        row.addStretch()
        for label, icon, act in (("Read aloud", "volume-2", lambda: self._read(e.text)),
                                 ("Edit", "pencil", lambda: self._edit(card, e)),
                                 ("Delete", "trash-2", lambda: self._delete(e))):
            b = QPushButton(label)
            b.setObjectName("quietBtn")
            icons.put(b, icon)
            theme.fix_height(b, "row")
            b.clicked.connect(act)
            if label == "Read aloud" and not (self.tts and getattr(self.tts, "available", False)):
                b.setEnabled(False)
                b.setToolTip("The voice isn't set up on this computer")
            row.addWidget(b)
        v.addLayout(row)
        return card

    # ── Writing ─────────────────────────────────────────────────────────────

    def _add(self):
        text = self._text.toPlainText().strip()
        if not text:
            self._say("Write (or say) something first.")
            return
        self.journal.add(text, day=self._day() or 0, place=self._place_box.text().strip(),
                         weather=self._weather_box.text().strip(), where=self._where())
        self._text.clear()
        self._say("Saved.")
        self._fill()
        self.changed.emit()

    def _edit(self, card, e):
        """The entry's words become a box with Save / Cancel."""
        box = QPlainTextEdit(e.text)
        box.setFixedHeight(100)
        layout = card.layout()
        layout.insertWidget(2, box)
        row = QHBoxLayout()
        row.addStretch()
        save, cancel = QPushButton("Save"), QPushButton("Cancel")
        for b in (cancel, save):
            theme.fix_height(b, "row")
            row.addWidget(b)
        save.setObjectName("primaryBtn")
        layout.insertLayout(3, row)

        def done(keep: bool):
            if keep and box.toPlainText().strip():
                self.journal.update(e.id, text=box.toPlainText())
                self.changed.emit()
            self._fill()
        save.clicked.connect(lambda: done(True))
        cancel.clicked.connect(lambda: done(False))
        box.setFocus()

    def _delete(self, e):
        from ui.layout_helpers import confirm_danger
        if confirm_danger(self, "Delete entry", f"Delete the entry from {e.meta()}?", "Delete entry"):
            self.journal.delete(e.id)
            self._fill()
            self.changed.emit()

    def _read(self, text: str):
        """The voice reads the entry (the same way replies are spoken)."""
        if not self.tts:
            return
        self.tts.stop()
        self.tts.begin_reply()
        self.tts.on_token(text)
        self.tts.flush()

    # ── Talking ─────────────────────────────────────────────────────────────

    def _talk(self):
        if self.stt is None or getattr(self.stt, "listening", False):
            return
        if self.stt.listen(lambda heard: self._heard.text.emit(heard or ""), auto_stop=False):
            icons.put(self._mic, "mic", "on_danger", "toolbar")
            self._say("Listening — let go to write it down.")
        else:
            self._say("The microphone didn't start.")

    def _stop_talking(self):
        if self.stt is not None and getattr(self.stt, "listening", False):
            self.stt.finish_listening()
            self._say("Writing down what you said…")
        icons.put(self._mic, "mic", kind="toolbar")

    def _insert_heard(self, text: str):
        if not text.strip():
            self._say("Didn't catch that — try again a little closer to the mic.")
            return
        cur = self._text.toPlainText().rstrip()
        self._text.setPlainText((cur + " " if cur else "") + text.strip())
        self._text.moveCursor(QTextCursor.MoveOperation.End)
        self._say("Check it, then Save entry.")

    def _say(self, text: str):
        self._status.setText(text)
        self._status.setVisible(bool(text))
