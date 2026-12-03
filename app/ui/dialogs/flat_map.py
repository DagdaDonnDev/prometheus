"""
The flat map (the Map screen's "Flat map" view), drawn from real data
(core/app/map_layers.py) as 256 px tiles on background threads, so panning
and zooming never wait: a tile not ready yet shows a piece of a coarser one
until it is.

Each tile, bottom to top:
  Step 1: sea
  Step 2: land — coloured by height (lowland → highland) where heights are
          downloaded, then shaded so hills and mountains stand out
  Step 3: ice, lakes, rivers, borders
  Step 4: close in (zoom 10+): woods, lakes, streams, roads, tracks; and from
          zoom 12 the points that matter on foot — water, shelter, medical
Then over the tiles: the latitude / longitude grid (when switched on),
place names (no two overlapping), the place picked, a scale bar, and the
credit OpenStreetMap asks for when its data is shown.

Drag to move, wheel or +/− to zoom, double-click to zoom in, click a spot
for what's there.
"""

import math
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from core.app import map_layers
from ui import theme

TILE = 256
MAX_ZOOM = 15
CACHE_TILES = 160            # ~40 MB of finished tiles kept


# ── Drawing one tile (runs on a worker thread) ─────────────────────────────

def _colours() -> dict:
    """The theme's map colours, read once per tile batch (on the UI thread)."""
    base = theme.THEME_INFO[theme.state.name]["base"]
    c = {k: theme.map_color(k) for k in ("ocean", "land", "river", "lake", "border", "text", "highland", "upland",
                                          "ice", "wood", "road", "road_edge", "track")}
    c["water_point"] = QColor(theme.branch(2))
    c["shelter"] = QColor(theme.color("accent"))
    c["medical"] = QColor(theme.color("danger"))
    c["dark"] = base == "dark"
    return c


def render_tile(layers: map_layers.Layers, z: int, x: int, y: int, colours: dict) -> QImage:
    img = QImage(TILE, TILE, QImage.Format_ARGB32_Premultiplied)
    img.fill(colours["ocean"])
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    n = 2 ** z
    x0, y0, x1, y1 = map_layers.tile_box(z, x, y)
    scale = TILE * n

    pixel = 1.0 / scale
    trim_box = (x0 - 4 * pixel, y0 - 4 * pixel, x1 + 4 * pixel, y1 + 4 * pixel)

    def path(ring, closed):
        ring = map_layers.trim_to_box(ring, *trim_box, pixel * 0.7)
        pts = (ring - (x0, y0)) * scale
        pp = QPainterPath(QPointF(*pts[0]))
        for a, b in pts[1:]:
            pp.lineTo(a, b)
        if closed:
            pp.closeSubpath()
        return pp

    pad = (x1 - x0) * 0.02
    box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    shapes = layers.outlines(z)

    # Step 2: land, as a mask first (heights colour and shade only the land)
    land = QPainterPath()
    land.setFillRule(Qt.WindingFill)
    for ring in shapes["land"].within(*box):
        land.addPath(path(ring, True))
    heights = layers.heights(z, x, y)
    if heights is not None:
        lat = map_layers.to_lonlat((x0 + x1) / 2, (y0 + y1) / 2)[1]
        p.save()
        p.setClipPath(land)
        p.drawImage(0, 0, _relief(heights, z, lat, colours))
        p.restore()
    else:
        p.fillPath(land, colours["land"])

    # Step 3: ice, lakes, rivers, borders
    for ring in shapes.get("ice", map_layers.Shapes([])).within(*box):
        p.fillPath(path(ring, True), colours["ice"])
    for ring in shapes["lakes"].within(*box):
        p.fillPath(path(ring, True), colours["lake"])
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(colours["river"], 0.8 if z < 6 else 1.2))
    for line in shapes["rivers"].within(*box):
        p.drawPath(path(line, False))
    border = QPen(colours["border"], 1.0, Qt.DashLine)
    p.setPen(border)
    for line in shapes["borders"].within(*box):
        p.drawPath(path(line, False))

    # Step 4: the close-up, from OpenStreetMap
    local_shapes, points = layers.local(z, x, y)
    if local_shapes:
        for kind, _, ring in local_shapes:
            if kind == "wood":
                p.fillPath(path(ring, True), colours["wood"])
            elif kind in ("lake", "wetland"):
                p.fillPath(path(ring, True), colours["lake"])
        for kind, _, ring in local_shapes:
            if kind in ("stream", "brook", "river", "canal"):
                p.setPen(QPen(colours["river"], 1.0 if kind in ("stream", "brook") else 2.2))
                p.drawPath(path(ring, False))
        for kind, _, ring in local_shapes:
            if kind == "road":
                p.setPen(_pen(colours["road_edge"], 3.4))
                p.drawPath(path(ring, False))
                p.setPen(_pen(colours["road"], 2.0))
                p.drawPath(path(ring, False))
            elif kind == "track":
                p.setPen(QPen(colours["track"], 1.2, Qt.DashLine))
                p.drawPath(path(ring, False))
        for kind, _, wx, wy in points:
            colour = colours.get({"water": "water_point", "shelter": "shelter", "medical": "medical"}.get(kind, ""))
            if colour is None:
                continue
            px, py = (wx - x0) * scale, (wy - y0) * scale
            p.setPen(QPen(QColor(theme.color("bg")), 1.5))
            p.setBrush(colour)
            p.drawEllipse(QPointF(px, py), 4.5, 4.5)
    p.end()
    return img


def _pen(colour, width: float) -> QPen:
    """A pen with round ends and corners (roads, the halo round place names)."""
    pen = QPen(colour, width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _relief(h: np.ndarray, z: int, lat: float, c: dict) -> QImage:
    """Heights → land coloured lowland → upland → highland (spread so low hills
    show), then lit from the north-west: slopes facing the light brighter,
    the far sides darker, flat ground as it is."""
    stops = [np.array([k.red(), k.green(), k.blue()], dtype=np.float32)
             for k in (c["land"], c["upland"], c["highland"])]
    t = map_layers.height_tint(h)[..., None]
    lower = stops[0] * (1 - np.minimum(t * 2, 1)) + stops[1] * np.minimum(t * 2, 1)
    upper = stops[1] * (1 - np.maximum(t * 2 - 1, 0)) + stops[2] * np.maximum(t * 2 - 1, 0)
    base = np.where(t < 0.5, lower, upper)
    shade = map_layers.hillshade(h, z, lat)[..., None]
    flat = math.sin(math.radians(45))
    lit = base * (1.0 + (1.5 if c["dark"] else 1.2) * (shade - flat))
    rgb = np.clip(lit, 0, 255).astype(np.uint8)
    argb = np.empty((TILE, TILE, 4), np.uint8)
    argb[..., 0], argb[..., 1], argb[..., 2], argb[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    img = QImage(argb.data, TILE, TILE, TILE * 4, QImage.Format_ARGB32_Premultiplied)
    return img.copy()


class _Done(QObject):
    ready = Signal(object, object)          # (generation, z, x, y), QImage


class _TileJob(QRunnable):
    def __init__(self, key, layers, colours, done: _Done):
        super().__init__()
        self.key, self.layers, self.colours, self.done = key, layers, colours, done

    def run(self):
        gen, z, x, y = self.key
        try:
            img = render_tile(self.layers, z, x, y, self.colours)
        except Exception:
            img = None
        self.done.ready.emit(self.key, img)


# ── The map on screen ──────────────────────────────────────────────────────

class FlatMap(QWidget):
    location_clicked = Signal(float, float)        # lat, lon
    hovered = Signal(float, float)                 # lat, lon under the pointer (NaN, NaN = left the map)

    def __init__(self, layers: map_layers.Layers = None, parent=None):
        super().__init__(parent)
        self.setObjectName("mapCanvas")
        self.setMinimumSize(200, 200)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)
        self.layers = layers or map_layers.Layers()
        self.cx, self.cy = map_layers.to_world(-8.0, 50.0)       # world fractions at the centre
        self.cx, self.cy = float(self.cx), float(self.cy)
        self.zoom = 2.0
        self.marker = None                                        # (lat, lon) picked or searched
        self.show_grid = False                                    # latitude / longitude lines
        self.setMouseTracking(True)                               # the coordinates under the pointer
        self._cache: "OrderedDict" = OrderedDict()
        self._asked = set()
        self._gen = 0
        self._colours = _colours()
        self._done = _Done()
        self._done.ready.connect(self._tile_ready)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)
        self._drag = None
        self.layers.on_fine_ready = lambda: self._done.ready.emit(("fine",), None)
        theme.state.changed.connect(self.restyle)

    # ── Moving around ──────────────────────────────────────────────────────

    def go_to(self, lat: float, lon: float, zoom: float = None):
        x, y = map_layers.to_world(lon, lat)
        self.cx, self.cy = float(x), float(y)
        if zoom is not None:
            self.zoom = max(1.0, min(MAX_ZOOM, zoom))
        self.update()

    def zoom_in(self):
        self._zoom_at(1.0, QPointF(self.width() / 2, self.height() / 2))

    def zoom_out(self):
        self._zoom_at(-1.0, QPointF(self.width() / 2, self.height() / 2))

    def zoom_world(self):
        self.zoom = max(1.0, math.log2(max(self.width(), self.height()) / TILE))
        self.cx, self.cy = 0.5, 0.5
        self.update()

    def set_marker(self, lat: float, lon: float):
        self.marker = (lat, lon)
        self.update()

    def _world_size(self) -> float:
        return TILE * 2 ** self.zoom

    def _to_screen(self, wx, wy):
        s = self._world_size()
        return (wx - self.cx) * s + self.width() / 2, (wy - self.cy) * s + self.height() / 2

    def _to_world_at(self, sx, sy):
        s = self._world_size()
        return (sx - self.width() / 2) / s + self.cx, (sy - self.height() / 2) / s + self.cy

    def _zoom_at(self, step: float, at: QPointF):
        wx, wy = self._to_world_at(at.x(), at.y())
        self.zoom = max(1.0, min(MAX_ZOOM, self.zoom + step))
        s = self._world_size()
        self.cx = wx - (at.x() - self.width() / 2) / s
        self.cy = min(1.0, max(0.0, wy - (at.y() - self.height() / 2) / s))
        self.update()

    def wheelEvent(self, e):
        self._zoom_at(0.5 if e.angleDelta().y() > 0 else -0.5, e.position())

    def mousePressEvent(self, e):
        self._drag = (e.position(), self.cx, self.cy, False)
        self.setCursor(Qt.ClosedHandCursor)

    def _lat_lon_at(self, sx, sy):
        wx, wy = self._to_world_at(sx, sy)
        lon, lat = map_layers.to_lonlat(wx % 1.0, min(1.0, max(0.0, wy)))
        return float(lat), float(lon)

    def leaveEvent(self, e):
        self.hovered.emit(float("nan"), float("nan"))
        super().leaveEvent(e)

    def mouseMoveEvent(self, e):
        if not self._drag:
            self.hovered.emit(*self._lat_lon_at(e.position().x(), e.position().y()))
            return
        if self._drag:
            start, cx, cy, _ = self._drag
            d = e.position() - start
            if self._drag[3] or abs(d.x()) + abs(d.y()) > 8:      # a click may wobble a few px (touchpads)
                s = self._world_size()
                self.cx = (cx - d.x() / s) % 1.0
                self.cy = min(1.0, max(0.0, cy - d.y() / s))
                self._drag = (start, cx, cy, True)
                self.update()

    def mouseReleaseEvent(self, e):
        moved = self._drag and self._drag[3]
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)
        if not moved:
            lat, lon = self._lat_lon_at(e.position().x(), e.position().y())
            self.set_marker(lat, lon)
            self.location_clicked.emit(lat, lon)

    def mouseDoubleClickEvent(self, e):
        self._zoom_at(1.0, e.position())

    def keyPressEvent(self, e):
        step = 80 / self._world_size()
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if e.key() in moves:
            dx, dy = moves[e.key()]
            self.cx, self.cy = (self.cx + dx) % 1.0, min(1.0, max(0.0, self.cy + dy))
            self.update()
        elif e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_in()
        elif e.key() == Qt.Key_Minus:
            self.zoom_out()
        else:
            super().keyPressEvent(e)

    # ── Tiles ──────────────────────────────────────────────────────────────

    def restyle(self):
        """New theme: every tile is drawn again in its colours."""
        self._gen += 1
        self._cache.clear()
        self._asked.clear()
        self._colours = _colours()
        self.update()

    def _tile_ready(self, key, img):
        if key == ("fine",):                       # the fine outlines arrived: redo close tiles
            for k in [k for k in self._cache if k[1] >= map_layers.FINE_FROM_ZOOM]:
                del self._cache[k]
            self._asked = {k for k in self._asked if k[1] < map_layers.FINE_FROM_ZOOM}
            self.update()
            return
        self._asked.discard(key)
        if key[0] != self._gen or img is None:
            return
        self._cache[key] = img
        while len(self._cache) > CACHE_TILES:
            self._cache.popitem(last=False)
        self.update()

    def _tile(self, z, x, y):
        key = (self._gen, z, x, y)
        img = self._cache.get(key)
        if img is not None:
            self._cache.move_to_end(key)
            return img
        if key not in self._asked:
            self._asked.add(key)
            self._pool.start(_TileJob(key, self.layers, self._colours, self._done))
        return None

    def _fallback(self, z, x, y):
        """A coarser tile already drawn, and which part of it covers this one."""
        for up in range(1, 6):
            zz = z - up
            if zz < 0:
                break
            img = self._cache.get((self._gen, zz, x >> up, y >> up))
            if img is not None:
                size = TILE / 2 ** up
                return img, QRectF((x - ((x >> up) << up)) * size, (y - ((y >> up) << up)) * size, size, size)
        return None, None

    # ── Drawing ────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), self._colours["ocean"])
        z = max(0, min(MAX_ZOOM, int(math.floor(self.zoom))))
        n = 2 ** z
        size = TILE * 2 ** (self.zoom - z)                       # a tile's size on screen
        left = self.width() / 2 - self.cx * n * size
        top = self.height() / 2 - self.cy * n * size
        first_x, last_x = math.floor(-left / size), math.floor((self.width() - left) / size)
        first_y, last_y = max(0, math.floor(-top / size)), min(n - 1, math.floor((self.height() - top) / size))
        for ty in range(first_y, last_y + 1):
            for tx in range(first_x, last_x + 1):
                wrapped = tx % n                                  # the world repeats left and right
                target = QRectF(left + tx * size, top + ty * size, size + 0.5, size + 0.5)
                img = self._tile(z, wrapped, ty)
                if img is not None:
                    p.drawImage(target, img)
                else:
                    old, part = self._fallback(z, wrapped, ty)
                    if old is not None:
                        p.drawImage(target, old, part)
        if self.show_grid:
            self._draw_grid(p)
        self._draw_places(p)
        self._draw_marker(p)
        self._draw_scale(p)
        if self.zoom >= map_layers.LOCAL_FROM_ZOOM and self.layers.has_local():
            self._small_text(p, "© OpenStreetMap contributors", 8, self.height() - 8)
        p.end()

    def _draw_grid(self, p: QPainter):
        """Lines of latitude and longitude at a round spacing, labelled along
        the top and left edges (as fine as the spacing needs: 53°N, 53°30′N…)."""
        from core.app import coords
        wx0, wy0 = self._to_world_at(0, 0)
        wx1, wy1 = self._to_world_at(self.width(), self.height())
        west, east = wx0 * 360 - 180, wx1 * 360 - 180          # can run past ±180: the world repeats
        north = float(map_layers.to_lonlat(0.0, max(0.0, wy0))[1])
        south = float(map_layers.to_lonlat(0.0, min(1.0, wy1))[1])
        step = coords.grid_step(min(east - west, max(north - south, 1e-6) * 1.5))
        line = QColor(theme.color("text"))
        line.setAlpha(70)
        p.save()
        p.setRenderHint(QPainter.Antialiasing, False)
        p.setPen(QPen(line, 1))
        labels = []
        # Step 1: meridians (up and down)
        lon = math.floor(west / step) * step
        while lon <= east + 1e-9:
            sx, _ = self._to_screen((lon + 180) / 360, 0.0)
            p.drawLine(QPointF(sx, 0), QPointF(sx, self.height()))
            shown = (lon + 180) % 360 - 180
            labels.append((coords.grid_label(shown if abs(shown) > 1e-9 else 0.0, step, "E", "W"), sx + 3, 14))
            lon += step
        # Step 2: parallels (across)
        lat = math.floor(south / step) * step
        while lat <= north + 1e-9:
            if -85.06 < lat < 85.06:
                _, sy = self._to_screen(0.0, float(map_layers.to_world(0.0, lat)[1]))
                p.drawLine(QPointF(0, sy), QPointF(self.width(), sy))
                if sy > 24:
                    labels.append((coords.grid_label(lat if abs(lat) > 1e-9 else 0.0, step, "N", "S"), 4, sy - 3))
            lat += step
        p.restore()
        for text, x, y in labels:
            self._small_text(p, text, x, y)

    def _draw_places(self, p: QPainter):
        wx0, wy0 = self._to_world_at(0, 0)
        wx1, wy1 = self._to_world_at(self.width(), self.height())
        west, north = map_layers.to_lonlat(max(0.0, wx0), max(0.0, wy0))
        east, south = map_layers.to_lonlat(min(1.0, wx1), min(1.0, wy1))
        places = self.layers.places.visible(west, south, east, north, self.zoom)
        font = theme.qfont("small")
        big = theme.qfont("body", bold=True)
        taken = []
        text_col = QColor(theme.color("text"))
        halo = QColor(theme.color("bg"))
        for name, lon, lat, pop, kind in places:
            sx, sy = self._to_screen(*[float(v) for v in map_layers.to_world(lon, lat)])
            f = big if pop >= 1_000_000 else font
            fm = QFontMetrics(f)
            w, h = fm.horizontalAdvance(name), fm.height()
            rect = QRectF(sx + 5, sy - h / 2, w, h)
            if rect.right() > self.width() - 4:
                rect.moveRight(sx - 5)                          # no room on the right: write it on the left
            if rect.left() < 4 or rect.top() < 2 or rect.bottom() > self.height() - 2:
                continue
            if any(rect.adjusted(-4, -2, 4, 2).intersects(r) for r in taken):
                continue                                        # no two names on top of each other
            taken.append(rect)
            p.setPen(Qt.NoPen)
            p.setBrush(text_col)
            p.drawEllipse(QPointF(sx, sy), 2.5, 2.5)
            outline = QPainterPath()
            outline.addText(QPointF(rect.left(), rect.top() + fm.ascent()), f, name)
            p.setPen(_pen(halo, 3))
            p.setBrush(Qt.NoBrush)
            p.drawPath(outline)
            p.fillPath(outline, text_col)

    def _draw_marker(self, p: QPainter):
        if not self.marker:
            return
        sx, sy = self._to_screen(*[float(v) for v in map_layers.to_world(self.marker[1], self.marker[0])])
        p.setPen(QPen(QColor(theme.color("bg")), 2))
        p.setBrush(QColor(theme.color("accent")))
        p.drawEllipse(QPointF(sx, sy), 7, 7)
        p.setBrush(QColor(theme.color("bg")))
        p.drawEllipse(QPointF(sx, sy), 2.5, 2.5)

    def _draw_scale(self, p: QPainter):
        lat = map_layers.to_lonlat(self.cx % 1.0, self.cy)[1]
        m_per_px = 40075016.0 * math.cos(math.radians(lat)) / self._world_size()
        target = m_per_px * 100
        nice = next((v for v in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000,
                                 50000, 100000, 200000, 500000, 1000000, 2000000) if v >= target * 0.6), 2000000)
        px = nice / m_per_px
        x1, y = self.width() - 16, self.height() - 16
        p.setPen(QPen(QColor(theme.color("text")), 2))
        p.drawLine(QPointF(x1 - px, y), QPointF(x1, y))
        p.drawLine(QPointF(x1 - px, y - 4), QPointF(x1 - px, y))
        p.drawLine(QPointF(x1, y - 4), QPointF(x1, y))
        label = f"{nice // 1000:,} km" if nice >= 1000 else f"{nice} m"
        self._small_text(p, label, x1 - px, y - 6)

    def _small_text(self, p: QPainter, text: str, x: float, y: float):
        f = theme.qfont("caption")
        outline = QPainterPath()
        outline.addText(QPointF(x, y), f, text)
        p.setPen(QPen(QColor(theme.color("bg")), 3))
        p.setBrush(Qt.NoBrush)
        p.drawPath(outline)
        p.fillPath(outline, QColor(theme.color("text")))
