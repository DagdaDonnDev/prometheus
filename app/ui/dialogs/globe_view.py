"""
The world as a globe (the Map screen's "Globe" view).

Drawn from the medium-detail world built into the app
(assets/map/world_50m.json.gz), so it works before any map data is
downloaded. Drag to turn it, wheel or +/− to zoom, click a spot for what's
there (same panel as the flat map).

Speed: each layer is projected in one go (numpy), rounded to whole screen
pixels with repeats dropped, and handed to Qt as ONE path built from bytes
(QDataStream) — not point by point. 124,000 points took ~120 ms a frame
that way; now a few ms, so turning it is smooth.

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
from PySide6.QtCore import QByteArray, QDataStream, QIODevice, QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from ui import theme

WORLD = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "assets", "map", "world_50m.json.gz")
_layers = None


def _joined(rings):
    """Every ring of a layer end to end: (lon, lat radians, True where a ring starts)."""
    if not rings:
        return np.zeros((0, 2)), np.zeros(0, dtype=bool)
    pts = np.concatenate(rings)
    starts = np.zeros(len(pts), dtype=bool)
    starts[np.cumsum([0] + [len(r) for r in rings[:-1]])] = True
    return pts, starts


_joined_cache = {}


def joined_layer(name: str):
    if name not in _joined_cache:
        if name == "grid":
            lines = []
            lats = np.radians(np.arange(-90, 90.5, 2.0))
            lons = np.radians(np.arange(-180, 180.5, 2.0))
            for lo in range(-180, 180, 15):
                lines.append(np.column_stack([np.full_like(lats, math.radians(lo)), lats]))
            for la in range(-75, 90, 15):
                lines.append(np.column_stack([lons, np.full_like(lons, math.radians(la))]))
            _joined_cache[name] = _joined(lines)
        else:
            _joined_cache[name] = _joined(world_layers().get(name, []))
    return _joined_cache[name]


def path_from(xs, ys, move) -> QPainterPath:
    """A QPainterPath from numpy in one go: Qt reads it from bytes laid out as
    it writes paths (count; per point a type — 0 move, 1 line — and x, y;
    then the fill rule), so no Python loop over the points."""
    n = len(xs)
    path = QPainterPath()
    if n == 0:
        return path
    rec = np.empty(n, dtype=[("c", ">i4"), ("x", ">f8"), ("y", ">f8")])
    rec["c"] = np.where(move, 0, 1)
    rec["x"] = xs
    rec["y"] = ys
    data = (np.array([n], dtype=">i4").tobytes() + rec.tobytes()
            + np.array([0, 1], dtype=">i4").tobytes())      # start of the last subpath, fill rule: winding
    buf = QByteArray(data)                    # kept alive while Qt reads it (a temporary crashed)
    stream = QDataStream(buf, QIODevice.ReadOnly)
    stream >> path
    return path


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
    location_clicked = Signal(float, float)       # lat, lon of a spot clicked on the globe

    def __init__(self, style: str = "solid", parent=None):
        super().__init__(parent)
        self.setObjectName("globe")
        self.style_name = style                  # "solid" or "wireframe"
        self.lat0, self.lon0 = 30.0, -10.0       # what's facing you, degrees
        self.zoom = 1.0
        self.marker = None                       # (lat, lon) picked
        self._drag = None
        self.setMinimumSize(200, 200)
        self.setCursor(Qt.OpenHandCursor)
        theme.state.changed.connect(self.update)

    def face(self, lat: float, lon: float):
        self.lat0, self.lon0 = lat, lon
        self.update()

    def set_marker(self, lat: float, lon: float):
        self.marker = (lat, lon)
        self.update()

    def _geometry(self):
        w, h = self.width(), self.height()
        return min(w, h) * 0.44 * self.zoom, w / 2, h / 2

    # ── Projection (orthographic: how a ball looks from far away) ──────────

    def _project(self, lonlat: np.ndarray, r: float, cx: float, cy: float):
        lon, lat = lonlat[:, 0], lonlat[:, 1]
        la0, lo0 = math.radians(self.lat0), math.radians(self.lon0)
        cos_lat = np.cos(lat)
        cos_dlon = np.cos(lon - lo0)
        cosc = math.sin(la0) * np.sin(lat) + math.cos(la0) * cos_lat * cos_dlon
        x = cos_lat * np.sin(lon - lo0)
        y = math.cos(la0) * np.sin(lat) - math.sin(la0) * cos_lat * cos_dlon
        # Points round the back are pushed onto the edge, so shapes close along it
        behind = cosc < 0
        if behind.any():
            n = np.hypot(x, y)
            n[n == 0] = 1
            x = np.where(behind, x / n, x)
            y = np.where(behind, y / n, y)
        return cx + r * x, cy - r * y, cosc

    def lat_lon_at(self, sx: float, sy: float):
        """The spot under a screen point (inverse projection), or None off the globe."""
        r, cx, cy = self._geometry()
        dx, dy = (sx - cx) / r, -(sy - cy) / r
        rho = math.hypot(dx, dy)
        if rho > 1:
            return None
        la0, lo0 = math.radians(self.lat0), math.radians(self.lon0)
        if rho == 0:
            return self.lat0, self.lon0
        c = math.asin(rho)
        lat = math.asin(math.cos(c) * math.sin(la0) + dy * math.sin(c) * math.cos(la0) / rho)
        lon = lo0 + math.atan2(dx * math.sin(c), rho * math.cos(la0) * math.cos(c) - dy * math.sin(la0) * math.sin(c))
        return math.degrees(lat), (math.degrees(lon) + 540) % 360 - 180

    def _lines(self, name: str, r, cx, cy, pixel: float) -> QPainterPath:
        """A line layer: only the stretches facing you, one path."""
        pts, starts = joined_layer(name)
        if not len(pts):
            return QPainterPath()
        xs, ys, cosc = self._project(pts, r, cx, cy)
        front = cosc >= 0
        # Step 1: a new stroke wherever a line starts or comes round the edge
        move = starts.copy()
        move[1:] |= ~front[:-1]
        # Step 2: whole pixels, repeats dropped (a ring's start is always kept)
        qx, qy = np.round(xs / pixel), np.round(ys / pixel)
        same = np.zeros(len(xs), dtype=bool)
        same[1:] = (qx[1:] == qx[:-1]) & (qy[1:] == qy[:-1])
        keep = front & (~same | move)
        # A stroke of one point draws nothing: fine
        return path_from(xs[keep], ys[keep], move[keep])

    def _areas(self, name: str, r, cx, cy, pixel: float) -> QPainterPath:
        """A filled layer (land, lakes): each ring closed, the back pushed onto the edge."""
        pts, starts = joined_layer(name)
        if not len(pts):
            return QPainterPath()
        xs, ys, cosc = self._project(pts, r, cx, cy)
        # Rings wholly round the back are left out
        ring_id = np.cumsum(starts) - 1
        seen = np.bincount(ring_id, weights=(cosc >= 0).astype(float), minlength=ring_id[-1] + 1) > 0
        visible = seen[ring_id]
        qx, qy = np.round(xs / pixel), np.round(ys / pixel)
        same = np.zeros(len(xs), dtype=bool)
        same[1:] = (qx[1:] == qx[:-1]) & (qy[1:] == qy[:-1])
        keep = visible & (~same | starts)
        path = path_from(xs[keep], ys[keep], starts[keep])
        path.setFillRule(Qt.OddEvenFill)
        return path

    # ── Drawing ────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.color("bg")))
        r, cx, cy = self._geometry()
        wire = self.style_name == "wireframe"
        pixel = 2.0 if self._drag and self._drag[3] else 1.0      # coarser while turning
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
        p.setPen(QPen(QColor(theme.color("line_strong" if wire else "line")), 0.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(self._lines("grid", r, cx, cy, pixel))

        # Step 3: land — filled (solid) or outlined (wireframe)
        dark = theme.THEME_INFO[theme.state.name]["base"] == "dark"
        if wire:
            p.setPen(QPen(QColor(theme.color("accent")), 1.0))
            p.drawPath(self._lines("land", r, cx, cy, pixel))
        else:
            land = theme.map_color("land").lighter(150) if dark else theme.map_color("land")
            p.fillPath(self._areas("land", r, cx, cy, pixel), land)
            # Step 4: lakes
            p.fillPath(self._areas("lakes", r, cx, cy, pixel), theme.map_color("lake"))
        # Step 5: rivers and borders
        p.setPen(QPen(theme.map_color("river") if not wire else QColor(theme.branch(2)), 0.7))
        p.drawPath(self._lines("rivers", r, cx, cy, pixel))
        p.setPen(QPen(QColor(theme.color("text_faint")), 0.6, Qt.DashLine))
        p.drawPath(self._lines("borders", r, cx, cy, pixel))
        p.restore()

        # Step 6: the edge, and a soft light from the top left (solid only)
        if not wire:
            shine = QRadialGradient(QPointF(cx - r * 0.4, cy - r * 0.45), r * 1.1)
            shine.setColorAt(0.0, QColor(255, 255, 255, 30 if dark else 14))
            shine.setColorAt(0.5, QColor(255, 255, 255, 0))
            shine.setColorAt(1.0, QColor(0, 0, 0, 90 if dark else 55))
            p.fillPath(disc, QBrush(shine))
        p.setPen(QPen(QColor(theme.color("accent" if wire else "line_strong")), 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r, r)

        # Step 7: the spot picked (when it's on this side)
        if self.marker:
            lat, lon = self.marker
            xs, ys, cosc = self._project(np.radians([[lon, lat]]), r, cx, cy)
            if cosc[0] >= 0:
                p.setPen(QPen(QColor(theme.color("bg")), 2))
                p.setBrush(QColor(theme.color("accent")))
                p.drawEllipse(QPointF(xs[0], ys[0]), 7, 7)
                p.setBrush(QColor(theme.color("bg")))
                p.drawEllipse(QPointF(xs[0], ys[0]), 2.5, 2.5)
        p.end()

    # ── Turning, zooming, picking a spot ──────────────────────────────────

    def mousePressEvent(self, e):
        self._drag = (e.position(), self.lat0, self.lon0, False)
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag:
            start, la, lo, _ = self._drag
            r = self._geometry()[0]
            d = e.position() - start
            if abs(d.x()) + abs(d.y()) > 3:
                self._drag = (start, la, lo, True)
                self.lon0 = (lo - math.degrees(d.x() / r) + 540) % 360 - 180
                self.lat0 = max(-89.0, min(89.0, la + math.degrees(d.y() / r)))
                self.update()

    def mouseReleaseEvent(self, e):
        moved = self._drag and self._drag[3]
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)
        if moved:
            self.update()                       # full detail again
            return
        spot = self.lat_lon_at(e.position().x(), e.position().y())
        if spot:
            self.set_marker(*spot)
            self.location_clicked.emit(*spot)

    def wheelEvent(self, e):
        self.zoom = max(0.6, min(4.0, self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
        self.update()
