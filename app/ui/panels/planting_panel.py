"""
Tools › Planting (roadmap item 7): frost dates, the growing season and a
year-long sowing chart for where you are (core/app/planting.py, from the map's
climate data), and "This month" in words. Ask the farming books → the Farming
section with the question already written.
"""

from datetime import date

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from core.app import planting
from ui import icons, theme


class _Chart(QWidget):
    """Crops down the side, months across: a filled cell = sow or plant outside, an
    outlined cell = start indoors. This month's column is marked. (No colour on text.)"""

    ROW, NAME_W = 26, 190

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cal = None
        self.month = date.today().month - 1
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_calendar(self, cal):
        self.cal = cal
        self.setFixedHeight(self.ROW * (len(planting.CROPS) + 1) + 8)
        self.update()

    def sizeHint(self):
        return QSize(720, self.ROW * (len(planting.CROPS) + 1) + 8)

    def paintEvent(self, _):
        if not self.cal:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = theme.qfont("small")
        p.setFont(font)
        cell_w = max(24.0, (self.width() - self.NAME_W - 4) / 12)
        text = QColor(theme.color("text"))
        muted = QColor(theme.color("text_muted"))
        # Step 1: month letters, this month's column on a raised fill
        x0 = self.NAME_W
        p.fillRect(QRectF(x0 + self.month * cell_w, 0, cell_w, self.height()), QColor(theme.color("raised")))
        p.setPen(muted)
        for m in range(12):
            p.drawText(QRectF(x0 + m * cell_w, 0, cell_w, self.ROW), Qt.AlignCenter, planting.MONTHS[m][:3])
        # Step 2: one row per crop
        fill = QColor(theme.color("accent_fill"))
        edge = QColor(theme.color("accent"))
        for i, crop in enumerate(planting.CROPS):
            y = self.ROW * (i + 1)
            p.setPen(text)
            p.drawText(QRectF(4, y, self.NAME_W - 8, self.ROW), Qt.AlignVCenter | Qt.AlignLeft, crop.name)
            c = self.cal["crops"][crop.name]
            for m in range(12):
                r = QRectF(x0 + m * cell_w + 2, y + 5, cell_w - 4, self.ROW - 10)
                if m in c["outside"]:
                    p.setPen(Qt.NoPen)
                    p.setBrush(fill)
                    p.drawRoundedRect(r, 3, 3)
                elif m in c["indoors"]:
                    p.setPen(QPen(edge, 1.5))
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 3, 3)
        p.end()


class PlantingPanel(QWidget):
    ask = Signal(str, str)                     # (section id, question) → the window asks it there

    def __init__(self, here, parent=None):
        super().__init__(parent)
        self.here = here
        from ui.panels.tools_page import _Answer, _page
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Planting", "sprout")
        lay.addWidget(page)
        self.out = _Answer()
        v.addWidget(self.out)
        self.month_box = QLabel()
        self.month_box.setObjectName("card")
        self.month_box.setWordWrap(True)
        self.month_box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.month_box.setContentsMargins(16, 12, 16, 12)
        v.addWidget(self.month_box)
        self.chart = _Chart()
        v.addWidget(self.chart)
        key = QHBoxLayout()
        for words, how in (("Sow or plant outside", "fill"), ("Start indoors", "edge")):
            swatch = QFrame()
            swatch.setFixedSize(18, 12)
            swatch.setStyleSheet(
                f"background: {theme.color('accent_fill')}; border-radius: 3px;" if how == "fill" else
                f"border: 1.5px solid {theme.color('accent')}; border-radius: 3px;")
            key.addWidget(swatch)
            label = QLabel(words)
            label.setObjectName("infoLabel")
            key.addWidget(label)
            key.addSpacing(16)
        key.addStretch()
        v.addLayout(key)
        how = QLabel("From the usual weather for where you are (the map's climate data): frost is likely while "
                     "the average night low is under 4 °C. Sowing times are common seed-packet timings — a "
                     "sheltered spot, a polytunnel or your soil can move them; the farming books have the detail.")
        how.setObjectName("infoLabel")
        how.setWordWrap(True)
        v.addWidget(how)
        self.ask_btn = QPushButton("Ask the farming books about this month")
        icons.put(self.ask_btn, "book-open")
        theme.fix_height(self.ask_btn, "action")
        self.ask_btn.clicked.connect(self._ask)
        v.addWidget(self.ask_btn, 0, Qt.AlignLeft)
        v.addStretch()
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def refresh(self):
        """Step 1: where you are → the climate → the calendar. Step 2: show it."""
        p = self.here.point()
        self.cal = None
        if p:
            try:
                from core.app import climate
                n = climate.normals(p[0], p[1])
                self.cal = planting.calendar(n) if n else None
            except Exception:
                self.cal = None
        self.chart.setVisible(self.cal is not None)
        self.month_box.setVisible(self.cal is not None)
        self.ask_btn.setEnabled(self.cal is not None)
        if self.cal is None:
            self.out.show("Set where you are first",
                          "On the Map, tap your spot and choose \"This is where I am\" — the calendar comes from "
                          "the usual weather there.")
            return
        s = self.cal["season"]
        lines = s.words()
        self.out.show(lines[0], "\n".join(lines[1:]))
        self.chart.set_calendar(self.cal)
        m = date.today().month - 1
        todo = planting.this_month(self.cal, m)
        parts = [f"<b>{planting.MONTHS[m]}</b>"]
        for key, words in (("sow", "Sow outside"), ("plant", "Plant out"), ("indoors", "Start indoors")):
            if todo[key]:
                parts.append(f"{words}: " + ", ".join(todo[key]))
        if len(parts) == 1:
            parts.append("Nothing on this list goes in the ground this month here — a time for planning, "
                         "mending and preserving.")
        self.month_box.setText("<br>".join(parts))

    def _ask(self):
        m = planting.MONTHS[date.today().month - 1]
        self.ask.emit("farming", f"What should I sow and plant in {m} where I am, and how?")
