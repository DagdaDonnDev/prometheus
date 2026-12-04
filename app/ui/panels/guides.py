"""
Step-by-step guides — no AI needed (core/app/guides.py has the words).

Step 1: GuideList — a tile per guide, the medical ones first, red icons
Step 2: GuideView — one step at a time, big words; Previous / Next (also the
        arrow keys and Space); Esc goes back to the list
Step 3: what a step carries:
          timer      a countdown (Start / Pause / Again); beeps at the end;
                     `repeat` starts it again by itself
          beat       a metronome with a count to 30 for CPR pushes
          note_time  "Note the time now" → "On at 14:32 · 12 min ago"
          guide      a button to the guide it leads to
Step 4: the last step offers "Ask the AI about this" (when it's running)
"""

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from core.app import guides
from ui import icons, theme

ASK = {"cpr": ("Someone is not breathing. Walk me through CPR.", "medical"),
       "bleeding": ("Someone is bleeding badly. What do I do right now?", "medical"),
       "choking": ("Someone is choking. What do I do?", "medical"),
       "burns": ("How do I treat a burn?", "medical"),
       "cold": ("How do I treat hypothermia?", "medical"),
       "shock": ("How do I treat someone in shock?", "medical"),
       "recovery": ("How do I care for someone unconscious but breathing?", "medical"),
       "water": ("How do I make water safe to drink?", "survival"),
       "fire": ("How do I start a fire with what's around me?", "survival"),
       "shelter": ("How do I build an emergency shelter?", "survival")}


def _big(label: QLabel, times: float):
    """Big bold words (the style sheet sets every label's size, so set it there too)."""
    px = int(theme.font_px("heading") * times)
    label.setStyleSheet(f"font-size: {px}px; font-weight: 700;")


class GuideList(QWidget):
    """Step 1: a tile per guide."""
    picked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(theme.GAP)
        self.buttons = {}
        for i, g in enumerate(guides.GUIDES):
            b = QToolButton()
            b.setObjectName("quickBtn")
            b.setText(g["title"])
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            theme.fix_height(b, "foot")
            icons.put(b, g["icon"], "danger" if g["medical"] else "text_muted", kind="toolbar")
            b.clicked.connect(lambda _=False, k=g["key"]: self.picked.emit(k))
            row, col = divmod(i, 2)
            grid.addWidget(b, row, col)
            self.buttons[g["key"]] = b


class _Timer(QWidget):
    """A countdown: big minutes:seconds, Start / Pause, Again."""

    def __init__(self, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(theme.GAP)
        self.clock = QLabel()
        _big(self.clock, 1.8)
        h.addWidget(self.clock)
        self.go = QPushButton("Start")
        self.go.setObjectName("primaryBtn")
        icons.put(self.go, "clock", "on_accent")
        theme.fix_height(self.go, "action")
        self.go.clicked.connect(self.toggle)
        h.addWidget(self.go)
        self.again = QPushButton("Again")
        icons.put(self.again, "rotate-ccw")
        theme.fix_height(self.again, "action")
        self.again.clicked.connect(self.reset)
        h.addWidget(self.again)
        h.addStretch()
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._step)
        self.total, self.left, self.repeat = 0, 0, False

    def set(self, seconds: int, repeat: bool = False):
        self._tick.stop()
        self.total, self.left, self.repeat = seconds, seconds, repeat
        self._show()

    def toggle(self):
        if self._tick.isActive():
            self._tick.stop()
        else:
            if self.left <= 0:
                self.left = self.total
            self._tick.start()
        self._show()

    def reset(self):
        self._tick.stop()
        self.left = self.total
        self._show()

    def stop(self):
        self._tick.stop()

    def _step(self):
        self.left -= 1
        if self.left <= 0:
            for _ in range(3):
                QApplication.beep()
            if self.repeat:
                self.left = self.total          # check again — and again
            else:
                self._tick.stop()
        self._show()

    def _show(self):
        running = self._tick.isActive()
        self.clock.setText(guides.fmt_time(self.left) if self.left > 0 or running else "Time's up")
        self.go.setText("Pause" if running else ("Start" if self.left == self.total else "Carry on"))


class _Beat(QWidget):
    """CPR pushes: a count to 30 on a beat, then '2 breaths'."""

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.GAP)
        row = QHBoxLayout()
        self.count = QLabel()
        _big(self.count, 2.2)
        self.count.setMinimumWidth(180)
        row.addWidget(self.count)
        self.pulse = QLabel()                      # a bar that flashes on each push
        self.pulse.setFixedSize(16, 56)
        row.addWidget(self.pulse)
        self.go = QPushButton("Start the beat")
        self.go.setObjectName("primaryBtn")
        icons.put(self.go, "heart-pulse", "on_accent")
        theme.fix_height(self.go, "action")
        self.go.clicked.connect(self.toggle)
        row.addWidget(self.go)
        row.addStretch()
        v.addLayout(row)
        self.sound = QCheckBox("Beep with each push")
        v.addWidget(self.sound)
        self._tick = QTimer(self)
        self._tick.setTimerType(Qt.PreciseTimer)
        self._tick.timeout.connect(self._step)
        self._flash = QTimer(self)
        self._flash.setSingleShot(True)
        self._flash.timeout.connect(lambda: self._paint(False))
        self.n, self.breaths = 0, 0
        self.set(110)

    def set(self, per_minute: int):
        self._tick.stop()
        self._tick.setInterval(int(60000 / per_minute))
        self.n, self.breaths = 0, 0
        self.count.setText("30 pushes")
        self.go.setText("Start the beat")
        self._paint(False)

    def toggle(self):
        if self._tick.isActive():
            self._tick.stop()
            self.go.setText("Start the beat")
        else:
            self._tick.start()
            self.go.setText("Stop")

    def stop(self):
        self._tick.stop()

    def _step(self):
        if self.breaths:                          # ~2 breaths take about 5 s: hold the count
            self.breaths -= 1
            if not self.breaths:
                self.n = 0
            return
        self.n += 1
        self.count.setText(str(self.n))
        self._paint(True)
        if self.sound.isChecked():
            QApplication.beep()
        if self.n >= 30:
            self.count.setText("2 breaths")
            self.breaths = max(1, int(5000 / self._tick.interval()))

    def _paint(self, on: bool):
        self.pulse.setStyleSheet(f"background: {theme.color('accent' if on else 'raised')}; border-radius: 4px;")
        if on:
            self._flash.start(min(180, self._tick.interval() // 2))


class GuideView(QWidget):
    """Step 2: one step at a time."""
    back = Signal()
    ask = Signal(str, str)                      # question, section id
    open_guide = Signal(str)

    def __init__(self, ai_ready=lambda: True, parent=None):
        super().__init__(parent)
        self._ai_ready = ai_ready
        self.guide, self.i = None, 0
        self._noted = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        top = QHBoxLayout()
        self._back = QPushButton("All guides")
        icons.put(self._back, "arrow-left")
        theme.fix_height(self._back, "action")
        self._back.clicked.connect(self._leave)
        top.addWidget(self._back)
        top.addStretch()
        self._where = QLabel()
        self._where.setObjectName("infoLabel")
        top.addWidget(self._where)
        v.addLayout(top)
        self._title = icons.heading("", "heart-pulse", "heading")
        v.addWidget(self._title)
        self._text = QLabel()
        self._text.setWordWrap(True)
        _big(self._text, 1.25)
        v.addWidget(self._text)
        self._detail = QLabel()
        self._detail.setWordWrap(True)
        self._detail.setStyleSheet(f"font-size: {theme.font_px('reading') + 1}px;")
        self._detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self._detail)
        self.timer = _Timer()
        v.addWidget(self.timer)
        self.beat = _Beat()
        v.addWidget(self.beat)
        note_row = QHBoxLayout()
        note_row.setContentsMargins(0, 0, 0, 0)
        self._note_btn = QPushButton("Note the time now")
        icons.put(self._note_btn, "clock")
        theme.fix_height(self._note_btn, "action")
        self._note_btn.clicked.connect(self._note_time)
        note_row.addWidget(self._note_btn)
        self._noted_label = QLabel()
        _big(self._noted_label, 0.9)
        note_row.addWidget(self._noted_label)
        note_row.addStretch()
        self._note_box = QWidget()
        self._note_box.setLayout(note_row)
        v.addWidget(self._note_box)
        self._link = QPushButton()
        icons.put(self._link, "arrow-right")
        theme.fix_height(self._link, "action")
        self._link.clicked.connect(lambda: self.open_guide.emit(self.step.get("guide", "")))
        v.addWidget(self._link, 0, Qt.AlignLeft)
        self._ask = QPushButton("Ask the AI about this")
        icons.put(self._ask, "message-circle")
        theme.fix_height(self._ask, "action")
        self._ask.clicked.connect(lambda: self.ask.emit(*ASK.get(self.guide["key"], (self.guide["title"], "survival"))))
        v.addWidget(self._ask, 0, Qt.AlignLeft)
        v.addStretch()
        nav = QHBoxLayout()
        self._prev = QPushButton("Previous")
        icons.put(self._prev, "chevron-left")
        theme.fix_height(self._prev, "foot")
        self._prev.clicked.connect(lambda: self.show_step(self.i - 1))
        nav.addWidget(self._prev, 1)
        self._next = QPushButton("Next")
        self._next.setObjectName("primaryBtn")
        icons.put(self._next, "chevron-right", "on_accent")
        theme.fix_height(self._next, "foot")
        self._next.clicked.connect(self._forward)
        nav.addWidget(self._next, 2)
        v.addLayout(nav)
        self._clock = QTimer(self)                 # keeps "12 min ago" current
        self._clock.setInterval(20000)
        self._clock.timeout.connect(self._show_noted)
        self.setFocusPolicy(Qt.StrongFocus)

    @property
    def step(self):
        return self.guide["steps"][self.i]

    def open(self, key: str):
        self.guide = guides.BY_KEY[key]
        self._noted = None
        self._title.text_label.setText(self.guide["title"])
        icons.label(self._title.layout().itemAt(0).widget(), self.guide["icon"],
                    "danger" if self.guide["medical"] else "text_muted", "button")
        self.show_step(0)
        self.setFocus()

    def show_step(self, i: int):
        if self.guide is None or not 0 <= i < len(self.guide["steps"]):
            return
        self.i = i
        s = self.step
        n = len(self.guide["steps"])
        self._where.setText(f"Step {i + 1} of {n}")
        self._text.setText(s["text"])
        self._detail.setText(s.get("detail", ""))
        self._detail.setVisible(bool(s.get("detail")))
        self.timer.setVisible(bool(s.get("timer")))
        if s.get("timer"):
            self.timer.set(s["timer"], s.get("repeat", False))
        else:
            self.timer.stop()
        self.beat.setVisible(bool(s.get("beat")))
        if s.get("beat"):
            self.beat.set(s["beat"])
        else:
            self.beat.stop()
        self._note_box.setVisible(bool(s.get("note_time")))
        self._show_noted()
        link = guides.BY_KEY.get(s.get("guide", ""))
        self._link.setVisible(bool(link))
        if link:
            self._link.setText(f"Go to: {link['title']}")
        self._ask.setVisible(i == n - 1 and self._ai_ready())
        self._prev.setEnabled(i > 0)
        self._next.setText("Next" if i < n - 1 else "Done")

    def _forward(self):
        if self.i < len(self.guide["steps"]) - 1:
            self.show_step(self.i + 1)
        else:
            self._leave()

    def _leave(self):
        self.timer.stop()
        self.beat.stop()
        self.back.emit()

    def _note_time(self):
        self._noted = time.time()
        self._show_noted()
        self._clock.start()

    def _show_noted(self):
        if self._noted is None:
            self._noted_label.setText("")
            return
        mins = int((time.time() - self._noted) // 60)
        self._noted_label.setText(f"On at {time.strftime('%H:%M', time.localtime(self._noted))}"
                                  + (f" · {mins} min ago" if mins else ""))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Right, Qt.Key_Space, Qt.Key_PageDown):
            self._forward()
        elif e.key() in (Qt.Key_Left, Qt.Key_PageUp):
            self.show_step(self.i - 1)
        elif e.key() == Qt.Key_Escape:
            self._leave()
        else:
            super().keyPressEvent(e)


class GuidesPanel(QStackedWidget):
    """The list and one guide, in one place (Quick help holds it)."""
    ask = Signal(str, str)

    def __init__(self, ai_ready=lambda: True, parent=None):
        super().__init__(parent)
        self.list = GuideList()
        self.view = GuideView(ai_ready)
        self.addWidget(self.list)
        self.addWidget(self.view)
        self.list.picked.connect(self.open)
        self.view.back.connect(lambda: self.setCurrentWidget(self.list))
        self.view.open_guide.connect(self.open)
        self.view.ask.connect(self.ask)

    def open(self, key: str):
        if key in guides.BY_KEY:
            self.view.open(key)
            self.setCurrentWidget(self.view)
