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
Wireframe (the Map screen's switch, shared with the globe): no fills — the
coast in amber, lakes, rivers and borders as lines, and the heights as
contour lines. Each layer can be switched off (LAYERS).

Then over the tiles: the latitude / longitude grid (when switched on),
place names (no two overlapping), the place picked, a scale bar, and the
credit OpenStreetMap asks for when its data is shown.

The world repeats every way: past the right edge is the left, and past the
bottom is the top (owner, 2026-12-03: "if you keep going down you hit the top").

Drag to move, wheel or +/− to zoom, double-click to zoom in, click a spot
for what's there.
"""

import math
from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from core.app import map_layers
from ui import theme

TILE = 256
MAX_ZOOM = 15
# What can be switched off on the Map screen: (key, words, icon)
LAYERS = [("heights", "Heights", "mountain"), ("rivers", "Rivers", "waves"), ("lakes", "Lakes", "droplet"),
          ("borders", "Borders", "flag"), ("ice", "Ice", "snowflake"), ("places", "Place names", "type"),
          ("landmarks", "Landmarks", "mountain-snow")]
# Contour spacing (metres) by zoom, for the wireframe: (from zoom, every)
CONTOURS = [(0, 1000), (4, 500), (6, 250), (8, 100), (10, 50), (12, 20)]
CACHE_TILES = 160            # ~40 MB of finished tiles kept


# ── Drawing one tile (runs on a worker thread) ─────────────────────────────

def _colours(style: str = "solid", show: dict = None) -> dict:
    """The theme's map colours, the style and the layers switched on — read
    once per tile batch (on the UI thread)."""
    base = theme.THEME_INFO[theme.state.name]["base"]
    c = {k: theme.map_color(k) for k in ("ocean", "land", "river", "lake", "border", "text", "highland", "upland",
                                          "ice", "wood", "road", "road_edge", "track")}
    c["water_point"] = QColor(theme.branch(2))
    c["shelter"] = QColor(theme.color("accent"))
    c["medical"] = QColor(theme.color("danger"))
    c["dark"] = base == "dark"
    c["wire"] = style == "wireframe"
    c["show"] = {key: (show or {}).get(key, True) for key, _, _ in LAYERS}
    c["bg"] = QColor(theme.color("bg"))
    c["accent"] = QColor(theme.color("accent"))
    c["line_strong"] = QColor(theme.color("line_strong"))
    c["faint"] = QColor(theme.color("text_faint"))
    c["muted"] = QColor(theme.color("text_muted"))
    c["wire_water"] = QColor(theme.branch(2))
    return c


def render_tile(layers: map_layers.Layers, z: int, x: int, y: int, colours: dict) -> QImage:
    wire, show = colours.get("wire", False), colours.get("show", {})
    on = lambda key: show.get(key, True)
    img = QImage(TILE, TILE, QImage.Format_ARGB32_Premultiplied)
    img.fill(colours["bg"] if wire else colours["ocean"])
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

    def area(ring, colour):
        """Filled (solid) or outlined (wireframe)."""
        if wire:
            p.setPen(QPen(colour, 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path(ring, True))
        else:
            p.fillPath(path(ring, True), colour)

    pad = (x1 - x0) * 0.02
    box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    shapes = layers.outlines(z)

    # Step 1 (wireframe): the 15° grid, like the globe's
    if wire:
        _graticule(p, x0, y0, x1, y1, scale, colours["line_strong"])

    # Step 2: land, as a mask first (heights colour and shade only the land;
    # in the wireframe they become contour lines)
    land = QPainterPath()
    land.setFillRule(Qt.WindingFill)
    for ring in shapes["land"].within(*box):
        land.addPath(path(ring, True))
    heights = layers.heights(z, x, y) if on("heights") else None
    if heights is not None:
        lat = map_layers.to_lonlat((x0 + x1) / 2, (y0 + y1) / 2)[1]
        p.save()
        p.setClipPath(land)
        p.drawImage(0, 0, _contours(heights, z, colours) if wire else _relief(heights, z, lat, colours))
        p.restore()
    elif not wire:
        p.fillPath(land, colours["land"])
    if wire:
        p.setPen(QPen(colours["accent"], 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(land)

    # Step 3: ice, lakes, rivers, borders
    if on("ice"):
        for ring in shapes.get("ice", map_layers.Shapes([])).within(*box):
            area(ring, colours["faint"] if wire else colours["ice"])
    if on("lakes"):
        for ring in shapes["lakes"].within(*box):
            area(ring, colours["wire_water"] if wire else colours["lake"])
    p.setBrush(Qt.NoBrush)
    if on("rivers"):
        p.setPen(QPen(colours["wire_water"] if wire else colours["river"], 0.8 if z < 6 else 1.2))
        for line in shapes["rivers"].within(*box):
            p.drawPath(path(line, False))
    if on("borders"):
        p.setPen(QPen(colours["faint"] if wire else colours["border"], 1.0, Qt.DashLine))
        for line in shapes["borders"].within(*box):
            p.drawPath(path(line, False))

    # Step 4: the close-up, from OpenStreetMap
    local_shapes, points = layers.local(z, x, y)
    if local_shapes:
        for kind, _, ring in local_shapes:
            if kind == "wood":
                area(ring, colours["muted"] if wire else colours["wood"])
            elif kind in ("lake", "wetland") and on("lakes"):
                area(ring, colours["wire_water"] if wire else colours["lake"])
        p.setBrush(Qt.NoBrush)
        if on("rivers"):
            for kind, _, ring in local_shapes:
                if kind in ("stream", "brook", "river", "canal"):
                    p.setPen(QPen(colours["wire_water"] if wire else colours["river"],
                                  1.0 if kind in ("stream", "brook") else 2.2))
                    p.drawPath(path(ring, False))
        for kind, _, ring in local_shapes:
            if kind == "road":
                if wire:
                    p.setPen(_pen(colours["muted"], 1.4))
                else:
                    p.setPen(_pen(colours["road_edge"], 3.4))
                    p.drawPath(path(ring, False))
                    p.setPen(_pen(colours["road"], 2.0))
                p.drawPath(path(ring, False))
            elif kind == "track":
                p.setPen(QPen(colours["faint"] if wire else colours["track"], 1.2, Qt.DashLine))
                p.drawPath(path(ring, False))
        for kind, _, wx, wy in points:
            colour = colours.get({"water": "water_point", "shelter": "shelter", "medical": "medical"}.get(kind, ""))
            if colour is None:
                continue
            px, py = (wx - x0) * scale, (wy - y0) * scale
            p.setPen(QPen(colours["bg"], 1.5))
            p.setBrush(colour)
            p.drawEllipse(QPointF(px, py), 4.5, 4.5)
    p.end()
    return img


def _graticule(p: QPainter, x0, y0, x1, y1, scale, colour: QColor):
    """Lines of latitude and longitude every 15° crossing this tile."""
    p.setPen(QPen(colour, 0.8))
    lon_w, lat_n = map_layers.to_lonlat(x0, y0)
    lon_e, lat_s = map_layers.to_lonlat(x1, y1)
    lon = math.ceil(lon_w / 15) * 15
    while lon <= lon_e:
        sx = ((lon + 180) / 360 - x0) * scale
        p.drawLine(QPointF(sx, 0), QPointF(sx, TILE))
        lon += 15
    lat = math.ceil(lat_s / 15) * 15
    while lat <= lat_n:
        if abs(lat) < 85:
            sy = (float(map_layers.to_world(0.0, lat)[1]) - y0) * scale
            p.drawLine(QPointF(0, sy), QPointF(TILE, sy))
        lat += 15


def contour_step(z: int) -> int:
    return [every for start, every in CONTOURS if z >= start][-1]


def _contours(h: np.ndarray, z: int, c: dict) -> QImage:
    """
    Heights → contour lines: a pixel is on a line where the next pixel to the
    right or below is in a different height band. Every fifth line (500 m at
    100 m spacing…) is brighter, as on a paper map. Sea floor isn't drawn.
    """
    step = contour_step(z)
    band = np.floor(np.maximum(h, 0) / step).astype(np.int32)
    edge = np.zeros(h.shape, bool)
    edge[:, :-1] |= band[:, :-1] != band[:, 1:]
    edge[:-1, :] |= band[:-1, :] != band[1:, :]
    higher = np.maximum(band, np.roll(band, -1, 1))
    major = edge & (higher % 5 == 0)
    colour = c["line_strong"] if not c["dark"] else c["muted"]
    strong = c["accent"]
    argb = np.zeros((TILE, TILE, 4), np.uint8)
    for mask, col, alpha in ((edge, colour, 150), (major, strong, 200)):
        a = alpha / 255
        argb[mask] = (int(col.blue() * a), int(col.green() * a), int(col.red() * a), alpha)
    img = QImage(argb.data, TILE, TILE, TILE * 4, QImage.Format_ARGB32_Premultiplied)
    return img.copy()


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
    waypoint_clicked = Signal(int)                 # a waypoint's flag was clicked: its id
    waypoint_moved = Signal(int, float, float)     # the picked waypoint was dragged: id, lat, lon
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
        self.me = None                                            # (lat, lon) where you are (This is where I am)
        self.waypoints = []                                       # [(lat, lon, name[, id])] saved places
        self.picked_waypoint = None                               # its id: ringed, and can be dragged
        self._drag_wp = None                                      # [id, press position, moved]
        self.trail = []                                           # [(lat, lon)] where you've been, in order
        self.journal = []                                         # [(lat, lon, "3 Dec")] journal entries with a place
        self.show_grid = False                                    # latitude / longitude lines
        self.style_name = "solid"                                 # or "wireframe" (shared with the globe)
        self.layers_shown = {}                                            # layer key → shown (missing = shown)
        self.setMouseTracking(True)                               # the coordinates under the pointer
        self._cache: "OrderedDict" = OrderedDict()
        self._asked = set()
        self._gen = 0
        self._colours = _colours(self.style_name, self.layers_shown)
        self._done = _Done()
        self._done.ready.connect(self._tile_ready)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)
        self._drag = None
        self.layers.on_fine_ready = lambda: self._done.ready.emit(("fine",), None)
        # Place names and landmarks are looked up on a thread (cold reads from a
        # USB stick froze every redraw); a result arriving redraws the map
        self._lookups = map_layers.Lookups(lambda: self._done.ready.emit(("names",), None))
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

    def _copies(self):
        """Which copies of the world are on screen: (kx, ky) whole-world offsets."""
        wx0, wy0 = self._to_world_at(0, 0)
        wx1, wy1 = self._to_world_at(self.width(), self.height())
        return [(kx, ky) for ky in range(math.floor(wy0), math.floor(wy1) + 1)
                for kx in range(math.floor(wx0), math.floor(wx1) + 1)]

    def _near(self, wx: float, wy: float):
        """Screen spots of a world point in every copy on screen."""
        return [self._to_screen(wx + kx, wy + ky) for kx, ky in self._copies()]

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
        self.cx, self.cy = self.cx % 1.0, (wy - (at.y() - self.height() / 2) / s) % 1.0
        self.update()

    def wheelEvent(self, e):
        self._zoom_at(0.5 if e.angleDelta().y() > 0 else -0.5, e.position())

    def _waypoint_at(self, pos):
        """The id of the waypoint whose flag is under `pos` (None if none): the pole and the
        flag, a few pixels round them."""
        x, y = pos.x(), pos.y()
        for w in reversed(self.waypoints):
            if len(w) < 4 or w[3] is None:
                continue
            for sx, sy in self._near(*self._world(w[0], w[1])):
                if sx - 6 <= x <= sx + 15 and sy - 20 <= y <= sy + 5:
                    return w[3]
        return None

    def mousePressEvent(self, e):
        # A press on the picked waypoint's flag drags the flag (any other flag: a click picks it;
        # dragging an unpicked flag pans the map, so a flag never moves by accident)
        wid = self._waypoint_at(e.position())
        if wid is not None and wid == self.picked_waypoint:
            self._drag_wp = [wid, e.position(), False]
            self.setCursor(Qt.ClosedHandCursor)
            return
        self._drag = (e.position(), self.cx, self.cy, False)
        self._press_wp = wid
        self.setCursor(Qt.ClosedHandCursor)

    def _lat_lon_at(self, sx, sy):
        wx, wy = self._to_world_at(sx, sy)
        lon, lat = map_layers.to_lonlat(wx % 1.0, wy % 1.0)            # the world repeats both ways
        return float(lat), float(lon)

    def leaveEvent(self, e):
        self.hovered.emit(float("nan"), float("nan"))
        super().leaveEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_wp:
            wid, start, moved = self._drag_wp
            d = e.position() - start
            if moved or abs(d.x()) + abs(d.y()) > 6:
                self._drag_wp[2] = True
                lat, lon = self._lat_lon_at(e.position().x(), e.position().y())
                self.waypoints = [(lat, lon, w[2], w[3]) if len(w) > 3 and w[3] == wid else w for w in self.waypoints]
                self.marker = (lat, lon)
                self.update()
            return
        if not self._drag:
            self.hovered.emit(*self._lat_lon_at(e.position().x(), e.position().y()))
            self.setCursor(Qt.PointingHandCursor if self._waypoint_at(e.position()) is not None
                           else Qt.OpenHandCursor)
            return
        if self._drag:
            start, cx, cy, _ = self._drag
            d = e.position() - start
            if self._drag[3] or abs(d.x()) + abs(d.y()) > 8:      # a click may wobble a few px (touchpads)
                s = self._world_size()
                self.cx = (cx - d.x() / s) % 1.0
                self.cy = (cy - d.y() / s) % 1.0
                self._drag = (start, cx, cy, True)
                self.update()

    def mouseReleaseEvent(self, e):
        if self._drag_wp:
            wid, _, moved = self._drag_wp
            self._drag_wp = None
            self.setCursor(Qt.PointingHandCursor)
            if moved:
                lat, lon = self._lat_lon_at(e.position().x(), e.position().y())
                self.waypoint_moved.emit(wid, lat, lon)
            else:
                self.waypoint_clicked.emit(wid)
            return
        moved = self._drag and self._drag[3]
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)
        wid = getattr(self, "_press_wp", None)
        self._press_wp = None
        if not moved and wid is not None:
            self.waypoint_clicked.emit(wid)
            return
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
            self.cx, self.cy = (self.cx + dx) % 1.0, (self.cy + dy) % 1.0
            self.update()
        elif e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_in()
        elif e.key() == Qt.Key_Minus:
            self.zoom_out()
        else:
            super().keyPressEvent(e)

    # ── Tiles ──────────────────────────────────────────────────────────────

    def restyle(self):
        """New theme, style or layers: every tile is drawn again."""
        self._gen += 1
        self._cache.clear()
        self._asked.clear()
        self._colours = _colours(self.style_name, self.layers_shown)
        self.update()

    def set_style(self, style: str):
        self.style_name = style
        self.restyle()

    def set_layers(self, show: dict):
        self.layers_shown = dict(show)
        self.restyle()

    def _shows(self, key: str) -> bool:
        return self.layers_shown.get(key, True)

    def _tile_ready(self, key, img):
        if key == ("names",):                      # place names / landmarks looked up
            self.update()
            return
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
        p.fillRect(self.rect(), self._colours["bg" if self._colours["wire"] else "ocean"])
        z = max(0, min(MAX_ZOOM, int(math.floor(self.zoom))))
        n = 2 ** z
        size = TILE * 2 ** (self.zoom - z)                       # a tile's size on screen
        left = self.width() / 2 - self.cx * n * size
        top = self.height() / 2 - self.cy * n * size
        first_x, last_x = math.floor(-left / size), math.floor((self.width() - left) / size)
        first_y, last_y = math.floor(-top / size), math.floor((self.height() - top) / size)
        for ty in range(first_y, last_y + 1):
            for tx in range(first_x, last_x + 1):
                wx, wy = tx % n, ty % n                           # the world repeats every way
                target = QRectF(left + tx * size, top + ty * size, size + 0.5, size + 0.5)
                img = self._tile(z, wx, wy)
                if img is not None:
                    p.drawImage(target, img)
                else:
                    old, part = self._fallback(z, wx, wy)
                    if old is not None:
                        p.drawImage(target, old, part)
        if self.show_grid:
            self._draw_grid(p)
        taken = self._draw_places(p) if self._shows("places") else []
        if self._shows("landmarks"):
            self._draw_landmarks(p, taken)
        self._draw_trail(p)
        self._draw_route(p)
        self._draw_waypoints(p)
        self._draw_journal(p)
        self._draw_me(p)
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
        # the latitudes on screen, over every copy of the world above and below
        rows = range(math.floor(wy0), math.floor(wy1) + 1)
        north = 85.06 if len(rows) > 1 else float(map_layers.to_lonlat(0.0, wy0 % 1.0)[1])
        south = -85.06 if len(rows) > 1 else float(map_layers.to_lonlat(0.0, wy1 % 1.0)[1])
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
                for ky in rows:
                    _, sy = self._to_screen(0.0, float(map_layers.to_world(0.0, lat)[1]) + ky)
                    if not 0 <= sy <= self.height():
                        continue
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
        font = theme.qfont("small")
        big = theme.qfont("body", bold=True)
        taken = []
        text_col = QColor(theme.color("text"))
        halo = QColor(theme.color("bg"))
        for kx, ky in self._copies():
            # this copy's part of the screen, in its own world fractions
            west, north = map_layers.to_lonlat(min(1.0, max(0.0, wx0 - kx)), min(1.0, max(0.0, wy0 - ky)))
            east, south = map_layers.to_lonlat(min(1.0, max(0.0, wx1 - kx)), min(1.0, max(0.0, wy1 - ky)))
            if east <= west or north <= south:
                continue
            for name, lon, lat, pop, kind in self._lookups.get("places", self.layers.places.visible, west, south, east, north, self.zoom):
                wx, wy = [float(v) for v in map_layers.to_world(lon, lat)]
                sx, sy = self._to_screen(wx + kx, wy + ky)
                f = big if pop >= 1_000_000 else font
                fm = QFontMetrics(f)
                w, h = fm.horizontalAdvance(name), fm.height()
                rect = QRectF(sx + 5, sy - h / 2, w, h)
                if rect.right() > self.width() - 4:
                    rect.moveRight(sx - 5)                      # no room on the right: write it on the left
                if rect.left() < 4 or rect.top() < 2 or rect.bottom() > self.height() - 2:
                    continue
                if any(rect.adjusted(-4, -2, 4, 2).intersects(r) for r in taken):
                    continue                                    # no two names on top of each other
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
        return taken

    def _draw_landmarks(self, p: QPainter, taken: list):
        """
        Springs, wells, waterfalls (blue drops), peaks and volcanoes (triangles),
        passes (diamonds), caves, gorges, glaciers (squares) — from zoom 9,
        named from zoom 11 where there's room (peaks with their height).
        """
        wx0, wy0 = self._to_world_at(0, 0)
        wx1, wy1 = self._to_world_at(self.width(), self.height())
        font = theme.qfont("caption")
        fm = QFontMetrics(font)
        halo = QColor(theme.color("bg"))
        text_col = QColor(theme.color("text"))
        marks = {"water": QColor(theme.branch(2)), "summit": QColor(theme.color("text_muted")),
                 "pass": QColor(theme.color("accent")), "other": QColor(theme.color("text_faint"))}
        named = self.zoom >= map_layers.NAMES_FROM_ZOOM
        # Step 1: every symbol (each also keeps names off itself)
        spots = []
        for kx, ky in self._copies():
            west, north = map_layers.to_lonlat(min(1.0, max(0.0, wx0 - kx)), min(1.0, max(0.0, wy0 - ky)))
            east, south = map_layers.to_lonlat(min(1.0, max(0.0, wx1 - kx)), min(1.0, max(0.0, wy1 - ky)))
            if east <= west or north <= south:
                continue
            for name, lon, lat, kind, height in self._lookups.get("landmarks", self.layers.landmarks.visible, west, south, east, north, self.zoom):
                wx, wy = [float(v) for v in map_layers.to_world(lon, lat)]
                sx, sy = self._to_screen(wx + kx, wy + ky)
                p.setPen(QPen(halo, 1.5))
                p.setBrush(marks.get(kind, marks["other"]))
                if kind == "summit":
                    p.drawPolygon(QPolygonF([QPointF(sx, sy - 5), QPointF(sx - 4.5, sy + 3.5), QPointF(sx + 4.5, sy + 3.5)]))
                elif kind == "pass":
                    p.drawPolygon(QPolygonF([QPointF(sx, sy - 4), QPointF(sx + 4, sy), QPointF(sx, sy + 4), QPointF(sx - 4, sy)]))
                elif kind == "water":
                    p.drawEllipse(QPointF(sx, sy), 3.8, 3.8)
                else:
                    p.drawRect(QRectF(sx - 3.2, sy - 3.2, 6.4, 6.4))
                spots.append((sx, sy, name, kind, height))
        if not named:
            return
        symbols = [QRectF(sx - 5, sy - 5, 10, 10) for sx, sy, *_ in spots]
        # Step 2: names where they cover no other name or symbol — water first, then the highest
        for i, (sx, sy, name, kind, height) in enumerate(spots):
            if not name:
                continue
            label = f"{name} {height:,} m" if kind == "summit" and height > 0 else name
            w, h = fm.horizontalAdvance(label), fm.height()
            rect = QRectF(sx + 6, sy - h / 2, w, h)
            if rect.right() > self.width() - 4 or rect.top() < 2 or rect.bottom() > self.height() - 2:
                continue
            near = rect.adjusted(-3, -1, 3, 1)
            if any(near.intersects(r) for r in taken) or \
                    any(near.intersects(r) for j, r in enumerate(symbols) if j != i):   # (its own is beside it)
                continue
            taken.append(rect)
            outline = QPainterPath()
            outline.addText(QPointF(rect.left(), rect.top() + fm.ascent()), font, label)
            p.setPen(_pen(halo, 3))
            p.setBrush(Qt.NoBrush)
            p.drawPath(outline)
            p.fillPath(outline, text_col)

    # ── Getting somewhere: trail, the line to the picked spot, waypoints, you ──

    def _world(self, lat: float, lon: float):
        wx, wy = map_layers.to_world(lon, lat)
        return float(wx), float(wy)

    def _beside(self, wx: float, wy: float, ref_x: float, ref_y: float):
        """The copy of a world point closest to another one (lines never go the long way round)."""
        return wx + round(ref_x - wx), wy + round(ref_y - wy)

    def _draw_trail(self, p: QPainter):
        """Where you've been: a dotted line through each spot you set, oldest first."""
        if len(self.trail) < 1:
            return
        pts = [self._world(la, lo) for la, lo in self.trail]
        col = QColor(theme.color("text_muted"))
        for kx, ky in self._copies():
            screen = []
            prev = None
            for wx, wy in pts:
                if prev is not None:
                    wx, wy = self._beside(wx, wy, *prev)
                prev = (wx, wy)
                screen.append(QPointF(*self._to_screen(wx + kx, wy + ky)))
            p.setPen(QPen(col, 2, Qt.DotLine))
            for a, b in zip(screen, screen[1:]):
                p.drawLine(a, b)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            for pt in screen:
                p.drawEllipse(pt, 3, 3)

    def _draw_route(self, p: QPainter):
        """From you to the picked spot: a dashed line, and how far / which way at its middle."""
        if not self.me or not self.marker or self.me == self.marker:
            return
        from core.app import waypoints
        mx, my = self._world(*self.me)
        tx, ty = self._beside(*self._world(*self.marker), mx, my)
        km = waypoints.km_between(self.me[0], self.me[1], self.marker[0], self.marker[1])
        deg = waypoints.bearing(self.me[0], self.me[1], self.marker[0], self.marker[1])
        label = (f"{km * 1000:.0f} m" if km < 1 else f"{km:,.1f} km") + f" · {deg:.0f}° {waypoints.short_toward(deg)}"
        for kx, ky in self._copies():
            a = QPointF(*self._to_screen(mx + kx, my + ky))
            b = QPointF(*self._to_screen(tx + kx, ty + ky))
            p.setPen(QPen(QColor(theme.color("bg")), 4))
            p.drawLine(a, b)
            p.setPen(QPen(QColor(theme.color("accent")), 2, Qt.DashLine))
            p.drawLine(a, b)
            mid = (a + b) / 2
            if (b - a).manhattanLength() > 60:
                self._small_text(p, label, mid.x() + 6, mid.y() - 6)

    def _draw_waypoints(self, p: QPainter):
        """Saved places: a small flag, and the name from zoom 7."""
        for w in self.waypoints:
            la, lo, name = w[:3]
            picked = len(w) > 3 and w[3] is not None and w[3] == self.picked_waypoint
            for sx, sy in self._near(*self._world(la, lo)):
                if not (-40 < sx < self.width() + 40 and -40 < sy < self.height() + 40):
                    continue
                if picked:                       # the picked one: a ring round its foot
                    p.setPen(QPen(QColor(theme.color("bg")), 4))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(QPointF(sx, sy), 7, 7)
                    p.setPen(QPen(QColor(theme.color("accent")), 2))
                    p.drawEllipse(QPointF(sx, sy), 7, 7)
                p.setPen(QPen(QColor(theme.color("bg")), 4))
                p.drawLine(QPointF(sx, sy), QPointF(sx, sy - 16))
                p.setPen(QPen(QColor(theme.color("text")), 2))
                p.drawLine(QPointF(sx, sy), QPointF(sx, sy - 16))
                flag = QPainterPath()
                flag.moveTo(sx + 1, sy - 16)
                flag.lineTo(sx + 11, sy - 12)
                flag.lineTo(sx + 1, sy - 8)
                flag.closeSubpath()
                p.setPen(QPen(QColor(theme.color("bg")), 1.5))
                p.setBrush(QColor(theme.color("accent")))
                p.drawPath(flag)
                if self.zoom >= 7 and name:
                    self._small_text(p, name, sx + 13, sy - 8)

    def _draw_journal(self, p: QPainter):
        """Journal entries written somewhere: a small page (lines on it), the date from zoom 9."""
        for la, lo, label in self.journal:
            for sx, sy in self._near(*self._world(la, lo)):
                if not (-30 < sx < self.width() + 30 and -30 < sy < self.height() + 30):
                    continue
                page = QRectF(sx - 5, sy - 13, 10, 12)
                p.setPen(QPen(QColor(theme.color("bg")), 3))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(page, 2, 2)
                p.setPen(QPen(QColor(theme.color("text")), 1.2))
                p.setBrush(QColor(theme.color("card")))
                p.drawRoundedRect(page, 2, 2)
                for k in range(3):
                    y = sy - 10 + k * 3
                    p.drawLine(QPointF(sx - 3, y), QPointF(sx + 3, y))
                if self.zoom >= 9 and label:
                    self._small_text(p, label, sx + 8, sy - 4)

    def _draw_me(self, p: QPainter):
        """Where you are: a solid dot in a ring."""
        if not self.me:
            return
        for sx, sy in self._near(*self._world(*self.me)):
            ring = QColor(theme.color("text"))
            ring.setAlpha(60)
            p.setPen(Qt.NoPen)
            p.setBrush(ring)
            p.drawEllipse(QPointF(sx, sy), 12, 12)
            p.setPen(QPen(QColor(theme.color("bg")), 2))
            p.setBrush(QColor(theme.color("text")))
            p.drawEllipse(QPointF(sx, sy), 5.5, 5.5)

    def _draw_marker(self, p: QPainter):
        if not self.marker:
            return
        wx, wy = [float(v) for v in map_layers.to_world(self.marker[1], self.marker[0])]
        for sx, sy in self._near(wx, wy):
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
