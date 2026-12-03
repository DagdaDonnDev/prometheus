"""
The world as a globe (the Map screen's "Globe" view).

Drawn from the medium-detail world built into the app
(assets/map/world_50m.json.gz), so it works before any map data is
downloaded. Drag to turn it, wheel or +/− to zoom, click a spot for what's
there (same panel as the flat map).

Speed: each layer is projected in one go (numpy), rounded to whole screen
pixels with repeats dropped (2 px while dragging), and only the strokes
facing you are built — 124,000 points become a few thousand. ~120 ms a
frame before; see the test for today's figure.

Two looks (Settings → Appearance → Globe):
  solid      sea and land in the map's colours, lit from the top left
  wireframe  just lines: the grid of latitude and longitude, coastlines,
             rivers and borders, on the theme's background
"""

import gzip
import json
import math
import os
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QWidget

from ui import theme

WORLD = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                     "assets", "map", "world_50m.json.gz")
_layers = None


class Joined:
    """Every ring of a layer end to end, ready to turn quickly:
      unit   each point as a unit vector on the sphere (worked out once — a
             frame then needs only multiplications, no trigonometry)
      starts True where a ring starts; first = those indices; ring = which
             ring each point is in
      cap_centre / cap_cos  a cap round each ring, so rings out of view are
             skipped before any point is projected"""

    def __init__(self, rings):
        if not rings:
            rings = [np.zeros((0, 2))]
        pts = np.concatenate(rings) if len(rings) > 1 else rings[0]
        self.n = len(pts)
        lon, lat = pts[:, 0], pts[:, 1]
        cl = np.cos(lat)
        self.unit = np.column_stack([cl * np.cos(lon), cl * np.sin(lon), np.sin(lat)])
        self.starts = np.zeros(self.n, dtype=bool)
        lengths = [len(r) for r in rings if len(r)]
        self.first = np.cumsum([0] + lengths[:-1]).astype(int) if lengths else np.zeros(0, int)
        if self.n:
            self.starts[self.first] = True
        self.ring = np.cumsum(self.starts) - 1
        if self.n:
            centre = np.add.reduceat(self.unit, self.first, axis=0)
            centre /= np.maximum(np.linalg.norm(centre, axis=1, keepdims=True), 1e-12)
            self.cap_centre = centre
            dots = np.einsum("ij,ij->i", self.unit, centre[self.ring])
            self.cap_cos = np.minimum.reduceat(dots, self.first)      # cos of the cap's angular radius
        else:
            self.cap_centre = np.zeros((0, 3))
            self.cap_cos = np.zeros(0)


def _joined(rings):
    return Joined(rings)


_joined_cache = {}
_fine = {"rings": None, "started": False}
FINE_LAYERS = {"land": "ne_10m_land", "lakes": "ne_10m_lakes",
               "rivers": "ne_10m_rivers_lake_centerlines", "borders": "ne_10m_admin_0_boundary_lines_land"}


def fine_available() -> bool:
    from core.app.map_layers import MAP_DIR
    return (Path(MAP_DIR) / "vector" / "ne_10m_land.geojson").exists()


def load_fine():
    """The fine (1:10m) outlines the map download fetched, as lon/lat radians
    per ring — read once, on a background thread (a few seconds)."""
    from core.app.map_layers import MAP_DIR
    out = {}
    for name, stem in FINE_LAYERS.items():
        path = Path(MAP_DIR) / "vector" / f"{stem}.geojson"
        rings = []
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            for feature in data.get("features", []):
                geom = feature.get("geometry") or {}
                kind, coords = geom.get("type"), geom.get("coordinates") or []
                parts = (coords if kind in ("Polygon", "MultiLineString") else
                         [r for poly in coords for r in poly] if kind == "MultiPolygon" else
                         [coords] if kind == "LineString" else [])
                for ring in parts:
                    arr = np.radians(np.array([pt[:2] for pt in ring], dtype=np.float64))
                    if len(arr) >= 2:
                        rings.append(arr)
        out[name] = rings
    _fine["rings"] = out


def joined_layer(name: str, fine: bool = False):
    if fine and _fine["rings"] is not None and name in _fine["rings"]:
        key = ("fine", name)
        if key not in _joined_cache:
            _joined_cache[key] = _joined(_fine["rings"][name])
        return _joined_cache[key]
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


def _angle_cos_sum(cos_a, cos_b):
    """cos(a + b) from cos a and cos b (angles 0…π)."""
    sin_a = np.sqrt(np.clip(1 - cos_a ** 2, 0, 1))
    sin_b = np.sqrt(np.clip(1 - cos_b ** 2, 0, 1))
    return cos_a * cos_b - sin_a * sin_b


def path_from(xs, ys, move) -> QPainterPath:
    """A QPainterPath from numpy points: a new stroke wherever `move` is True.
    Built with plain Qt calls, one polygon per stroke. (A faster trick that
    handed Qt the path as raw bytes crashed the app on the owner's Qt — the
    byte layout isn't fixed between versions — so it's gone.)"""
    path = QPainterPath()
    n = len(xs)
    if n == 0:
        return path
    cuts = np.flatnonzero(move)
    if not len(cuts) or cuts[0] != 0:
        cuts = np.concatenate([[0], cuts])
    bounds = list(cuts) + [n]
    xl, yl = xs.tolist(), ys.tolist()
    for a, b in zip(bounds[:-1], bounds[1:]):
        if b - a < 2:
            continue
        path.addPolygon(QPolygonF([QPointF(x, y) for x, y in zip(xl[a:b], yl[a:b])]))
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


MAX_ZOOM = 40.0            # owner, 2026-12-03: "any way we can zoom more on the globe?"
FINE_ZOOM = 6.0            # from here the fine outlines (if downloaded) replace the built-in ones


class GlobeWidget(QWidget):
    location_clicked = Signal(float, float)       # lat, lon of a spot clicked on the globe
    _fine_loaded = Signal()

    def __init__(self, style: str = "solid", parent=None):
        super().__init__(parent)
        self.setObjectName("globe")
        self.style_name = style                  # "solid" or "wireframe"
        self.layers_shown = {}                           # layer key → shown (the Map screen's switches)
        self.lat0, self.lon0 = 30.0, -10.0       # what's facing you, degrees
        self.zoom = 1.0
        self.marker = None                       # (lat, lon) picked
        self._drag = None
        self.setMinimumSize(200, 200)
        self.setCursor(Qt.OpenHandCursor)
        theme.state.changed.connect(self.update)
        self._fine_loaded.connect(self.update)

    def _use_fine(self) -> bool:
        """Close in: the fine outlines — loaded the first time they're wanted."""
        if self.zoom < FINE_ZOOM or not fine_available():
            return False
        if _fine["rings"] is None:
            if not _fine["started"]:
                _fine["started"] = True
                threading.Thread(target=lambda: (load_fine(), self._fine_loaded.emit()), daemon=True).start()
            return False
        return True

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

    def _project_layer(self, name: str, r, cx, cy):
        """(xs, ys, cosc, starts, ring, first-of-kept-rings) for the rings that can
        be in view — dot products with the view's centre / east / north."""
        j = joined_layer(name, self._use_fine())
        if not j.n:
            return None
        la0, lo0 = math.radians(self.lat0), math.radians(self.lon0)
        centre = np.array([math.cos(la0) * math.cos(lo0), math.cos(la0) * math.sin(lo0), math.sin(la0)])
        east = np.array([-math.sin(lo0), math.cos(lo0), 0.0])
        north = np.array([-math.sin(la0) * math.cos(lo0), -math.sin(la0) * math.sin(lo0), math.cos(la0)])
        # Step 1: how far round the ball the screen reaches; rings whose cap is
        # further than that from the middle can't show
        reach = math.hypot(self.width(), self.height()) / 2 / r
        view_cos = math.cos(math.asin(reach)) if reach < 1 else 0.0       # 90° once the whole disc shows
        ring_ok = (j.cap_centre @ centre) >= _angle_cos_sum(np.full(len(j.cap_cos), view_cos), j.cap_cos) - 0.02
        if reach >= 1:
            ring_ok[:] = True
        sel = ring_ok[j.ring]
        unit = j.unit[sel]
        x, y, cosc = unit @ east, unit @ north, unit @ centre
        # Step 2: points round the back are pushed onto the edge, so shapes close along it
        behind = cosc < 0
        if behind.any():
            nrm = np.hypot(x, y)
            nrm[nrm == 0] = 1
            x = np.where(behind, x / nrm, x)
            y = np.where(behind, y / nrm, y)
        return cx + r * x, cy - r * y, cosc, j.starts[sel], j.ring[sel]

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

    def _on_screen(self, xs, ys, margin: float = 40.0):
        return (xs > -margin) & (xs < self.width() + margin) & (ys > -margin) & (ys < self.height() + margin)

    def _lines(self, name: str, r, cx, cy, pixel: float) -> QPainterPath:
        """A line layer: only the stretches facing you and on screen, one path."""
        got = self._project_layer(name, r, cx, cy)
        if got is None or not len(got[0]):
            return QPainterPath()
        xs, ys, cosc, starts, _ = got
        shown = (cosc >= 0) & self._on_screen(xs, ys)
        # Step 1: a new stroke wherever a line starts, or comes back after a hidden stretch
        move = starts.copy()
        move[1:] |= ~shown[:-1]
        # Step 2: whole pixels, repeats dropped (a stroke's start is always kept)
        qx, qy = np.round(xs / pixel), np.round(ys / pixel)
        same = np.zeros(len(xs), dtype=bool)
        same[1:] = (qx[1:] == qx[:-1]) & (qy[1:] == qy[:-1])
        keep = shown & (~same | move)
        # A stroke of one point draws nothing: fine
        return path_from(xs[keep], ys[keep], move[keep])

    def _areas(self, name: str, r, cx, cy, pixel: float) -> QPainterPath:
        """A filled layer (land, lakes): each ring closed, the back pushed onto
        the edge. Rings wholly round the back, or wholly off screen, are left
        out (a ring bigger than the screen is kept — its inside may fill it)."""
        got = self._project_layer(name, r, cx, cy)
        if got is None or not len(got[0]):
            return QPainterPath()
        xs, ys, cosc, starts, _ = got
        first = np.flatnonzero(starts)
        ring_id = np.cumsum(starts) - 1
        seen = np.bincount(ring_id, weights=(cosc >= 0).astype(float), minlength=len(first)) > 0
        x0, x1 = np.minimum.reduceat(xs, first), np.maximum.reduceat(xs, first)
        y0, y1 = np.minimum.reduceat(ys, first), np.maximum.reduceat(ys, first)
        overlaps = (x1 >= 0) & (x0 <= self.width()) & (y1 >= 0) & (y0 <= self.height())
        visible = (seen & overlaps)[ring_id]
        qx, qy = np.round(xs / pixel), np.round(ys / pixel)
        same = np.zeros(len(xs), dtype=bool)
        same[1:] = (qx[1:] == qx[:-1]) & (qy[1:] == qy[:-1])
        keep = visible & (~same | starts)
        # A huge ring mostly off screen (a continent, zoomed in): trimmed to just
        # past the screen edges (map_layers.trim_to_box, as the flat map's tiles
        # do) so it isn't built point by point all the way round
        big = [k for k in np.flatnonzero(seen & overlaps)
               if (first[k + 1] if k + 1 < len(first) else len(xs)) - first[k] > 400
               and not (x0[k] >= -50 and x1[k] <= self.width() + 50
                        and y0[k] >= -50 and y1[k] <= self.height() + 50)]
        if not big:
            path = path_from(xs[keep], ys[keep], starts[keep])
        else:
            from core.app.map_layers import trim_to_box
            path = QPainterPath()
            big_set = set(big)
            small = keep & ~np.isin(ring_id, big)
            path.addPath(path_from(xs[small], ys[small], starts[small]))
            m = 60.0
            for k in big_set:
                a = first[k]
                b = first[k + 1] if k + 1 < len(first) else len(xs)
                ring = np.column_stack([xs[a:b], ys[a:b]])
                ring = ring[keep[a:b]]
                if len(ring) < 3:
                    continue
                cut = trim_to_box(ring, -m, -m, self.width() + m, self.height() + m, pixel=pixel)
                if len(cut) >= 3:
                    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in cut.tolist()]))
        path.setFillRule(Qt.OddEvenFill)
        return path

    # ── Drawing ────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.color("bg")))
        r, cx, cy = self._geometry()
        wire = self.style_name == "wireframe"
        pixel = 3.0 if self._drag and self._drag[3] else 1.5      # coarser while turning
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
        # Step 4: lakes — filled, or outlined in the wireframe
        shown = lambda key: self.layers_shown.get(key, True)
        if shown("lakes"):
            if wire:
                p.setPen(QPen(QColor(theme.branch(2)), 0.7))
                p.drawPath(self._lines("lakes", r, cx, cy, pixel))
            else:
                p.fillPath(self._areas("lakes", r, cx, cy, pixel), theme.map_color("lake"))
        # Step 5: rivers and borders
        if shown("rivers"):
            p.setPen(QPen(theme.map_color("river") if not wire else QColor(theme.branch(2)), 0.7))
            p.drawPath(self._lines("rivers", r, cx, cy, pixel))
        if shown("borders"):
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
            if self._drag[3] or abs(d.x()) + abs(d.y()) > 8:      # a click may wobble a few px (touchpads)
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
        self.zoom = max(0.6, min(MAX_ZOOM, self.zoom * (1.25 if e.angleDelta().y() > 0 else 1 / 1.25)))
        self.update()
