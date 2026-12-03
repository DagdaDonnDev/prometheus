"""
The world as a globe (the Map screen's "Globe" view).

Drawn from the medium-detail world built into the app
(assets/map/world_50m.json.gz), so it works before any map data is
downloaded. Drag to turn it, wheel or +/− to zoom.

Two looks (Settings → Appearance → Globe):
  solid      sea and land in the map's colours, lit from the top left
  wireframe  just lines: the grid of latitude and longitude, coastlines,
             rivers and borders, on the theme's background
"""

import gzip
import json
import math
import os

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from ui import theme

WORLD = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "assets", "map", "world_50m.json.gz")
_layers = None


def world_layers():
    """{layer: [array of (lon, lat) radians per ring/line]} — decoded once."""
    global _layers
    if _layers is None:
        with gzip.open(WORLD, "rt", encoding="utf-8") as f:
            data = json.load(f)
        step = data["step"]
        _layers = {}
        for name, rings in data["layers"].items():
            out = []
            for flat in rings:
                a = np.cumsum(np.array(flat, dtype=np.float64).reshape(-1, 2), axis=0) * step
                out.append(np.radians(a))
            _layers[name] = out
    return _layers


class GlobeWidget(QWidget):
    def __init__(self, style: str = "solid", parent=None):
        super().__init__(parent)
        self.setObjectName("globe")
        self.style_name = style                  # "solid" or "wireframe"
        self.lat0, self.lon0 = 30.0, -10.0       # what's facing you, degrees
        self.zoom = 1.0
        self._drag = None
        self.setMinimumSize(200, 200)
        self.setCursor(Qt.OpenHandCursor)
        theme.state.changed.connect(self.update)

    def face(self, lat: float, lon: float):
        self.lat0, self.lon0 = lat, lon
        self.update()

    # ── Projection (orthographic: how a ball looks from far away) ──────────

    def _project(self, lonlat: np.ndarray, r: float, cx: float, cy: float):
        lon, lat = lonlat[:, 0], lonlat[:, 1]
        la0, lo0 = math.radians(self.lat0), math.radians(self.lon0)
        cosc = math.sin(la0) * np.sin(lat) + math.cos(la0) * np.cos(lat) * np.cos(lon - lo0)
        x = np.cos(lat) * np.sin(lon - lo0)
        y = math.cos(la0) * np.sin(lat) - math.sin(la0) * np.cos(lat) * np.cos(lon - lo0)
        # Points round the back are pushed onto the edge, so shapes close along it
        behind = cosc < 0
        if behind.any():
            n = np.hypot(x, y)
            n[n == 0] = 1
            x = np.where(behind, x / n, x)
            y = np.where(behind, y / n, y)
        return cx + r * x, cy - r * y, cosc

    def _path(self, xs, ys, closed: bool) -> QPainterPath:
        path = QPainterPath(QPointF(xs[0], ys[0]))
        for x, y in zip(xs[1:], ys[1:]):
            path.lineTo(x, y)
        if closed:
            path.closeSubpath()
        return path

    # ── Drawing ────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.color("bg")))
        r = min(w, h) * 0.44 * self.zoom
        cx, cy = w / 2, h / 2
        wire = self.style_name == "wireframe"
        layers = world_layers()
        disc = QPainterPath()
        disc.addEllipse(QPointF(cx, cy), r, r)

        # Step 1: the sea (solid) or just the outline (wireframe)
        if not wire:
            sea = QRadialGradient(QPointF(cx - r * 0.35, cy - r * 0.35), r * 1.4)
            sea.setColorAt(0.0, theme.map_color("ocean").lighter(125))
            sea.setColorAt(1.0, theme.map_color("ocean").darker(140))
            p.fillPath(disc, QBrush(sea))
        p.save()
        p.setClipPath(disc)

        # Step 2: the grid of latitude and longitude every 15°
        grid = QPen(QColor(theme.color("line_strong" if wire else "line")), 0.8)
        p.setPen(grid)
        p.setBrush(Qt.NoBrush)
        lats = np.radians(np.arange(-90, 90.5, 2.0))
        lons = np.radians(np.arange(-180, 180.5, 2.0))
        for lo in range(-180, 180, 15):
            pts = np.column_stack([np.full_like(lats, math.radians(lo)), lats])
            self._draw_visible(p, pts, r, cx, cy)
        for la in range(-75, 90, 15):
            pts = np.column_stack([lons, np.full_like(lons, math.radians(la))])
            self._draw_visible(p, pts, r, cx, cy)

        # Step 3: land — filled (solid) or outlined (wireframe)
        coast = QPen(QColor(theme.color("accent")) if wire else QColor(theme.map_color("border")), 1.0)
        dark = theme.THEME_INFO[theme.state.name]["base"] == "dark"
        land = theme.map_color("land").lighter(150) if dark else theme.map_color("land")
        for ring in layers.get("land", []):
            xs, ys, cosc = self._project(ring, r, cx, cy)
            if (cosc < 0).all():
                continue
            path = self._path(xs, ys, closed=True)
            if wire:
                p.setPen(coast)
                p.setBrush(Qt.NoBrush)
                self._draw_visible(p, ring, r, cx, cy)
            else:
                p.setPen(Qt.NoPen)
                p.fillPath(path, land)
        # Step 4: lakes, rivers, borders
        if not wire:
            for ring in layers.get("lakes", []):
                xs, ys, cosc = self._project(ring, r, cx, cy)
                if not (cosc < 0).all():
                    p.fillPath(self._path(xs, ys, True), theme.map_color("lake"))
        p.setPen(QPen(theme.map_color("river") if not wire else QColor(theme.branch(2)), 0.7))
        for line in layers.get("rivers", []):
            self._draw_visible(p, line, r, cx, cy)
        p.setPen(QPen(QColor(theme.color("text_faint")), 0.6, Qt.DashLine))
        for line in layers.get("borders", []):
            self._draw_visible(p, line, r, cx, cy)
        p.restore()

        # Step 5: the edge, and a soft light from the top left (solid only)
        if not wire:
            shine = QRadialGradient(QPointF(cx - r * 0.4, cy - r * 0.45), r * 1.1)
            shine.setColorAt(0.0, QColor(255, 255, 255, 30 if dark else 14))
            shine.setColorAt(0.5, QColor(255, 255, 255, 0))
            shine.setColorAt(1.0, QColor(0, 0, 0, 90 if dark else 55))
            p.fillPath(disc, QBrush(shine))
        p.setPen(QPen(QColor(theme.color("accent" if wire else "line_strong")), 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.end()

    def _draw_visible(self, p: QPainter, pts: np.ndarray, r, cx, cy):
        """A line, drawn only where it faces you (each front stretch on its own)."""
        xs, ys, cosc = self._project(pts, r, cx, cy)
        front = cosc >= 0
        if not front.any():
            return
        start = None
        for i, f in enumerate(np.append(front, False)):
            if f and start is None:
                start = i
            elif not f and start is not None:
                if i - start >= 2:
                    p.drawPath(self._path(xs[start:i], ys[start:i], False))
                start = None

    # ── Turning and zooming ────────────────────────────────────────────────

    def mousePressEvent(self, e):
        self._drag = (e.position(), self.lat0, self.lon0)
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag:
            start, la, lo = self._drag
            r = min(self.width(), self.height()) * 0.44 * self.zoom
            d = e.position() - start
            self.lon0 = (lo - math.degrees(d.x() / r) + 540) % 360 - 180
            self.lat0 = max(-89.0, min(89.0, la + math.degrees(d.y() / r)))
            self.update()

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, e):
        self.zoom = max(0.6, min(4.0, self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
        self.update()
