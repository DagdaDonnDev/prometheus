"""
Tools › Night sky (roadmap item 8): what's up in the sky where you are —
a round sky chart (the middle is straight overhead, the edge the horizon, north
at the top, east on the LEFT as when you look up), the list in words, and how
to find north (or south) by the stars. Now, or a few hours on.
"""

from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from core.app import stars
from ui import theme

LISTED = 14                   # how many the list names (and the chart labels)


class SkyChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.bodies = []
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_bodies(self, bodies):
        self.bodies = bodies
        self.update()

    def heightForWidth(self, w):
        return w

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height()) - 40
        c = QPointF(self.width() / 2, self.height() / 2)
        r = side / 2
        line = QColor(theme.color("line_strong"))
        faint = QColor(theme.color("line"))
        text = QColor(theme.color("text"))
        muted = QColor(theme.color("text_muted"))
        # Step 1: the sky disc, 30° and 60° rings, the compass points
        p.setBrush(QColor(theme.color("card")))
        p.setPen(QPen(line, 1.5))
        p.drawEllipse(c, r, r)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(faint, 1, Qt.DashLine))
        for alt in (30, 60):
            rr = r * (90 - alt) / 90
            p.drawEllipse(c, rr, rr)
        p.setFont(theme.qfont("small", bold=True))
        p.setPen(muted)
        for label, az in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
            pt = self._point(c, r + 14, az, 0)
            p.drawText(QRectF(pt.x() - 10, pt.y() - 9, 20, 18), Qt.AlignCenter, label)
        # Step 2: each body — bigger dot for brighter; planets and the moon get a
        # ring round them (shape, not colour: the night theme is all red). The
        # same ones the list names are labelled.
        p.setFont(theme.qfont("caption"))
        for i, b in enumerate(self.bodies):
            pt = self._point(c, r, b.az, b.alt)
            size = max(2.5, min(9.0, 5.5 - b.mag * 1.2)) if b.kind != "moon" else 10
            p.setPen(Qt.NoPen)
            p.setBrush(text)
            p.drawEllipse(pt, size / 2, size / 2)
            if b.kind in ("planet", "moon"):
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(text, 1.2))
                p.drawEllipse(pt, size / 2 + 4, size / 2 + 4)
            if i < LISTED or b.name == "Polaris":
                p.setPen(muted)
                p.drawText(QPointF(pt.x() + size / 2 + 6, pt.y() + 4), b.name)
        p.end()

    @staticmethod
    def _point(c: QPointF, r: float, az: float, alt: float) -> QPointF:
        """Middle = overhead, edge = horizon; north up, east LEFT (looking up at the sky)."""
        import math
        d = r * (90 - max(0.0, alt)) / 90
        a = math.radians(az)
        return QPointF(c.x() - d * math.sin(a), c.y() - d * math.cos(a))


class SkyPanel(QWidget):
    def __init__(self, here, parent=None):
        super().__init__(parent)
        self.here = here
        from ui.panels.tools_page import _Answer, _page
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        page, v = _page("Night sky", "telescope")
        lay.addWidget(page)
        top = QHBoxLayout()
        self.when = QComboBox()
        for label, hours in (("Now", 0), ("In 1 hour", 1), ("In 2 hours", 2), ("In 4 hours", 4),
                             ("In 6 hours", 6)):
            self.when.addItem(label, hours)
        self.when.currentIndexChanged.connect(self.refresh)
        top.addWidget(QLabel("Sky for"))
        top.addWidget(self.when)
        top.addStretch()
        v.addLayout(top)
        self.out = _Answer()
        v.addWidget(self.out)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.chart = SkyChart()
        row.addWidget(self.chart, 3)
        self.list = QLabel()
        self.list.setWordWrap(True)
        self.list.setAlignment(Qt.AlignTop)
        self.list.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.list, 2)
        v.addLayout(row, 1)
        how = QLabel("The chart is the sky as you look up: the middle is straight overhead, the edge the "
                     "horizon, north at the top and east on the left. Planets and the moon have a ring round them "
                     "(they shine steadily — stars twinkle). Worked out on this device from the time and where you are.")
        how.setObjectName("infoLabel")
        how.setWordWrap(True)
        v.addWidget(how)
        theme.fit_controls(self)
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def refresh(self):
        p = self.here.point()
        if not p:
            self.out.show("Set where you are first", "On the Map, tap your spot and choose \"This is where I am\".")
            self.chart.set_bodies([])
            self.list.setText("")
            return
        when = datetime.now(timezone.utc) + timedelta(hours=self.when.currentData() or 0)
        lat, lon = p
        bodies = stars.whats_up(when, lat, lon)
        self.chart.set_bodies(bodies)
        dark = stars.darkness(when, lat, lon)
        head = {"day": "The sun is up — only the moon and Venus may show. Pick a later time.",
                "twilight": "Twilight — the brightest show first.",
                "dark": f"{len(bodies)} bright things in the sky."}[dark]
        self.out.show(head, stars.find_south_pole_or_north(when, lat, lon))
        lines = []
        for b in bodies[:LISTED]:
            extra = f" · {b.hint}" if b.hint else ""
            lines.append(f"<b>{b.name}</b> — {b.toward()}, {b.alt:.0f}° up<br>"
                         f"<span>{b.kind}{extra}</span>")
        self.list.setText("<br><br>".join(lines) if lines else "Nothing bright above the horizon.")
