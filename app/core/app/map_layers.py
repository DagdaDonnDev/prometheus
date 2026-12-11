"""
What the flat map draws, read and ready for any tile (no Qt here; the
drawing is ui/dialogs/flat_map.py).

The map is the usual web-map grid (Web Mercator): at zoom z the world is
2^z × 2^z tiles of 256 px. Positions are kept as "world" fractions — x and
y from 0 to 1 across the whole map — so a tile is just a box in them.

Layers, best first, each falling back to what's there:
  outlines  the fine 1:10m Natural Earth files (map/vector, from
            tools/bootstrap_map.py) once loaded; the 1:50m world built into
            the app (assets/map/world_50m.json.gz) before that or without them
  heights   map/heights.sqlite (core/app/map_heights.py): the tile itself,
            or a piece of a coarser one, enlarged
  close-up  map/local.sqlite (OpenStreetMap): streams, roads, tracks, woods,
            water points, shelters, medical places
  places    map/locations.db (GeoNames), else Natural Earth's towns
"""

import gzip
import json
import math
import sqlite3
import threading
import zlib
from array import array
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from core.app import map_heights

MAP_DIR = Path("map")
BUILTIN = Path(__file__).resolve().parent.parent.parent / "assets" / "map" / "world_50m.json.gz"
MAX_LAT = 85.0511
FINE_FROM_ZOOM = 5          # the 1:10m outlines from this zoom on (1:50m is enough further out)
LOCAL_FROM_ZOOM = 10        # OpenStreetMap detail from here


# ── Positions ──────────────────────────────────────────────────────────────

def to_world(lon, lat):
    """Degrees → world fractions (x right, y down), numpy or plain floats."""
    lat = np.clip(lat, -MAX_LAT, MAX_LAT)
    x = (np.asarray(lon) + 180.0) / 360.0
    rad = np.radians(lat)
    y = (1.0 - np.log(np.tan(rad) + 1.0 / np.cos(rad)) / math.pi) / 2.0
    return x, y


def to_lonlat(x: float, y: float) -> Tuple[float, float]:
    lon = x * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y))))
    return lon, lat


def tile_box(z: int, x: int, y: int):
    """(x0, y0, x1, y1) of a tile in world fractions."""
    n = 2 ** z
    return x / n, y / n, (x + 1) / n, (y + 1) / n


# ── Outlines ───────────────────────────────────────────────────────────────

class Shapes:
    """Rings or lines in world fractions, with a box each to find them quickly."""

    def __init__(self, parts: List[np.ndarray]):
        self.parts = [p for p in parts if len(p) >= 2]
        if self.parts:
            self.boxes = np.array([[p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()]
                                   for p in self.parts])
        else:
            self.boxes = np.zeros((0, 4))

    def within(self, x0, y0, x1, y1) -> List[np.ndarray]:
        if not len(self.boxes):
            return []
        b = self.boxes
        hit = (b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0)
        return [self.parts[i] for i in np.nonzero(hit)[0]]


def trim_to_box(ring: np.ndarray, x0, y0, x1, y1, pixel: float) -> np.ndarray:
    """
    Only the points of a ring or line that matter for one tile, so a huge
    coastline (Eurasia is one ring) doesn't cost a tile its whole length:
    Step 1: a point whose neighbours on both sides are past the same edge of
            the box as it is can go — the straight line that replaces it stays
            past that edge, so nothing inside the box changes (fill or line);
            one edge at a time
    Step 2: points closer together than one pixel become one
    """
    if len(ring) <= 4:
        return ring
    # One edge at a time: a run of points all past the SAME edge shrinks to its
    # two ends. (Doing all four edges at once could join a point past the left
    # edge to one past the top with a line straight across the tile.)
    for past in (lambda r: r[:, 0] < x0, lambda r: r[:, 0] > x1,
                 lambda r: r[:, 1] < y0, lambda r: r[:, 1] > y1):
        if len(ring) <= 4:
            break
        out = past(ring)
        keep = np.ones(len(ring), bool)
        keep[1:-1] = ~(out[:-2] & out[1:-1] & out[2:])
        ring = ring[keep]
    q = np.round(ring / pixel)
    if len(q) > 2:
        same = np.all(q[1:] == q[:-1], axis=1)
        ring = ring[np.concatenate([[True], ~same])]
    return ring


def _from_lonlat(lonlat: np.ndarray) -> np.ndarray:
    x, y = to_world(lonlat[:, 0], lonlat[:, 1])
    return np.column_stack([x, y])


def load_builtin(path: Path = BUILTIN) -> Dict[str, Shapes]:
    """The 1:50m world in the app: land, lakes, rivers, borders."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    step = data["step"]
    out = {}
    for name, rings in data["layers"].items():
        parts = [_from_lonlat(np.cumsum(np.array(flat, dtype=np.float64).reshape(-1, 2), axis=0) * step)
                 for flat in rings]
        out[name] = Shapes(parts)
    return out


FINE_FILES = {"land": "ne_10m_land", "lakes": "ne_10m_lakes", "rivers": "ne_10m_rivers_lake_centerlines",
              "borders": "ne_10m_admin_0_boundary_lines_land", "ice": "ne_10m_glaciated_areas"}


def load_geojson(path: Path) -> Shapes:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    parts = []
    for feature in data.get("features", []):
        geom = feature.get("geometry") or {}
        kind, coords = geom.get("type"), geom.get("coordinates") or []
        if kind == "Polygon":
            rings = coords
        elif kind == "MultiPolygon":
            rings = [r for poly in coords for r in poly]
        elif kind == "LineString":
            rings = [coords]
        elif kind == "MultiLineString":
            rings = coords
        else:
            continue
        for ring in rings:
            arr = np.array([pt[:2] for pt in ring], dtype=np.float64)
            if len(arr) >= 2:
                parts.append(_from_lonlat(arr))
    return Shapes(parts)


class Layers:
    """Everything the tiles need. The fine outlines load on a thread the first
    time they're wanted; until then the built-in world is used."""

    def __init__(self, map_dir: Path = MAP_DIR):
        self.map_dir = Path(map_dir)
        self.coarse = load_builtin()
        self.fine: Optional[Dict[str, Shapes]] = None
        self._fine_lock = threading.Lock()
        self._fine_started = False
        self.on_fine_ready = None              # called (from the loading thread) once they're in
        self.places = Places(self.map_dir)
        self.landmarks = Landmarks(self.map_dir)

    # Outlines for a zoom
    def outlines(self, z: int) -> Dict[str, Shapes]:
        if z >= FINE_FROM_ZOOM and self.fine_available():
            if self.fine is not None:
                return self.fine
            self._start_fine()
        return self.coarse

    def fine_available(self) -> bool:
        return (self.map_dir / "vector" / (FINE_FILES["land"] + ".geojson")).exists()

    def _start_fine(self):
        with self._fine_lock:
            if self._fine_started:
                return
            self._fine_started = True

        def load():
            fine = {}
            for name, stem in FINE_FILES.items():
                path = self.map_dir / "vector" / f"{stem}.geojson"
                try:
                    fine[name] = load_geojson(path) if path.exists() else self.coarse.get(name, Shapes([]))
                except (OSError, ValueError):
                    fine[name] = self.coarse.get(name, Shapes([]))
            self.fine = fine
            if self.on_fine_ready:
                self.on_fine_ready()
        threading.Thread(target=load, daemon=True, name="map-fine-outlines").start()

    # Heights for a tile (None: nothing stored that covers it)
    def heights(self, z: int, x: int, y: int) -> Optional[np.ndarray]:
        path = self.map_dir / "heights.sqlite"
        if not path.exists():
            return None
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            for zz in range(z, -1, -1):
                shift = z - zz
                row = db.execute("SELECT data FROM tiles WHERE z=? AND x=? AND y=?",
                                 (zz, x >> shift, y >> shift)).fetchone()
                if not row:
                    continue
                h = map_heights.unpack(row[0]).astype(np.float32)
                if shift == 0:
                    return h
                # A piece of the coarser tile, enlarged to 256 × 256
                size = 256 >> shift
                if size < 2:
                    return None
                ox, oy = (x - ((x >> shift) << shift)) * size, (y - ((y >> shift) << shift)) * size
                piece = h[oy:oy + size, ox:ox + size]
                return enlarge(piece, 256 // size)
            return None
        finally:
            db.close()

    # OpenStreetMap close-up within a tile
    def local(self, z: int, x: int, y: int):
        """([(kind, name, ring in world fractions)], [(kind, name, wx, wy)]) for the tile."""
        path = self.map_dir / "local.sqlite"
        if z < LOCAL_FROM_ZOOM or not path.exists():
            return [], []
        x0, y0, x1, y1 = tile_box(z, x, y)
        west, north = to_lonlat(x0, y0)
        east, south = to_lonlat(x1, y1)
        pad = (east - west) * 0.05
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            shapes = []
            for kind, name, blob in db.execute(
                    "SELECT kind, name, coords FROM shapes WHERE north >= ? AND south <= ? AND east >= ? AND west <= ?",
                    (south - pad, north + pad, west - pad, east + pad)):
                flat = array("f", zlib.decompress(blob))
                pts = np.array(flat, dtype=np.float64).reshape(-1, 2)          # lat, lon pairs
                wx, wy = to_world(pts[:, 1], pts[:, 0])
                shapes.append((kind, name, np.column_stack([wx, wy])))
            points = []
            if z >= 12:
                for kind, name, lat, lon in db.execute(
                        "SELECT kind, name, lat, lon FROM points WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                        (south, north, west, east)):
                    wx, wy = to_world(lon, lat)
                    points.append((kind, name, float(wx), float(wy)))
            return shapes, points
        finally:
            db.close()

    def has_local(self) -> bool:
        return (self.map_dir / "local.sqlite").exists()


# ── Place names ────────────────────────────────────────────────────────────

# Smallest town shown at each zoom (people); GeoNames places with no
# population (springs, peaks…) from zoom 11
POPULATION_FOR_ZOOM = [(3, 5_000_000), (4, 2_000_000), (5, 700_000), (6, 250_000), (7, 80_000),
                       (8, 25_000), (9, 8_000), (10, 2_000), (11, 0)]


def population_needed(zoom: float) -> int:
    need = 10_000_000
    for z, pop in POPULATION_FOR_ZOOM:
        if zoom >= z:
            need = pop
    return need


# Names as people there say them (owner, 2026-12-03: "its just derry not
# london derry"). The map data spells some places differently; add more here.
NAME_FIXES = {
    "Londonderry/Derry": "Derry", "Derry/Londonderry": "Derry", "Londonderry": "Derry",
    "Londonderry County Borough": "Derry",
}


def place_name(name: str) -> str:
    """A place's name as the map writes it (NAME_FIXES applied)."""
    return NAME_FIXES.get(name, name)


class Places:
    """Names to write on the map: GeoNames' locations.db if downloaded,
    else Natural Earth's towns."""

    def __init__(self, map_dir: Path = MAP_DIR):
        self.db_path = Path(map_dir) / "locations.db"
        self._towns = None
        self.map_dir = Path(map_dir)

    def _natural_earth(self):
        if self._towns is None:
            towns = []
            for stem in ("ne_10m_populated_places_simple", "ne_50m_populated_places_simple"):
                path = self.map_dir / "vector" / f"{stem}.geojson"
                if not path.exists():
                    continue
                for f in json.loads(path.read_text(encoding="utf-8")).get("features", []):
                    p = f.get("properties") or {}
                    lon, lat = (f.get("geometry") or {}).get("coordinates", [None, None])[:2]
                    if lon is None:
                        continue
                    towns.append((place_name(p.get("name") or ""), float(lon), float(lat),
                                  int(p.get("pop_max") or 0), "PPL"))
                break                                   # the fine list if there, else the medium one
            self._towns = towns
        return self._towns

    def visible(self, west, south, east, north, zoom: float, limit: int = 250):
        """[(name, lon, lat, population, kind)], biggest first."""
        need = population_needed(zoom)
        if self.db_path.exists():
            db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            try:
                # Towns only: springs, peaks… have their own layer (Landmarks).
                # A big area → find them by population (few places have millions;
                # by position it walked ~960k rows: 230 ms a redraw); a small one → by position
                big = (north - south) * (east - west) > 50
                lat, lon = ("+lat", "+lon") if big else ("lat", "lon")
                rows = db.execute(
                    f"SELECT name, lon, lat, population, feature FROM locations WHERE {lat} BETWEEN ? AND ? "
                    f"AND {lon} BETWEEN ? AND ? AND population >= ? AND feature LIKE 'PPL%' "
                    "ORDER BY population DESC LIMIT ?",
                    (south, north, west, east, need, limit)).fetchall()
            finally:
                db.close()
            return [(place_name(r[0]),) + tuple(r[1:]) for r in rows]
        towns = [t for t in self._natural_earth()
                 if west <= t[1] <= east and south <= t[2] <= north and t[3] >= need]
        towns.sort(key=lambda t: -t[3])
        return towns[:limit]


# ── Natural landmarks (springs, wells, peaks, passes, caves…) ──────────────
#
# In map/locations.db with the towns (tools/bootstrap_map.py, GeoNames).
# Shown from LANDMARKS_FROM_ZOOM, named from NAMES_FROM_ZOOM.

LANDMARK_KINDS = {
    "water": {"SPNG", "SPNS", "SPNT", "WLL", "WLLS", "WTRH", "FLLS", "OAS", "GYSR"},
    "summit": {"PK", "PKS", "MT", "MTS", "VLC"},
    "pass": {"PASS"},
    "other": {"GLCR", "GRGE", "CNYN", "CAVE", "SINK"},
}
LANDMARK_WORDS = {
    "SPNG": "spring", "SPNS": "sulphur spring", "SPNT": "hot spring", "WLL": "well", "WLLS": "wells",
    "WTRH": "waterhole", "FLLS": "waterfall", "OAS": "oasis", "GYSR": "geyser", "PK": "peak", "PKS": "peaks",
    "MT": "mountain", "MTS": "mountains", "VLC": "volcano", "PASS": "pass", "GLCR": "glacier", "GRGE": "gorge",
    "CNYN": "canyon", "CAVE": "cave", "SINK": "sinkhole",
}
LANDMARKS_FROM_ZOOM = 9
NAMES_FROM_ZOOM = 11


def landmark_kind(feature: str) -> str:
    for kind, codes in LANDMARK_KINDS.items():
        if feature in codes:
            return kind
    return ""


def _codes(kinds) -> str:
    return ",".join(f"'{c}'" for k in kinds for c in sorted(LANDMARK_KINDS[k]))


class Landmarks:
    def __init__(self, map_dir: Path = MAP_DIR):
        self.db_path = Path(map_dir) / "locations.db"

    def visible(self, west, south, east, north, zoom: float, limit: int = 300):
        """[(name, lon, lat, kind, elevation)] in the box: water first, then the highest ground."""
        if zoom < LANDMARKS_FROM_ZOOM or not self.db_path.exists():
            return []
        db = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        try:
            box = (south, north, west, east)
            # "+feature": look up the area by its latitude index — left to itself SQLite
            # chose the feature index and walked every mountain in the world (139 ms → 1 ms)
            water = db.execute(
                f"SELECT name, lon, lat, feature, elevation FROM locations WHERE lat BETWEEN ? AND ? "
                f"AND lon BETWEEN ? AND ? AND +feature IN ({_codes(['water'])}) LIMIT ?", box + (limit // 2,)).fetchall()
            land = db.execute(
                f"SELECT name, lon, lat, feature, elevation FROM locations WHERE lat BETWEEN ? AND ? "
                f"AND lon BETWEEN ? AND ? AND +feature IN ({_codes(['summit', 'pass', 'other'])}) "
                f"ORDER BY elevation DESC LIMIT ?", box + (limit - len(water),)).fetchall()
        except sqlite3.Error:
            return []
        finally:
            db.close()
        return [(place_name(n), lon, lat, landmark_kind(f), e or 0) for n, lon, lat, f, e in water + land]


class Lookups:
    """
    Place and landmark queries off the drawing thread (owner, 2026-12-11:
    "giant freeze when going to map on usb" — every redraw read the 150 MB
    places file on the window's thread; cold reads from a USB stick take
    seconds). `get` answers from what's been looked up, else starts the
    lookup on one background thread and answers with the last result of
    that kind meanwhile (drawn by coordinates, so it still sits right);
    `on_ready()` is called from that thread when a result arrives.
    """

    KEEP = 48                          # results kept
    WAITING = 8                        # lookups waiting at most (oldest dropped)

    def __init__(self, on_ready=None):
        from collections import OrderedDict
        self.on_ready = on_ready
        self._done = OrderedDict()     # key → rows
        self._last = {}                # kind → rows of the newest result
        self._wanted = OrderedDict()   # key → (fn, args)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread = None

    @staticmethod
    def key(kind, west, south, east, north, zoom):
        """The box snapped outward to a quarter of its size, so small moves reuse it."""
        step_x = max((east - west) / 4, 1e-4)
        step_y = max((north - south) / 4, 1e-4)
        snap = lambda v, step, up: round((math.ceil(v / step) if up else math.floor(v / step)) * step, 6)
        return (kind, max(-180.0, snap(west, step_x, False)), max(-90.0, snap(south, step_y, False)),
                min(180.0, snap(east, step_x, True)), min(90.0, snap(north, step_y, True)), round(zoom, 1))

    def get(self, kind, fn, west, south, east, north, zoom):
        k = self.key(kind, west, south, east, north, zoom)
        with self._lock:
            if k in self._done:
                self._done.move_to_end(k)
                return self._done[k]
            self._wanted[k] = (fn, k[1:5] + (zoom,))
            self._wanted.move_to_end(k)
            while len(self._wanted) > self.WAITING:
                self._wanted.popitem(last=False)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, daemon=True, name="map-lookups")
                self._thread.start()
            self._wake.set()
            return self._last.get(kind, [])

    def forget(self):
        with self._lock:
            self._done.clear()

    def _work(self):
        while True:
            self._wake.wait()
            with self._lock:
                if not self._wanted:
                    self._wake.clear()
                    continue
                k, (fn, args) = self._wanted.popitem(last=True)      # the newest first
            try:
                rows = fn(*args)
            except Exception:
                rows = []
            with self._lock:
                self._done[k] = rows
                self._last[k[0]] = rows
                while len(self._done) > self.KEEP:
                    self._done.popitem(last=False)
            if self.on_ready:
                try:
                    self.on_ready()
                except RuntimeError:                  # the map was closed
                    return


LEVELS_CACHE = "heights_levels.json"


def heights_levels(map_dir: Path = MAP_DIR, quick: bool = False):
    """
    (world level, deepest level) of map/heights.sqlite; None when it isn't
    there, "unreadable" when SQLite can't read it.

    Counting the tiles per level walks the whole table — ~5,000 scattered
    reads for a level-8 world, which on a USB stick froze the window for
    a long time (owner, 2026-12-11). So the answer is kept next to the file
    (heights_levels.json, keyed by its size and time) and `quick` returns
    "checking" instead of counting when that's out of date.
    """
    import json as _json
    import sqlite3 as _sq
    d = Path(map_dir)
    heights = d / "heights.sqlite"
    if not heights.exists():
        return None
    # Step 1: the remembered answer, if the file hasn't changed since
    st = heights.stat()
    sig = f"{st.st_size}:{int(st.st_mtime)}"
    try:
        kept = _json.loads((d / LEVELS_CACHE).read_text(encoding="utf-8"))
        if kept.get("sig") == sig:
            return kept["world"], kept["deepest"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    if quick:
        return "checking"
    # Step 2: count (a level is there when nearly all its LAND tiles are —
    # the sea isn't fetched, so counting against 4^z said "level 3" for a
    # complete level 8 download)
    try:
        db = _sq.connect(f"file:{heights}?mode=ro", uri=True)
        try:
            from core.app.map_heights import LAND_TILES
            counts = dict(db.execute("SELECT z, COUNT(*) FROM tiles GROUP BY z"))
        finally:
            db.close()
    except _sq.Error:
        return "unreadable"
    world = max((z for z, n in counts.items()
                 if n >= 0.9 * min(4 ** z, LAND_TILES.get(z, 4 ** z * 0.35))), default=0)
    deepest = max(counts, default=0)
    # Step 3: remember it (a read-only card just counts again next time)
    try:
        (d / LEVELS_CACHE).write_text(_json.dumps({"sig": sig, "world": world, "deepest": deepest}),
                                      encoding="utf-8")
    except OSError:
        pass
    return world, deepest


def summary(map_dir: Path = MAP_DIR, quick: bool = False) -> str:
    """One line on what the map has to draw from (the Map screen's foot).
    `quick`: never count height tiles here (see heights_levels)."""
    d = Path(map_dir)
    parts = ["Outlines: fine" if (d / "vector" / "ne_10m_land.geojson").exists() else "Outlines: built-in"]
    levels = heights_levels(d, quick)
    if levels is None:
        parts.append("Heights: not downloaded")
    elif levels == "checking":
        parts.append("Heights: checking…")
    elif levels == "unreadable":
        parts.append("Heights: unreadable")
    else:
        world, deepest = levels
        parts.append(f"Heights: world to level {world}" + (f", your area to {deepest}" if deepest > world else ""))
    parts.append("Places: GeoNames" if (d / "locations.db").exists() else
                 "Places: towns only (GeoNames not downloaded)")
    parts.append("Close-up: OpenStreetMap" if (d / "local.sqlite").exists() else "Close-up: not downloaded")
    missing = not (d / "locations.db").exists() or levels is None
    return " · ".join(parts) + ("  —  more with tools/bootstrap_map.py" if missing else "")


# ── Shaded relief ──────────────────────────────────────────────────────────

def enlarge(piece: np.ndarray, rep: int) -> np.ndarray:
    """A coarse piece of heights blown up smoothly (bilinear). Copying each
    value into a block (as it used to) made hills into flat terraces with
    sharp steps — the shading saw no slope inside each block, so a zoomed-in
    Ireland looked flat."""
    n = piece.shape[0]
    pos = np.clip((np.arange(n * rep) + 0.5) / rep - 0.5, 0, n - 1)
    i0 = np.floor(pos).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    f = (pos - i0)[:, None]
    rows = piece[i0] * (1 - f) + piece[i1] * f                 # down
    g = (pos - i0)[None, :]
    return rows[:, i0] * (1 - g) + rows[:, i1] * g              # across


def height_tint(h: np.ndarray) -> np.ndarray:
    """0 (sea level) … 1 (3,000 m+), spread so the first few hundred metres
    count most: 100 m ≈ 0.3, 300 m ≈ 0.5, 1,000 m ≈ 0.75. (A straight 0–2,500 m
    scale gave almost all of Ireland and Britain the same colour.)"""
    return np.clip(np.log1p(np.maximum(h, 0) / 40.0) / math.log1p(3000 / 40.0), 0, 1)


def hillshade(h: np.ndarray, z: int, lat: float, azimuth: float = 315.0, altitude: float = 45.0) -> np.ndarray:
    """Light from the north-west on the heights: 0 (dark) … 1 (lit), 0.7 ≈ flat.
    Slopes are exaggerated — a lot zoomed out, less close in — so hill country
    like Wicklow or Kerry shows, not just the Alps."""
    metres_per_px = 40075016.0 * max(0.05, math.cos(math.radians(lat))) / (256 * 2 ** z)
    exaggerate = max(2.0, 36.0 / (1 + z))
    # (the usual hillshade: rows run south, columns east)
    d_row, d_col = np.gradient(h.astype(np.float32) * exaggerate, metres_per_px)
    slope = math.pi / 2 - np.arctan(np.hypot(d_row, d_col))
    aspect = np.arctan2(-d_row, d_col)
    az, alt = math.radians(azimuth), math.radians(altitude)
    shade = math.sin(alt) * np.sin(slope) + math.cos(alt) * np.cos(slope) * np.cos(az - aspect)
    return np.clip(shade, 0, 1)
