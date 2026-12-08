"""
You › Rota (roadmap item 12) — only offered once there's a group (two or more
people cards). Three cards:

  Night watch   start, end and shift length; who's on; tonight's slots
  Chores        the jobs (commas between); who does what today
  Out and back  who's out, where, back by when — Back when they return.
                Late ones get a warning mark here and on You › Status.
Turns move on one place each day (the day number), so they're fair.
"""

import time
from datetime import datetime

from PySide6.QtCore import Qt, QTime, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QTimeEdit, QVBoxLayout, QWidget)

from core.you import rota as R
from core.you.people import People
from ui import icons, theme


def group_names(people: People, me: str = "") -> list:
    """Everyone on the rota: you first (by your name, else "You"), then the cards."""
    return [me or "You"] + [p.name for p in people.all() if p.name.lower() != (me or "").lower()]


class RotaPage(QWidget):
    changed = Signal()

    def __init__(self, day=lambda: 0, me=lambda: "", people: People = None, rota: R.Rota = None, parent=None):
        super().__init__(parent)
        self._day, self._me = day, me
        self.people = people or People()
        self.rota = rota or R.Rota()
        self._loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(12)
        v.addWidget(icons.heading("Rota", "calendar-days", "heading"))
        intro = QLabel("Turns move on one place each day, so nobody always gets the worst one.")
        intro.setObjectName("infoValue")
        v.addWidget(intro)

        grid = QGridLayout()
        grid.setSpacing(12)
        v.addLayout(grid)

        # Night watch
        watch = self._card("Night watch", "moon-star")
        row = QHBoxLayout()
        self._start, self._end = QTimeEdit(), QTimeEdit()
        for box in (self._start, self._end):
            box.setDisplayFormat("HH:mm")
            box.timeChanged.connect(self._save_watch)
        self._hours = QDoubleSpinBox()
        self._hours.setRange(0.5, 6)
        self._hours.setSingleStep(0.5)
        self._hours.setSuffix(" h shifts")
        self._hours.valueChanged.connect(self._save_watch)
        for label, w in (("From", self._start), ("to", self._end), ("in", self._hours)):
            row.addWidget(QLabel(label))
            row.addWidget(w)
        row.addStretch()
        watch.layout().addLayout(row)
        self._who = QHBoxLayout()
        watch.layout().addLayout(self._who)
        self._tonight = QLabel()
        self._tonight.setTextInteractionFlags(Qt.TextSelectableByMouse)
        watch.layout().addWidget(self._tonight)
        grid.addWidget(watch, 0, 0)

        # Chores
        jobs = self._card("Chores today", "list-checks")
        self._jobs = QLineEdit()
        self._jobs.setPlaceholderText("Water, firewood, cooking… — commas between")
        self._jobs.editingFinished.connect(self._save_jobs)
        jobs.layout().addWidget(self._jobs)
        self._today = QLabel()
        self._today.setTextInteractionFlags(Qt.TextSelectableByMouse)
        jobs.layout().addWidget(self._today)
        grid.addWidget(jobs, 0, 1)

        # Out and back
        out = self._card("Out and back", "footprints")
        row = QHBoxLayout()
        self._out_who = QComboBox()
        self._out_where = QLineEdit()
        self._out_where.setPlaceholderText("Where (to the river, the village…)")
        self._out_back = QTimeEdit()
        self._out_back.setDisplayFormat("HH:mm")
        go = QPushButton("Set off")
        go.setObjectName("primaryBtn")
        icons.put(go, "footprints", "on_accent")
        theme.fix_height(go, "action")
        go.clicked.connect(self._set_off)
        row.addWidget(self._out_who)
        row.addWidget(self._out_where, 1)
        row.addWidget(QLabel("back by"))
        row.addWidget(self._out_back)
        row.addWidget(go)
        out.layout().addLayout(row)
        self._trips = QVBoxLayout()
        out.layout().addLayout(self._trips)
        grid.addWidget(out, 1, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addStretch()
        theme.fit_controls(self)
        self.refresh()

    def _card(self, title: str, icon: str) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(icons.heading(title, icon, "title"))
        return card

    # ── Showing ─────────────────────────────────────────────────────────────

    def refresh(self):
        self._loading = True
        data = self.rota.load()
        names = group_names(self.people, self._me())
        w = data["watch"]
        self._start.setTime(QTime.fromString(w["start"], "HH:mm"))
        self._end.setTime(QTime.fromString(w["end"], "HH:mm"))
        self._hours.setValue(float(w["hours"]))
        # who's on the watch: a tick each
        while self._who.count():
            item = self._who.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._checks = {}
        for n in names:
            box = QCheckBox(n)
            box.setChecked(n not in w.get("off", []))
            box.toggled.connect(self._save_watch)
            self._who.addWidget(box)
            self._checks[n] = box
        self._who.addStretch()
        self._jobs.setText(", ".join(data["chores"]))
        self._out_who.clear()
        self._out_who.addItems(names)
        self._out_back.setTime(QTime.currentTime().addSecs(2 * 3600))
        self._loading = False
        self._fill(data, names)

    def _fill(self, data, names):
        day = self._day() or 0
        on = [n for n in names if n not in data["watch"].get("off", [])]
        slots = R.watch(on, data["watch"]["start"], data["watch"]["end"], data["watch"]["hours"], day)
        self._tonight.setText("<br>".join(f"{a}–{b} · <b>{n}</b>" for a, b, n in slots)
                              if slots else "Tick who's on the watch.")
        self._today.setText("<br>".join(f"{job} · <b>{n}</b>" for job, n in R.chores(data["chores"], names, day))
                            or "Add the jobs above.")
        while self._trips.count():
            item = self._trips.takeAt(0)
            if item.layout():
                while item.layout().count():
                    sub = item.layout().takeAt(0)
                    if sub.widget():
                        sub.widget().deleteLater()
            elif item.widget():
                item.widget().deleteLater()
        out = self.rota.out_now()
        if not out:
            none = QLabel("Nobody's out.")
            none.setObjectName("infoValue")
            self._trips.addWidget(none)
        for t in out:
            row = QHBoxLayout()
            mark = QLabel()
            icons.label(mark, "triangle-alert" if t.late_minutes() else "footprints",
                        "danger" if t.late_minutes() else "text_muted")
            row.addWidget(mark)
            row.addWidget(QLabel(t.words()), 1)
            back = QPushButton("Back")
            back.setObjectName("quietBtn")
            icons.put(back, "check")
            theme.fix_height(back, "row")
            back.clicked.connect(lambda _=False, tid=t.id: self._back(tid))
            row.addWidget(back)
            self._trips.addLayout(row)

    # ── Changing ────────────────────────────────────────────────────────────

    def _save_watch(self, *_):
        if self._loading:
            return
        data = self.rota.load()
        data["watch"] = {"start": self._start.time().toString("HH:mm"), "end": self._end.time().toString("HH:mm"),
                         "hours": self._hours.value(),
                         "off": [n for n, box in self._checks.items() if not box.isChecked()]}
        self.rota.save(data)
        self._fill(data, list(self._checks))
        self.changed.emit()

    def _save_jobs(self):
        if self._loading:
            return
        data = self.rota.load()
        data["chores"] = [j.strip() for j in self._jobs.text().split(",") if j.strip()]
        self.rota.save(data)
        self._fill(data, list(self._checks))
        self.changed.emit()

    def _set_off(self):
        name = self._out_who.currentText()
        if not name:
            return
        t = self._out_back.time()
        self.rota.set_off(name, self._out_where.text(), R.back_by(f"{t.hour()}:{t.minute():02d}"))
        self._out_where.clear()
        self._fill(self.rota.load(), list(self._checks))
        self.changed.emit()

    def _back(self, trip_id: int):
        self.rota.came_back(trip_id)
        self._fill(self.rota.load(), list(self._checks))
        self.changed.emit()
