"""
Getting somewhere on the map (owner, 2026-12-04): places you save, the trail
of where you've been, and how far / which way / how long to anywhere.

    store = Waypoints()                       memory/waypoints.sqlite
    store.add("Camp", 53.07, -4.08)           a waypoint (name, kind, note)
    store.walked(53.07, -4.08)                a trail point (each "This is where I am")
    route(53.07, -4.08, 53.09, -4.10)         → Route(km, bearing, toward, ascent, descent, minutes)
    describe(r) → "2.3 km · bearing 214° (south-west) · about 40 min walking, 180 m up"

Step 1: distance and the first compass bearing along the great circle (true
        north — a magnetic compass differs by the local declination)
Step 2: the climb — ground heights every ~100 m along the line (the map's
        heights, the finest level stored), totting up every rise and drop
Step 3: walking time by Naismith's rule — 5 km an hour, plus an hour for
        every 600 m of climb. Rough ground, loads and the dark all add more.

No Qt here. There's no GPS on a PC: "where you are" is the spot you set on the
Map (This is where I am), and the trail is those spots in order.
"""

import math
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

DB_PATH = Path("memory") / "waypoints.sqlite"
WALK_KMH = 5.0
CLIMB_PER_HOUR = 600.0
SAMPLE_M = 100.0
MAX_SAMPLES = 200
POINTS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
SHORT = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


@dataclass
class Waypoint:
    id: int
    name: str
    lat: float
    lon: float
    kind: str = "flag"
    note: str = ""
    created: float = 0.0


@dataclass
class Route:
    km: float
    bearing: float
    toward: str
    ascent: Optional[int] = None       # metres; None when there are no heights there
    descent: Optional[int] = None
    minutes: int = 0


# ── Step 1 ──────────────────────────────────────────────────────────────────

def km_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Degrees clockwise from true north, setting off from the first point."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def toward(degrees: float) -> str:
    return POINTS[int(((degrees % 360) + 22.5) // 45) % 8]


def short_toward(degrees: float) -> str:
    return SHORT[int(((degrees % 360) + 11.25) // 22.5) % 16]


def _along(lat1, lon1, lat2, lon2, n: int) -> List[Tuple[float, float]]:
    """n+1 points from one end to the other (straight in lat/lon — fine for walking distances)."""
    return [(lat1 + (lat2 - lat1) * i / n, lon1 + (lon2 - lon1) * i / n) for i in range(n + 1)]


# ── Step 2 ──────────────────────────────────────────────────────────────────

class Heights:
    """Ground heights from map/heights.sqlite, one open database and a tile cache."""

    def __init__(self, path: Path = None):
        from core.app import map_heights
        self._mh = map_heights
        self.path = Path(path or map_heights.HEIGHTS_DB)
        self._db = None
        self._tiles = {}
        self._levels = None

    def _open(self):
        if self._db is None and self.path.exists():
            self._db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            self._levels = sorted((z for (z,) in self._db.execute("SELECT DISTINCT z FROM tiles")), reverse=True)
        return self._db

    def at(self, lat: float, lon: float) -> Optional[int]:
        db = self._open()
        if db is None:
            return None
        for z in self._levels:
            x, y, px, py = self._mh.tile_of(lat, lon, z)
            key = (z, x, y)
            if key not in self._tiles:
                row = db.execute("SELECT data FROM tiles WHERE z=? AND x=? AND y=?", (z, x, y)).fetchone()
                self._tiles[key] = self._mh.unpack(row[0]) if row else None
            tile = self._tiles[key]
            if tile is not None:
                return int(tile[py, px])
        return None

    def close(self):
        if self._db is not None:
            self._db.close()
            self._db = None


def climb(lat1, lon1, lat2, lon2, heights: Heights = None) -> Tuple[Optional[int], Optional[int]]:
    """(metres up, metres down) along the straight line; (None, None) without heights."""
    km = km_between(lat1, lon1, lat2, lon2)
    n = max(1, min(MAX_SAMPLES, int(km * 1000 / SAMPLE_M)))
    own = heights is None
    heights = heights or Heights()
    try:
        values = [heights.at(la, lo) for la, lo in _along(lat1, lon1, lat2, lon2, n)]
    finally:
        if own:
            heights.close()
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return None, None
    up = sum(max(0, b - a) for a, b in zip(values, values[1:]))
    down = sum(max(0, a - b) for a, b in zip(values, values[1:]))
    return up, down


# ── Step 3 ──────────────────────────────────────────────────────────────────

def walking_minutes(km: float, ascent: Optional[int]) -> int:
    """Naismith: 5 km/h + 1 hour per 600 m of climb."""
    return int(round(60 * (km / WALK_KMH + (ascent or 0) / CLIMB_PER_HOUR)))


def route(lat1, lon1, lat2, lon2, heights: Heights = None) -> Route:
    km = km_between(lat1, lon1, lat2, lon2)
    b = bearing(lat1, lon1, lat2, lon2)
    up, down = climb(lat1, lon1, lat2, lon2, heights) if km <= 60 else (None, None)
    return Route(km=km, bearing=b, toward=toward(b), ascent=up, descent=down, minutes=walking_minutes(km, up))


def duration(minutes: int) -> str:
    if minutes < 60:
        return f"{max(1, minutes)} min"
    h, m = divmod(minutes, 60)
    return f"{h} h" + (f" {m:02d} min" if m else "")


def describe(r: Route) -> str:
    """'2.3 km · bearing 214° (south-west) · about 40 min walking, 180 m up, 60 m down'."""
    dist = f"{r.km * 1000:.0f} m" if r.km < 1 else f"{r.km:,.1f} km"
    words = f"{dist} · bearing {r.bearing:.0f}° ({r.toward})"
    if r.km <= 60:
        walk = f"about {duration(r.minutes)} walking"
        if r.ascent:
            walk += f", {r.ascent:,} m up"
        if r.descent:
            walk += f", {r.descent:,} m down"
        words += " · " + walk
    return words


# ── The store ───────────────────────────────────────────────────────────────

class Waypoints:
    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS waypoints (id INTEGER PRIMARY KEY, name TEXT, lat REAL, "
                       "lon REAL, kind TEXT DEFAULT 'flag', note TEXT DEFAULT '', created REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS trail (id INTEGER PRIMARY KEY, lat REAL, lon REAL, t REAL)")

    def _db(self):
        return sqlite3.connect(str(self.path))

    def add(self, name: str, lat: float, lon: float, kind: str = "flag", note: str = "") -> int:
        with self._db() as db:
            return db.execute("INSERT INTO waypoints (name, lat, lon, kind, note, created) VALUES (?,?,?,?,?,?)",
                              (name.strip() or "Waypoint", lat, lon, kind, note, time.time())).lastrowid

    def rename(self, wid: int, name: str):
        with self._db() as db:
            db.execute("UPDATE waypoints SET name=? WHERE id=?", (name.strip() or "Waypoint", wid))

    def move(self, wid: int, lat: float, lon: float):
        with self._db() as db:
            db.execute("UPDATE waypoints SET lat=?, lon=? WHERE id=?", (lat, lon, wid))

    def edit(self, wid: int, name: str, note: str = ""):
        with self._db() as db:
            db.execute("UPDATE waypoints SET name=?, note=? WHERE id=?", (name.strip() or "Waypoint", note.strip(), wid))

    def get(self, wid: int) -> Optional[Waypoint]:
        return next((w for w in self.all() if w.id == wid), None)

    def delete(self, wid: int):
        with self._db() as db:
            db.execute("DELETE FROM waypoints WHERE id=?", (wid,))

    def all(self) -> List[Waypoint]:
        with self._db() as db:
            return [Waypoint(*row) for row in db.execute(
                "SELECT id, name, lat, lon, kind, note, created FROM waypoints ORDER BY created")]

    def near(self, lat: float, lon: float, metres: float = 30.0) -> Optional[Waypoint]:
        """The waypoint at (or within a few metres of) this spot."""
        best = min(self.all(), key=lambda w: km_between(lat, lon, w.lat, w.lon), default=None)
        return best if best and km_between(lat, lon, best.lat, best.lon) * 1000 <= metres else None

    def walked(self, lat: float, lon: float):
        """A trail point — skipped when it's the same spot as the last one."""
        trail = self.trail()
        if trail and km_between(trail[-1][0], trail[-1][1], lat, lon) < 0.02:
            return
        with self._db() as db:
            db.execute("INSERT INTO trail (lat, lon, t) VALUES (?,?,?)", (lat, lon, time.time()))

    def trail(self) -> List[Tuple[float, float, float]]:
        with self._db() as db:
            return [tuple(r) for r in db.execute("SELECT lat, lon, t FROM trail ORDER BY t")]

    def clear_trail(self):
        with self._db() as db:
            db.execute("DELETE FROM trail")

    def trail_km(self) -> float:
        t = self.trail()
        return sum(km_between(a[0], a[1], b[0], b[1]) for a, b in zip(t, t[1:]))
