"""
Normal weather for any spot on Earth, by month — no network.

What "normal" means here: the 1970–2000 averages of WorldClim 2.1 (Fick &
Hijmans 2017, CC BY 4.0) — each month's average low and high and its rain
(or snow, as water). Two copies:

  built in   assets/map/climate_1deg.npz — 1° cells (~110 km), land only,
             temperatures to the half degree (0.6 MB, always there)
  close up   map/climate.sqlite — 10′ cells (~18 km, 18 MB), from
             tools/bootstrap_map.py (its "climate" part)

The climate zone (Köppen–Geiger, e.g. "Cfb — mild, wet all year") is worked
out from the same months with the standard rules (Beck et al. 2018), so
the zone and the numbers always agree.

    n = normals(53.07, -4.07)
    n.low[11], n.high[11], n.rain[11]      # December, °C / °C / mm
    n.zone, zone_words(n.zone)
    month_line(n, 12)                       # "Normal for December: 1 to 6 °C, 160 mm of rain"
"""

import io
import math
import sqlite3
import threading
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

import numpy as np

_APP = Path(__file__).resolve().parent.parent.parent
BUILTIN = _APP / "assets" / "map" / "climate_1deg.npz"
MAP_DIR = _APP / "map"
STORE_NAME = "climate.sqlite"
SEA = -32768                       # what a sea cell holds in the stores
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")


@dataclass
class Normals:
    low: List[float]               # average daily low per month, °C
    high: List[float]              # average daily high per month, °C
    rain: List[float]              # rain + snow as water per month, mm
    lat: float
    lon: float
    detail: str                    # "10′" (downloaded) or "1°" (built in)
    zone: str = ""

    def mean(self, m: int) -> float:
        return (self.low[m] + self.high[m]) / 2


# ── The two stores ─────────────────────────────────────────────────────────

class _Builtin:
    """1° cells, land only: a land mask plus per-month values for land cells."""

    def __init__(self, path: Path):
        z = np.load(path)
        land = np.unpackbits(z["land"])[:180 * 360].reshape(180, 360).astype(bool)
        self.index = np.full((180, 360), -1, dtype=np.int32)
        self.index[land] = np.arange(int(land.sum()))
        # Temperatures are stored as (t + 75) × 2 in a byte; rain in whole mm
        self.low = z["tmin"].astype(np.float32) / 2 - 75
        self.high = z["tmax"].astype(np.float32) / 2 - 75
        self.rain = z["prec"].astype(np.float32)

    def at(self, lat: float, lon: float):
        r, c = _cell(lat, lon, 1.0, 180, 360)
        i = _nearest_land(lambda rr, cc: self.index[rr, cc] >= 0, r, c, 180, 360, reach=1)
        if i is None:
            return None
        k = self.index[i]
        return self.low[:, k], self.high[:, k], self.rain[:, k]


class _Store:
    """10′ cells: one zlib'd row per latitude band — 36 × columns int16
    (12 lows ×10, 12 highs ×10, 12 rains in mm), sea = SEA, stored as steps
    from the western neighbour."""

    def __init__(self, path: Path):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        meta = dict(self.db.execute("SELECT key, value FROM meta"))
        self.rows, self.cols = int(meta["rows"]), int(meta["cols"])
        self.cell = 180.0 / self.rows
        self._lock = threading.Lock()
        self._row = lru_cache(maxsize=32)(self._read_row)

    def _read_row(self, r: int):
        with self._lock:
            got = self.db.execute("SELECT data FROM rows WHERE row = ?", (r,)).fetchone()
        if not got:
            return None
        steps = np.frombuffer(zlib.decompress(got[0]), dtype="<i2").reshape(36, self.cols)
        return np.cumsum(steps, axis=1, dtype=np.int16)          # each value was its step from the west

    def at(self, lat: float, lon: float):
        r, c = _cell(lat, lon, self.cell, self.rows, self.cols)

        def land(rr, cc):
            row = self._row(rr)
            return row is not None and row[0, cc] != SEA
        found = _nearest_land(land, r, c, self.rows, self.cols, reach=2)
        if found is None:
            return None
        v = self._row(found[0])[:, found[1]].astype(np.float32)
        return v[0:12] / 10, v[12:24] / 10, v[24:36]


def _cell(lat, lon, size, rows, cols):
    r = min(rows - 1, max(0, int((90 - lat) / size)))
    c = int(((lon + 180) % 360) / size) % cols
    return r, c


def _nearest_land(is_land, r, c, rows, cols, reach):
    """The cell itself, else the nearest land cell within `reach` (a coast)."""
    for d in range(reach + 1):
        best = None
        for dr in range(-d, d + 1):
            for dc in range(-d, d + 1):
                if max(abs(dr), abs(dc)) != d:
                    continue
                rr, cc = r + dr, (c + dc) % cols
                if 0 <= rr < rows and is_land(rr, cc):
                    dist = dr * dr + dc * dc
                    if best is None or dist < best[0]:
                        best = (dist, (rr, cc))
        if best:
            return best[1]
    return None


_lock = threading.Lock()
_loaded = {}


def _stores(map_dir: Path = None):
    """[close-up store?, built-in] — opened once each."""
    folder = Path(map_dir) if map_dir else MAP_DIR
    key = str(folder)
    with _lock:
        if key not in _loaded:
            found = []
            path = folder / STORE_NAME
            if path.exists():
                try:
                    found.append(("10′", _Store(path)))
                except Exception:
                    pass
            if BUILTIN.exists():
                found.append(("1°", _Builtin(BUILTIN)))
            _loaded[key] = found
        return _loaded[key]


def forget():
    """After the bootstrap adds a store (or in tests)."""
    with _lock:
        _loaded.clear()


def normals(lat: float, lon: float, map_dir: Path = None) -> Optional[Normals]:
    """This spot's months, from the finest copy there is. None out at sea."""
    for detail, store in _stores(map_dir):
        got = store.at(lat, lon)
        if got is not None:
            low, high, rain = ([round(float(v), 1) for v in a] for a in got)
            n = Normals(low, high, rain, lat, lon, detail)
            n.zone = koppen(n.low, n.high, n.rain, lat)
            return n
    return None


def available(map_dir: Path = None) -> str:
    """'10′', '1°' or '' — the finest copy there is."""
    stores = _stores(map_dir)
    return stores[0][0] if stores else ""


# ── Climate zone (Köppen–Geiger, Beck et al. 2018 rules) ───────────────────

def koppen(low, high, rain, lat: float) -> str:
    t = [(a + b) / 2 for a, b in zip(low, high)]
    p = list(rain)
    mat, tcold, thot = sum(t) / 12, min(t), max(t)
    total = sum(p)
    # Summer is April–September in the north, October–March in the south
    summer_months = range(3, 9) if lat >= 0 else (9, 10, 11, 0, 1, 2)
    summer = [p[m] for m in summer_months]
    winter = [p[m] for m in range(12) if m not in summer_months]
    psdry, pswet, pwdry, pwwet = min(summer), max(summer), min(winter), max(winter)
    # Step 1: the dryness line
    if sum(winter) >= 0.7 * total:
        threshold = 2 * mat
    elif sum(summer) >= 0.7 * total:
        threshold = 2 * mat + 28
    else:
        threshold = 2 * mat + 14
    # Step 2: polar first (a cold desert is still polar), then dry, then the rest
    if thot <= 10:
        return "ET" if thot > 0 else "EF"
    if total < 10 * threshold:
        return ("BW" if total < 5 * threshold else "BS") + ("h" if mat >= 18 else "k")
    if tcold >= 18:
        if min(p) >= 60:
            return "Af"
        return "Am" if min(p) >= 100 - total / 25 else "Aw"
    group = "C" if tcold > 0 else "D"
    if psdry < 40 and psdry < pwwet / 3:
        second = "s"
    elif pwdry < pswet / 10:
        second = "w"
    else:
        second = "f"
    warm = sum(1 for v in t if v >= 10)
    if thot >= 22:
        third = "a"
    elif warm >= 4:
        third = "b"
    elif group == "D" and tcold < -38:
        third = "d"
    else:
        third = "c"
    return group + second + third


ZONE_WORDS = {
    "Af": "tropical rainforest — hot and wet all year",
    "Am": "tropical monsoon — hot, with a short dry season",
    "Aw": "tropical savanna — hot, with a long dry season",
    "BWh": "hot desert", "BWk": "cold desert",
    "BSh": "hot steppe — dry grassland", "BSk": "cold steppe — dry grassland",
    "Csa": "Mediterranean — hot dry summers, mild wet winters",
    "Csb": "Mediterranean — warm dry summers, mild wet winters",
    "Csc": "Mediterranean — cool dry summers",
    "Cwa": "humid subtropical — dry winters, hot summers",
    "Cwb": "subtropical highland — dry winters, mild summers",
    "Cwc": "subtropical highland — dry winters, cool summers",
    "Cfa": "humid subtropical — wet all year, hot summers",
    "Cfb": "oceanic — mild, wet all year",
    "Cfc": "subpolar oceanic — cool, wet all year",
    "Dsa": "continental — hot dry summers, cold winters",
    "Dsb": "continental — warm dry summers, cold winters",
    "Dsc": "subarctic — dry summers, long cold winters",
    "Dsd": "subarctic — dry summers, extremely cold winters",
    "Dwa": "continental — dry cold winters, hot summers",
    "Dwb": "continental — dry cold winters, warm summers",
    "Dwc": "subarctic — dry, long cold winters",
    "Dwd": "subarctic — dry, extremely cold winters",
    "Dfa": "continental — wet all year, hot summers, cold winters",
    "Dfb": "continental — wet all year, warm summers, cold winters",
    "Dfc": "subarctic — long cold winters, short cool summers",
    "Dfd": "subarctic — extremely cold winters",
    "ET": "tundra — no month warmer than 10 °C",
    "EF": "ice cap — frozen all year",
}


def zone_words(zone: str) -> str:
    return ZONE_WORDS.get(zone, "")


def biome_for(zone: str, lat: float) -> str:
    """The map's survival biome (map_engine.SURVIVAL_CONTEXT keys) for a zone."""
    if not zone:
        return ""
    if zone in ("Af", "Am"):
        return "Tropical Rainforest"
    if zone == "Aw":
        return "Tropical Savanna"
    if zone == "BWh":
        return "Subtropical Desert"
    if zone == "BWk":
        return "Cold Desert"
    if zone.startswith("BS"):
        return "Steppe / Dry Grassland"
    if zone.startswith("Cs"):
        return "Mediterranean / Grassland"
    if zone.startswith("C"):
        return "Temperate Forest"
    if zone[0] == "D":
        return "Boreal Forest (Taiga)" if zone[2] in "cd" else "Temperate Forest"
    if zone == "ET":
        if abs(lat) >= 60:
            return "Arctic / Tundra" if lat > 0 else "Subantarctic"
        return "Mountain Tundra"
    if zone == "EF":
        return "Antarctic" if lat < -60 else "Ice Cap"
    return ""


# ── Words ──────────────────────────────────────────────────────────────────

def _deg(v: float) -> str:
    return f"{v:.0f}".replace("-0", "0") if abs(v) >= 0.5 else "0"


def month_line(n: Normals, month: int) -> str:
    """'Normal for December: 1 to 6 °C, 160 mm of rain' (month 1–12)."""
    m = month - 1
    rain = n.rain[m]
    wet = ("snow or rain" if n.high[m] <= 1 else "rain")
    rain_words = "almost no rain" if rain < 5 else f"{rain:.0f} mm of {wet}"
    return f"Normal for {MONTHS[m]}: {_deg(n.low[m])} to {_deg(n.high[m])} °C, {rain_words}"


def compare(n: Normals, month: int, temp_c: float) -> str:
    """How a temperature someone measured sits against the month's normal."""
    m = month - 1
    low, high = n.low[m], n.high[m]
    if temp_c > high + 1:
        return f"{temp_c - high:.0f} °C above the usual high"
    if temp_c < low - 1:
        return f"{low - temp_c:.0f} °C below the usual low"
    return "about normal"


def frost_months(n: Normals) -> List[int]:
    """Months (1–12) whose average low is below freezing."""
    return [m + 1 for m in range(12) if n.low[m] < 0]


def pack_builtin(low, high, rain, out: Path = BUILTIN):
    """Bootstrap / owner: the 1° copy from 1° block averages (rows × 360 × 12
    arrays, NaN at sea). Temperatures to the half degree in one byte each."""
    land = ~np.isnan(low[..., 0])
    to_byte = lambda a: np.clip(np.round((a[land] + 75) * 2), 0, 255).astype(np.uint8).T.copy()
    buf = io.BytesIO()
    np.savez_compressed(buf, land=np.packbits(land), tmin=to_byte(low), tmax=to_byte(high),
                        prec=np.clip(np.round(rain[land]), 0, 32767).astype(np.int16).T.copy())
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(buf.getvalue())
    return Path(out).stat().st_size
