"""
Sun compass (owner, 2026-12-04): which way is north from where the sun is,
right now, at this spot — no compass needed.

Step 1: core/app/sky.sun_position(now, lat, lon) → bearing and height
Step 2: a dial with N E S W and the sun on it at its bearing; hold the screen
        flat and turn it until the sun on the dial points at the real sun —
        the N on the dial then points north
Step 3: a line in words; at night, the stars instead (the Plough to the
        North Star in the north, the Southern Cross in the south)
"""

import math
from datetime import datetime, timezone

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from core.app import sky, waypoints
from ui import theme


def sun_words(lat: float, lon: float, when: datetime = None):
    """(the sun's bearing or None at night, a line in words)."""
    when = when or datetime.now(timezone.utc)
    s = sky.sun_position(when, lat, lon)
    if s.elevation < -0.83:
        stars = ("The sun is down. Find the Plough (Big Dipper): the two stars at the end of its bowl point "
                 "to the North Star — that's north." if lat >= 0 else
                 "The sun is down. Find the Southern Cross: follow its long arm about four and a half "
                 "times its length — straight below that point is south.")
        return None, stars
    side = "north" if lat < 0 else "south"
    return s.azimuth, (f"The sun is at {s.azimuth:.0f}° ({waypoints.toward(s.azimuth)}), {s.elevation:.0f}° up. "
                       f"Turn the dial until its sun points at the real sun: N is then north. Around midday the "
                       f"sun is due {side}.")


class SunDial(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(96, 96)
        self.azimuth = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = min(self.width(), self.height()) / 2 - 12
        p.setPen(QPen(QColor(theme.color("line_strong")), 1.5))
        p.setBrush(QColor(theme.color("card")))
        p.drawEllipse(c, r, r)
        f = theme.qfont("caption", bold=True)
        p.setFont(f)
        for deg, letter in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
            a = math.radians(deg)
            pt = QPointF(c.x() + math.sin(a) * (r + 7), c.y() - math.cos(a) * (r + 7))
            p.setPen(QColor(theme.color("text" if letter == "N" else "text_muted")))
            p.drawText(QRectF(pt.x() - 8, pt.y() - 8, 16, 16), Qt.AlignCenter, letter)
        # north needle
        p.setPen(QPen(QColor(theme.color("text")), 2))
        p.drawLine(c, QPointF(c.x(), c.y() - r + 4))
        if self.azimuth is not None:
            a = math.radians(self.azimuth)
            sun = QPointF(c.x() + math.sin(a) * (r - 10), c.y() - math.cos(a) * (r - 10))
            p.setPen(QPen(QColor(theme.color("accent")), 1.5, Qt.DashLine))
            p.drawLine(c, sun)
            p.setPen(QPen(QColor(theme.color("bg")), 1.5))
            p.setBrush(QColor(theme.color("accent")))
            p.drawEllipse(sun, 7, 7)
        p.end()


class SunCompass(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        self.dial = SunDial()
        h.addWidget(self.dial, 0, Qt.AlignTop)
        self.words = QLabel()
        self.words.setObjectName("infoValue")
        self.words.setWordWrap(True)
        h.addWidget(self.words, 1)

    def show_for(self, lat: float, lon: float, when: datetime = None):
        az, words = sun_words(lat, lon, when)
        self.dial.azimuth = az
        self.dial.update()
        self.words.setText(words)
