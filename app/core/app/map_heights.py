"""
Heights for the map: how high the ground is, in metres.

Stored in map/heights.sqlite as map tiles (the usual web-map grid: zoom z,
column x, row y; 256 × 256 heights each). tools/bootstrap_map.py fills it from
the AWS Terrain Tiles ("terrarium" PNGs, built from SRTM, GMTED, ETOPO1 and
others) — the whole world down to a middle zoom, and your own area closer.

Packed form (about 3.5× smaller than the PNGs it came from):
  Step 1: heights rounded to whole metres, sea floor flattened at -450 m
          (ocean depth isn't needed; land below sea level is kept — the
          Dead Sea shore is about -430 m. Flattening at -50 m saved 20 % but
          lost those places, measured 2026-12-02)
  Step 2: each row stored as the change from the height to its left
          (neighbouring ground is similar, so the numbers are small)
  Step 3: zlib (level 6)
"""

import math
import sqlite3
import zlib
from pathlib import Path
from typing import Optional

import numpy as np

TILE = 256
SEA_FLOOR = -450         # anything deeper is stored as this
HIGHEST = 9000

HEIGHTS_DB = Path("map") / "heights.sqlite"


# ── Packing ────────────────────────────────────────────────────────────────

# World heights fetch only tiles that touch land (tools/bootstrap_map.land_check):
# how many per level on the 10m outlines (measured 2026-12-03; 87,381 → 42,286
# tiles to level 8). The Map data summary counts a level complete against these.
LAND_TILES = {0: 1, 1: 4, 2: 16, 3: 61, 4: 214, 5: 700, 6: 2353, 7: 8312, 8: 30625}


def decode_terrarium(png: bytes) -> np.ndarray:
    """A terrarium PNG → heights in metres (float, 256 × 256).
    Read with Qt (already installed) rather than adding an image library."""
    from PySide6.QtGui import QImage
    image = QImage.fromData(png)
    if image.isNull():
        raise ValueError("not an image")
    image = image.convertToFormat(QImage.Format_RGB888)
    w, h, line = image.width(), image.height(), image.bytesPerLine()
    rgb = np.frombuffer(image.constBits(), np.uint8).reshape(h, line)[:, :w * 3]
    rgb = rgb.reshape(h, w, 3).astype(np.int32)
    return rgb[..., 0] * 256 + rgb[..., 1] + rgb[..., 2] / 256 - 32768


def pack(heights: np.ndarray) -> bytes:
    """Heights (metres) → the stored bytes."""
    whole = np.clip(np.round(heights), SEA_FLOOR, HIGHEST).astype(np.int32)
    steps = np.diff(whole, axis=1, prepend=0).astype("<i2")
    # zlib level 6: 4.7 ms a tile; 9 took 23 ms for 1 % smaller (measured 2026-12-03)
    return zlib.compress(steps.tobytes(), 6)


def unpack(blob: bytes) -> np.ndarray:
    """The stored bytes → heights in whole metres (int32, 256 × 256)."""
    steps = np.frombuffer(zlib.decompress(blob), "<i2").reshape(TILE, TILE)
    return np.cumsum(steps.astype(np.int32), axis=1)


# ── Tile maths (Web Mercator, the grid every web map uses) ────────────────

def tile_of(lat: float, lon: float, z: int):
    """The tile (x, y) and the position inside it (px, py) for a point."""
    lat = max(-85.0511, min(85.0511, lat))
    n = 2 ** z
    fx = (lon + 180.0) / 360.0 * n
    rad = math.radians(lat)
    fy = (1.0 - math.log(math.tan(rad) + 1.0 / math.cos(rad)) / math.pi) / 2.0 * n
    x, y = min(n - 1, int(fx)), min(n - 1, int(fy))
    return x, y, int((fx - x) * TILE), int((fy - y) * TILE)


def tiles_for_box(south: float, west: float, north: float, east: float, z: int):
    """Every tile at zoom z that touches the box (lat/lon degrees)."""
    x0, y0, _, _ = tile_of(north, west, z)
    x1, y1, _, _ = tile_of(south, east, z)
    return [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]


def box_around(lat: float, lon: float, radius_km: float):
    """(south, west, north, east) of a square reaching radius_km each way."""
    dlat = radius_km / 111.32
    dlon = radius_km / (111.32 * max(0.05, math.cos(math.radians(lat))))
    return (max(-85.0, lat - dlat), max(-180.0, lon - dlon),
            min(85.0, lat + dlat), min(180.0, lon + dlon))


# ── Reading ────────────────────────────────────────────────────────────────

def open_store(path: Path = HEIGHTS_DB) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), check_same_thread=False)
    db.execute("CREATE TABLE IF NOT EXISTS tiles (z INTEGER, x INTEGER, y INTEGER, data BLOB,"
               " PRIMARY KEY (z, x, y)) WITHOUT ROWID")
    db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    return db


def height_at(lat: float, lon: float, path: Path = HEIGHTS_DB, deepest: int = 15) -> Optional[int]:
    """Ground height in metres at a point, from the closest zoom stored (None: no data)."""
    if not Path(path).exists():
        return None
    db = sqlite3.connect(str(path))
    try:
        for z in range(deepest, -1, -1):
            x, y, px, py = tile_of(lat, lon, z)
            row = db.execute("SELECT data FROM tiles WHERE z=? AND x=? AND y=?", (z, x, y)).fetchone()
            if row:
                return int(unpack(row[0])[py, px])
        return None
    finally:
        db.close()
