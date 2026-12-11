"""
The Tools page (roadmap item 2): a calculator, and calculators for the things
that matter out there — water, food, solar power, walking, units. All work
without the AI; the sums are in core/app/calc.py.

Step 1: Calculator — buttons and the keyboard, memory (MC MR M+ M−), a
        history of past sums (click one to use it again), a fold-out row of
        sin cos tan log ln π (degrees or radians), Copy. Kept between runs.
Step 2: each practical calculator — a few fields, the answer in big words,
        one line on how it's worked out. Where you are and the month fill in
        the rest (temperature, height above the sea, sunlight).
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView)

from core.app import calc
from ui import icons, theme

STATE = Path("memory") / "calculator.json"
TOOLS = [("calc", "Calculator", "calculator"), ("water", "Water", "droplet"), ("food", "Food energy", "utensils"),
         ("solar", "Solar and battery", "battery-charging"), ("walk", "Walking", "footprints"),
         ("units", "Units", "ruler"), ("signal", "Signalling", "flashlight"), ("planting", "Planting", "sprout"),
         ("sky", "Night sky", "telescope")]


def _big(label: QLabel, times: float = 1.6):
    """Big words (the style sheet sets every label's size, so it's set there)."""
    label.setStyleSheet(f"font-size: {int(theme.font_px('heading') * times)}px; font-weight: 700;")


# What each tool is for — the one intro line under its name (ui/page_frame rule 1)
INTROS = {
    "Calculator": "Sums, percentages and powers. Click a sum in the history to use it again.",
    "Water": "How much water you need, how long it lasts, and how to make it safe.",
    "Food energy": "Roughly how much food a person needs a day for the work they're doing.",
    "Solar and battery": "What you run each day, and the panel and battery it takes here.",
    "Walking": "How long a walk takes, counting the climb (Naismith's rule).",
    "Units": "Convert lengths, weights, volumes, temperatures and more.",
    "Signalling": "Morse by light or sound, SOS in one press, and the signals rescuers look for.",
    "Planting": "What to sow or plant this month where you are, from the usual weather here.",
    "Night sky": "The bright stars and planets up now, and how to find north or south by them.",
}


def _page(title: str, icon: str, intro: str = None) -> tuple:
    """A scrolling page with the shared header (ui/page_frame) → (outer widget, its layout)."""
    from ui import page_frame
    outer, header, v = page_frame.page(title, icon, INTROS.get(title, "") if intro is None else intro)
    outer.header = header
    return outer, v


class _Answer(QFrame):
    """The answer in big words, and how it's worked out under it."""

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        self.big = QLabel()
        self.big.setWordWrap(True)
        self.big.setTextInteractionFlags(Qt.TextSelectableByMouse)
        _big(self.big, 1.4)
        v.addWidget(self.big)
        self.how = QLabel()
        self.how.setObjectName("infoLabel")
        self.how.setWordWrap(True)
        v.addWidget(self.how)

    def show(self, big: str, how: str = ""):
        self.big.setText(big)
        self.how.setText(how)
        self.how.setVisible(bool(how))


def _spin(lo, hi, value, step=1.0, decimals=1, suffix=""):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    s.setValue(value)
    if suffix:
        s.setSuffix(suffix)
    theme.fix_height(s, "row")
    return s


def _combo(items, current=None):
    c = QComboBox()
    for key, words in items:
        c.addItem(words, key)
    if current is not None:
        c.setCurrentIndex(max(0, c.findData(current)))
    theme.fix_height(c, "row")
    return c


EFFORT = [("rest", "Resting"), ("light", "Light work"), ("moderate", "Moderate work"), ("hard", "Hard work")]


# ── Step 1: the calculator ─────────────────────────────────────────────────

class CalculatorPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.calc = calc.Calculator()
        self._load()
        from ui import page_frame
        page = page_frame.body_layout(self)
        page.addWidget(page_frame.PageHeader("Calculator", "calculator", INTROS["Calculator"]))
        outer = QHBoxLayout()
        outer.setSpacing(24)
        page.addLayout(outer, 1)
        left = QVBoxLayout()
        left.setSpacing(10)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Type a sum, or use the buttons — e.g. 2 × (3 + 4)²")
        theme.fix_height(self.entry, "search")
        self.entry.returnPressed.connect(self.equals)
        self.entry.textEdited.connect(lambda _: self._preview())
        left.addWidget(self.entry)
        row = QHBoxLayout()
        self.result = QLabel("0")
        self.result.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        _big(self.result, 1.8)
        row.addWidget(self.result, 1)
        self.copy = QPushButton()
        self.copy.setObjectName("quietBtn")
        icons.put(self.copy, "copy", tip="Copy the answer")
        theme.fix_square(self.copy, "action")
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.result.text().replace(",", "")))
        row.addWidget(self.copy)
        left.addLayout(row)
        self.note = QLabel()
        self.note.setObjectName("infoLabel")
        left.addWidget(self.note)
        self._update_note()

        # The buttons: memory, the fold-out scientific row, then the keypad
        mem = QHBoxLayout()
        for key in ("MC", "MR", "M+", "M-"):
            b = QPushButton({"M-": "M−"}.get(key, key))
            theme.fix_height(b, "action")
            b.clicked.connect(lambda _=False, k=key: self.memory(k))
            mem.addWidget(b)
        self.sci_btn = QPushButton("More")
        self.sci_btn.setCheckable(True)
        icons.put(self.sci_btn, "chevron-down")
        theme.fix_height(self.sci_btn, "action")
        mem.addWidget(self.sci_btn)
        left.addLayout(mem)
        self.sci = QWidget()
        sg = QHBoxLayout(self.sci)
        sg.setContentsMargins(0, 0, 0, 0)
        for words, insert in (("sin", "sin("), ("cos", "cos("), ("tan", "tan("), ("log", "log("), ("ln", "ln("),
                              ("π", "π"), ("x!", "!"), ("ans", "ans")):
            b = QPushButton(words)
            theme.fix_height(b, "action")
            b.clicked.connect(lambda _=False, t=insert: self.put(t))
            sg.addWidget(b)
        self.deg = QPushButton("Degrees" if self.calc.degrees else "Radians")
        theme.fix_height(self.deg, "action")
        self.deg.setToolTip("Angles for sin, cos and tan")
        self.deg.clicked.connect(self._toggle_degrees)
        sg.addWidget(self.deg)
        self.sci.setVisible(False)
        self.sci_btn.toggled.connect(self.sci.setVisible)
        left.addWidget(self.sci)

        grid = QGridLayout()
        grid.setSpacing(6)
        keys = [["C", "(", ")", "÷"], ["7", "8", "9", "×"], ["4", "5", "6", "−"], ["1", "2", "3", "+"],
                ["0", ".", "%", "^"], ["√", "Del", "=", ""]]
        for r, line in enumerate(keys):
            for c, k in enumerate(line):
                if not k:
                    continue
                b = QPushButton(k)
                if k == "=":
                    b.setObjectName("primaryBtn")
                    grid.addWidget(b, r, c, 1, 2)
                else:
                    grid.addWidget(b, r, c)
                theme.fix_height(b, "foot")
                b.setStyleSheet(f"font-size: {theme.font_px('title')}px;")
                b.clicked.connect(lambda _=False, key=k: self.key(key))
        left.addLayout(grid)
        left.addStretch()
        outer.addLayout(left, 3)

        right = QVBoxLayout()
        head = QHBoxLayout()
        h = QLabel("History")
        h.setObjectName("groupHeading")
        head.addWidget(h)
        head.addStretch()
        clear = QPushButton("Clear")
        clear.setObjectName("quietBtn")
        theme.fix_height(clear, "row")
        clear.clicked.connect(self.clear_history)
        head.addWidget(clear)
        right.addLayout(head)
        self.history = QListWidget()
        self.history.itemClicked.connect(lambda it: self._reuse(it))
        right.addWidget(self.history, 1)
        outer.addLayout(right, 2)
        self._fill_history()

    # the sums
    def put(self, text: str):
        self.entry.insert(text)
        self.entry.setFocus()
        self._preview()

    def key(self, k: str):
        if k == "C":
            self.entry.clear()
            self.result.setText("0")
        elif k == "Del":
            self.entry.backspace()
            self._preview()
        elif k == "=":
            self.equals()
        elif k == "√":
            self.put("√(")
        else:
            self.put(k)

    def _preview(self):
        """The answer as you type, when the sum is complete; nothing shouted at half a sum."""
        try:
            self.result.setText(calc.fmt(calc.evaluate(self.entry.text(), self.calc.degrees, self.calc.ans)))
        except calc.CalcError:
            pass

    def equals(self):
        text = self.entry.text().strip()
        if not text:
            return
        try:
            self.result.setText(self.calc.run(text))
            self.note.setText("")
            self._fill_history()
            self.entry.selectAll()
            self._save()
        except calc.CalcError as e:
            self.note.setText(f"⚠ {e}")
        self._update_note()

    def memory(self, key: str):
        if key == "MR":
            self.put(calc.fmt(self.calc.memory).replace(",", ""))
            return
        try:
            shown = float(self.result.text().replace(",", ""))
        except ValueError:
            shown = 0.0
        self.calc.mem(key, shown)
        self._update_note()
        self._save()

    def _update_note(self):
        bits = []
        if self.calc.memory:
            bits.append(f"Memory: {calc.fmt(self.calc.memory)}")
        if not self.note.text().startswith("⚠"):
            self.note.setText("  ·  ".join(bits))

    def _toggle_degrees(self):
        self.calc.degrees = not self.calc.degrees
        self.deg.setText("Degrees" if self.calc.degrees else "Radians")
        self._save()
        self._preview()

    def _fill_history(self):
        self.history.clear()
        for s, a in reversed(self.calc.history):
            item = QListWidgetItem(f"{s}  =  {a}")
            item.setData(Qt.UserRole, s)
            self.history.addItem(item)

    def _reuse(self, item):
        self.entry.setText(item.data(Qt.UserRole))
        self.entry.setFocus()
        self._preview()

    def clear_history(self):
        self.calc.history.clear()
        self._fill_history()
        self._save()

    # kept between runs
    def _load(self):
        try:
            d = json.loads(STATE.read_text(encoding="utf-8"))
            self.calc.memory = float(d.get("memory", 0))
            self.calc.degrees = bool(d.get("degrees", True))
            self.calc.history = [tuple(x) for x in d.get("history", [])][-200:]
            self.calc.ans = float(d.get("ans", 0))
        except (OSError, ValueError, TypeError):
            pass

    def _save(self):
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps({"memory": self.calc.memory, "degrees": self.calc.degrees,
                                         "ans": self.calc.ans, "history": self.calc.history[-200:]}),
                             encoding="utf-8")
        except OSError:
            pass


# ── Step 2: the practical calculators ──────────────────────────────────────

class _Here:
    """Where you are and what that means: the month's usual temperature, the
    ground's height, the latitude for the sun — each None when not known."""

    def __init__(self, where):
        self.where = where

    def point(self):
        try:
            return self.where()
        except Exception:
            return None

    def usual_temp(self):
        p = self.point()
        if not p:
            return None
        try:
            from core.app import climate
            n = climate.normals(p[0], p[1])
            m = datetime.now().month - 1
            return round((n.low[m] + n.high[m]) / 2) if n else None
        except Exception:
            return None

    def height(self):
        p = self.point()
        if not p:
            return None
        try:
            from core.app import map_heights
            h = map_heights.height_at(*p)
            return h if h is not None and h > -450 else None
        except Exception:
            return None


class WaterPanel(QWidget):
    def __init__(self, here: _Here, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Water", "droplet")
        lay.addWidget(page)
        temp = here.usual_temp()
        form = QFormLayout()
        self.people = _spin(1, 500, 1, 1, 0)
        self.temp = _spin(-40, 55, temp if temp is not None else 18, 1, 0, " °C")
        self.effort = _combo(EFFORT, "light")
        self.have = _spin(0, 100000, 10, 1, 1, " L")
        form.addRow("People", self.people)
        form.addRow("Temperature" + (" (usual for this month here)" if temp is not None else ""), self.temp)
        form.addRow("Work", self.effort)
        form.addRow("Water you have", self.have)
        v.addLayout(form)
        self.need = _Answer()
        v.addWidget(self.need)

        sub = QLabel("Making it safe")
        sub.setObjectName("groupHeading")
        v.addWidget(sub)
        form2 = QFormLayout()
        self.container = _spin(0.1, 10000, 10, 1, 1, " L")
        self.cloudy = QCheckBox("Cloudy water")
        h = here.height()
        self.height = _spin(-400, 9000, h if h is not None else 0, 100, 0, " m")
        form2.addRow("Container", self.container)
        form2.addRow("", self.cloudy)
        form2.addRow("Height above the sea" + (" (where you are)" if h is not None else ""), self.height)
        v.addLayout(form2)
        self.bleach = _Answer()
        v.addWidget(self.bleach)
        self.boil = _Answer()
        v.addWidget(self.boil)
        v.addStretch()
        for w in (self.people, self.temp, self.have, self.container, self.height):
            w.valueChanged.connect(self.update)
        self.effort.currentIndexChanged.connect(self.update)
        self.cloudy.toggled.connect(self.update)
        self.update()

    def update(self):
        people, effort = int(self.people.value()), self.effort.currentData()
        each, how = calc.water_per_day(self.temp.value(), effort)
        days, how2 = calc.water_days(self.have.value(), people, self.temp.value(), effort)
        self.need.show(f"{calc.fmt(each)} L a person a day · {calc.fmt(each * people)} L for all · "
                       f"lasts {calc.fmt(days)} days", how + " " + how2)
        drops, how = calc.bleach_drops(self.container.value(), self.cloudy.isChecked())
        self.bleach.show(f"{drops} drops of bleach", how)
        mins, how = calc.boil_minutes(self.height.value())
        self.boil.show(f"Boil {mins} minute{'s' if mins != 1 else ''}", how)


class FoodPanel(QWidget):
    def __init__(self, here: _Here, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Food energy", "utensils")
        lay.addWidget(page)
        form = QFormLayout()
        self.weight = _spin(5, 250, 75, 1, 0, " kg")
        self.activity = _combo(EFFORT, "moderate")
        temp = here.usual_temp()
        self.cold = QCheckBox("Cold weather")
        self.cold.setChecked(temp is not None and temp < 5)
        form.addRow("Body weight", self.weight)
        form.addRow("Work", self.activity)
        form.addRow("", self.cold)
        v.addLayout(form)
        self.out = _Answer()
        v.addWidget(self.out)
        v.addStretch()
        self.weight.valueChanged.connect(self.update)
        self.activity.currentIndexChanged.connect(self.update)
        self.cold.toggled.connect(self.update)
        self.update()

    def update(self):
        kcal, how = calc.food_kcal(self.weight.value(), self.activity.currentData(), self.cold.isChecked())
        self.out.show(f"About {kcal:,} kcal a day", how)


class SolarPanel(QWidget):
    def __init__(self, here: _Here, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Solar and battery", "battery-charging")
        lay.addWidget(page)
        note = QLabel("What you run each day:")
        note.setObjectName("infoLabel")
        v.addWidget(note)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Device", "Watts", "Hours a day"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(170)
        for name, w, h in (("Laptop (Prometheus)", 45, 3), ("LED light", 5, 5), ("Phone charging", 10, 2)):
            self._add(name, w, h)
        self.table.itemChanged.connect(lambda _: self.update())
        v.addWidget(self.table)
        rows = QHBoxLayout()
        add = QPushButton("Add a device")
        icons.put(add, "plus")
        theme.fix_height(add, "action")
        add.clicked.connect(lambda: (self._add("", 0, 0), self.update()))
        rows.addWidget(add)
        rem = QPushButton("Remove the last")
        icons.put(rem, "minus")
        theme.fix_height(rem, "action")
        rem.clicked.connect(lambda: (self.table.removeRow(self.table.rowCount() - 1), self.update()))
        rows.addWidget(rem)
        rows.addStretch()
        v.addLayout(rows)
        p = here.point()
        form = QFormLayout()
        self.lat = _spin(-90, 90, p[0] if p else 50, 1, 1, "°")
        self.month = _combo([(m, datetime(2026, m, 1).strftime("%B")) for m in range(1, 13)], datetime.now().month)
        self.volts = _combo([(12, "12 V"), (24, "24 V"), (48, "48 V")], 12)
        self.days = _spin(0.5, 14, 1, 0.5, 1, " days")
        self.lithium = QCheckBox("Lithium battery (else lead-acid)")
        form.addRow("Latitude" + (" (where you are)" if p else ""), self.lat)
        form.addRow("Month", self.month)
        form.addRow("Battery voltage", self.volts)
        form.addRow("Store enough for", self.days)
        form.addRow("", self.lithium)
        v.addLayout(form)
        self.out = _Answer()
        v.addWidget(self.out)
        v.addStretch()
        for w in (self.lat, self.days):
            w.valueChanged.connect(self.update)
        for w in (self.month, self.volts):
            w.currentIndexChanged.connect(self.update)
        self.lithium.toggled.connect(self.update)
        self.update()

    def _add(self, name, watts, hours):
        r = self.table.rowCount()
        self.table.blockSignals(True)
        self.table.insertRow(r)
        for c, val in enumerate((name, watts, hours)):
            self.table.setItem(r, c, QTableWidgetItem(str(val)))
        self.table.blockSignals(False)

    def wh_per_day(self) -> float:
        total = 0.0
        for r in range(self.table.rowCount()):
            try:
                total += float(self.table.item(r, 1).text()) * float(self.table.item(r, 2).text())
            except (AttributeError, ValueError):
                continue
        return total

    def update(self):
        wh = self.wh_per_day()
        try:
            r, how = calc.solar(wh, self.lat.value(), self.month.currentData(), self.volts.currentData(),
                                self.days.value(), self.lithium.isChecked())
            self.out.show(f"{calc.fmt(wh)} Wh a day → a {r['panel_w']:,} W panel and a "
                          f"{r['battery_ah']:,} Ah battery", how)
        except calc.CalcError as e:
            self.out.show(f"{calc.fmt(wh)} Wh a day", str(e).capitalize() + ".")


class WalkPanel(QWidget):
    def __init__(self, here: _Here, parent=None):
        super().__init__(parent)
        self.here = here
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Walking", "footprints")
        lay.addWidget(page)
        form = QFormLayout()
        self.km = _spin(0.1, 500, 5, 0.5, 1, " km")
        self.climb = _spin(0, 9000, 0, 50, 0, " m")
        self.load = _combo([("none", "Light pack"), ("heavy", "Heavy load (+25 %)"),
                            ("rough", "Rough ground (+25 %)"), ("both", "Both (+50 %)")], "none")
        form.addRow("Distance", self.km)
        form.addRow("Climb on the way", self.climb)
        form.addRow("Going", self.load)
        v.addLayout(form)
        tip = QLabel("For a distance and climb from where you are to a spot, tap the spot on the Map.")
        tip.setObjectName("infoLabel")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self.out = _Answer()
        v.addWidget(self.out)
        v.addStretch()
        for w in (self.km, self.climb):
            w.valueChanged.connect(self.update)
        self.load.currentIndexChanged.connect(self.update)
        self.update()

    def update(self):
        from core.app import waypoints
        minutes = waypoints.walking_minutes(self.km.value(), int(self.climb.value()))
        minutes = int(minutes * {"none": 1.0, "heavy": 1.25, "rough": 1.25, "both": 1.5}[self.load.currentData()])
        how = "Naismith's rule: 5 km an hour, plus an hour for every 600 m of climb."
        p = self.here.point()
        when = ""
        if p:
            from core.app import sky
            now = datetime.now(timezone.utc)
            offset = sky.local_offset_hours(p[1], now)
            day = sky.sun_day((now + timedelta(hours=offset)).date(), p[0], p[1])
            arrive = now + timedelta(minutes=minutes)
            if day.sunset and now < day.sunset:
                left = day.sunset - arrive
                gap = waypoints.duration(int(abs(left.total_seconds()) // 60))
                when = (f" · there by {sky.clock(arrive, offset)}, "
                        + (f"{gap} before sunset" if left.total_seconds() >= 0 else
                           f"{gap} after sunset — after dark"))
        self.out.show(f"About {waypoints.duration(minutes)}{when}", how)


class UnitsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Units", "ruler")
        lay.addWidget(page)
        form = QFormLayout()
        self.kind = _combo([(k, k.capitalize()) for k in calc.UNITS], "length")
        self.value = QLineEdit("1")
        theme.fix_height(self.value, "row")
        self.src, self.dst = QComboBox(), QComboBox()
        for c in (self.src, self.dst):
            theme.fix_height(c, "row")
        form.addRow("What", self.kind)
        form.addRow("Amount", self.value)
        form.addRow("From", self.src)
        form.addRow("To", self.dst)
        v.addLayout(form)
        self.out = _Answer()
        v.addWidget(self.out)
        v.addStretch()
        self.kind.currentIndexChanged.connect(self._fill)
        self.value.textChanged.connect(self.update)
        self.src.currentIndexChanged.connect(self.update)
        self.dst.currentIndexChanged.connect(self.update)
        self._fill()

    def _fill(self):
        units = list(calc.UNITS[self.kind.currentData()])
        for c, pick in ((self.src, 0), (self.dst, min(1, len(units) - 1))):
            c.blockSignals(True)
            c.clear()
            c.addItems(units)
            c.setCurrentIndex(pick)
            c.blockSignals(False)
        self.update()

    def update(self):
        try:
            v = calc.evaluate(self.value.text() or "0")
            got = calc.convert(v, self.kind.currentData(), self.src.currentText(), self.dst.currentText())
            self.out.show(f"{calc.fmt(v)} {self.src.currentText()} = {calc.fmt(round(got, 6))} "
                          f"{self.dst.currentText()}")
        except (calc.CalcError, KeyError) as e:
            self.out.show("—", str(e))


class _FullScreenFlash(QWidget):
    """The whole screen as a lamp: bright when on, black when off. Esc or a click closes it."""

    def __init__(self, on_colour: str):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.on_colour = on_colour
        self.set(False)

    def set(self, on: bool):
        self.setStyleSheet(f"background: {self.on_colour if on else theme.FLASH['off']};")

    def keyPressEvent(self, e):
        self.close()

    def mousePressEvent(self, e):
        self.close()


class SignalPanel(QWidget):
    """
    Morse and signalling (roadmap item 3): type a message → its Morse; Flash
    it on a panel (or the whole screen) with a beep if wanted; SOS in one press;
    read dots and dashes back into letters; and the signals rescuers look for.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QTimer
        from core.app import morse
        self.morse = morse
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Signalling", "flashlight")
        lay.addWidget(page)
        form = QFormLayout()
        self.text = QLineEdit("SOS")
        theme.fix_height(self.text, "row")
        self.text.textChanged.connect(self._show_code)
        self.speed = _spin(2, 20, 5, 1, 0, " words a minute")
        self.speed.valueChanged.connect(self._show_code)
        form.addRow("Message", self.text)
        form.addRow("Speed", self.speed)
        v.addLayout(form)
        self.code = QLabel()
        self.code.setWordWrap(True)
        self.code.setTextInteractionFlags(Qt.TextSelectableByMouse)
        _big(self.code, 1.2)
        v.addWidget(self.code)
        self.timing = QLabel()
        self.timing.setObjectName("infoLabel")
        self.timing.setWordWrap(True)
        v.addWidget(self.timing)
        row = QHBoxLayout()
        self.go = QPushButton("Flash it")
        self.go.setObjectName("primaryBtn")
        icons.put(self.go, "flashlight", "on_accent")
        theme.fix_height(self.go, "action")
        self.go.clicked.connect(self.toggle)
        row.addWidget(self.go)
        sos = QPushButton("SOS")
        icons.put(sos, "siren", "danger")
        theme.fix_height(sos, "action")
        sos.clicked.connect(lambda: (self.text.setText("SOS"), self.start()))
        row.addWidget(sos)
        full = QPushButton("Whole screen")
        icons.put(full, "maximize")
        theme.fix_height(full, "action")
        full.setToolTip("The whole screen flashes — the brightest light you've got. Esc or a click stops it.")
        full.clicked.connect(lambda: self.start(full_screen=True))
        row.addWidget(full)
        self.beep = QCheckBox("Beep too")
        row.addWidget(self.beep)
        self.repeat = QCheckBox("Keep repeating")
        self.repeat.setChecked(True)
        row.addWidget(self.repeat)
        row.addStretch()
        v.addLayout(row)
        self.lamp = QFrame()
        self.lamp.setFixedHeight(120)
        v.addWidget(self.lamp)

        sub = QLabel("Read a signal")
        sub.setObjectName("groupHeading")
        v.addWidget(sub)
        self.heard = QLineEdit()
        self.heard.setPlaceholderText("Type what you see or hear: . for short, - for long, a space between "
                                      "letters, / between words")
        theme.fix_height(self.heard, "row")
        v.addWidget(self.heard)
        self.read = _Answer()
        v.addWidget(self.read)
        self.heard.textChanged.connect(lambda t: self.read.show(morse.decode(t) or "—"))
        self.read.show("—")

        sub = QLabel("Signals rescuers look for")
        sub.setObjectName("groupHeading")
        v.addWidget(sub)
        for title, words in morse.SIGNALS:
            card = _Answer()
            _big(card.big, 0.8)
            card.show(title, words)
            v.addWidget(card)
        v.addStretch()

        self._steps, self._i, self._full = [], 0, None
        self._tick = QTimer(self)
        self._tick.setSingleShot(True)
        self._tick.timeout.connect(self._next)
        self._light(False)
        self._show_code()

    def _show_code(self):
        code = self.morse.encode(self.text.text())
        self.code.setText(code.replace(".", "·").replace("-", "–") or "—")
        secs = self.morse.seconds(self.text.text(), self.speed.value())
        unit = self.morse.unit_ms(self.speed.value())
        self.timing.setText(f"Takes {secs:.0f} s at {self.speed.value():.0f} words a minute. With a torch: "
                            f"short = {unit} ms, long = {unit * 3} ms; a gap of one short between signs, "
                            "three between letters, seven between words.")

    def _light(self, on: bool):
        self.lamp.setStyleSheet(f"background: {theme.color('text' if on else 'raised')}; border-radius: 8px;")
        if self._full is not None:
            self._full.set(on)

    def toggle(self):
        if self._tick.isActive() or self._steps:
            self.stop()
        else:
            self.start()

    def start(self, full_screen: bool = False):
        self.stop()
        self._steps = self.morse.timeline(self.text.text(), self.morse.unit_ms(self.speed.value()))
        if not self._steps:
            return
        if full_screen:
            self._full = _FullScreenFlash(theme.FLASH["on"] if theme.THEME_INFO[theme.state.name].get("map")
                                          != "night" else theme.color("text"))
            self._full.destroyed.connect(lambda: self.stop())
            self._full.setAttribute(Qt.WA_DeleteOnClose)
            self._full.showFullScreen()
        self._i = 0
        self.go.setText("Stop")
        self._next()

    def stop(self):
        self._tick.stop()
        self._steps = []
        self.go.setText("Flash it")
        full, self._full = self._full, None
        if full is not None:
            try:
                full.close()
            except RuntimeError:
                pass
        self._light(False)

    def _next(self):
        if self._i >= len(self._steps):
            if self.repeat.isChecked() and self._steps:
                self._i = 0
                self._light(False)
                self._tick.start(7 * self.morse.unit_ms(self.speed.value()))     # a word's gap, then again
                return
            self.stop()
            return
        on, ms = self._steps[self._i]
        self._i += 1
        self._light(on)
        if on and self.beep.isChecked():
            self._beep(ms)
        self._tick.start(ms)

    @staticmethod
    def _beep(ms: int):
        """A tone the length of the sign on Windows; elsewhere the system beep marks it."""
        import os
        if os.name == "nt":
            import threading
            import winsound
            threading.Thread(target=winsound.Beep, args=(750, ms), daemon=True).start()
        else:
            QApplication.beep()

    def hideEvent(self, e):
        super().hideEvent(e)
        if self._full is None:
            self.stop()


class ToolsPage(QStackedWidget):
    """The page; the window's left bar picks which tool shows."""
    ask = Signal(str, str)                     # (section id, question): a tool hands a question to a chat

    def __init__(self, where=lambda: None, parent=None):
        super().__init__(parent)
        here = _Here(where)
        self.panels = {"calc": CalculatorPanel(), "water": WaterPanel(here), "food": FoodPanel(here),
                       "solar": SolarPanel(here), "walk": WalkPanel(here), "units": UnitsPanel(),
                       "signal": SignalPanel()}
        from ui.panels.planting_panel import PlantingPanel
        self.panels["planting"] = PlantingPanel(here)
        self.panels["planting"].ask.connect(self.ask.emit)
        from ui.panels.sky_panel import SkyPanel
        self.panels["sky"] = SkyPanel(here)
        for p in self.panels.values():
            self.addWidget(p)
        # Apps installed from chats (core/apps.py): one panel, the app picked runs in it
        from ui.panels.app_panel import AppPanel
        self.app_panel = AppPanel(beside_chat=False)
        self.addWidget(self.app_panel)

    def show_tool(self, key: str):
        if key.startswith("app:"):
            from core import apps
            tool = apps.get(key[4:])
            if tool is not None:
                if self.app_panel.tool is None or self.app_panel.tool.slug != tool.slug:
                    self.app_panel.open(tool)
                self.setCurrentWidget(self.app_panel)
            return
        if self.app_panel.has_app():
            self.app_panel.close_app()                 # another tool: the app stops
        if key in self.panels:
            self.setCurrentWidget(self.panels[key])
            if key == "calc":
                self.panels["calc"].entry.setFocus()
