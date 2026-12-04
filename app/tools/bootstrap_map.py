"""
tools/bootstrap_map.py — downloads everything the offline map uses, once.

Run it on a computer with internet; afterwards the map needs none. Safe to
re-run: finished parts are skipped and an interrupted download carries on.

By default the whole world gets the same, middling detail — usable anywhere
rather than sharp in one place (owner, 2026-12-03). A close-up of one area
is optional (--area).

What it fetches (each part can be run on its own with --only):
  world    Natural Earth outlines (public domain): land, lakes, rivers,
           borders, ice — medium detail (1:50m) and fine detail (1:10m)
  places   GeoNames (CC BY 4.0): every town of 1,000+ people worldwide; with
           --countries, every named place in those countries too — springs,
           wells, streams, peaks, passes… → map/locations.db
  heights  how high the ground is (AWS Terrain Tiles, from SRTM, GMTED,
           ETOPO1 …), the whole world, as fine as the card allows: level 8
           (~600 m, ~1.8 GB) or 7 (~1.2 km, ~0.4 GB) → map/heights.sqlite
  local    optional, only with --area: that area close up — finer heights,
           and from OpenStreetMap (ODbL) water points, springs, wells,
           shelters, medical places, streams, roads, tracks, woods →
           map/local.sqlite
  climate  normal weather by month (WorldClim 2.1, CC BY 4.0): average lows,
           highs and rain at 10′ (~18 km) → map/climate.sqlite. The app has
           a 1° copy built in; this is the finer one. Climate zones are
           worked out from it (core/app/climate.py)

Settings (saved in map/map_settings.json, so a re-run remembers them):
  --card 16|32|64|128    the SD card / USB stick it must fit on (default 64).
                         The world heights are the finest level that still
                         fits (8, else 7, else 6). Before anything is
                         downloaded the whole folder is checked against it.
  --area PLACE|LAT,LON   optional: one area to get close up as well (e.g.
                         --area "Macroom" or --area 51.9,-9.0)
  --radius KM            how far around it (default 40)
  --world-heights N      override the world heights level (5–8)
  --local-heights N      close-up heights level (default 12, about 30 m)
  --countries IE,GB      GeoNames country files (default: your area's country)
  --no-local / --no-climate / --all-places   leave out, or add the 1.5 GB world list
  --no-landmarks         leave out the natural landmarks (springs, wells, peaks,
                         passes, caves, waterfalls… worldwide, ~105 MB)

  --list    what it would fetch and how big, with these settings
  --check   what's already here
  --only world,places,heights,local,climate
  --pack-builtin   (for developers) rebuild assets/map/world_50m.json.gz —
                   the medium-detail world the app draws before anything loads —
                   and assets/map/climate_1deg.npz (the built-in 1° normals)
"""

import concurrent.futures
import gzip
import io
import re
import json
import math
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

# Run from anywhere: work in the app folder (one up from tools/) so relative
# paths and `import core…` resolve the same as for main.py
ROOT_DIR = Path(__file__).resolve().parent.parent
os.chdir(ROOT_DIR)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import numpy as np                  # noqa: E402

from core.app import map_heights   # noqa: E402
LAND_TILES = map_heights.LAND_TILES   # land tiles per level (only those are fetched)

MAP_DIR = Path("map")
SETTINGS_FILE = MAP_DIR / "map_settings.json"
VECTOR_DIR = MAP_DIR / "vector"
DOWNLOADS = MAP_DIR / "_downloads"          # zips kept only until they're unpacked
BUILTIN = Path("assets") / "map" / "world_50m.json.gz"
USER_AGENT = "PrometheusMapBootstrap/2.0"
CHUNK = 1 << 16


# ── Settings ───────────────────────────────────────────────────────────────

@dataclass
class MapSettings:
    card_gb: int = 64                              # owner's card since 2026-12-03 (Wikipedia alone ~25 GB)
    card_chosen: bool = False                      # set with --card (else the default above applies)
    world_heights_level: Optional[int] = None      # None = chosen from the card
    local_heights_level: int = 12
    area: Optional[Dict] = None                    # {"name", "lat", "lon", "radius_km"}
    countries: List[str] = field(default_factory=list)
    local_osm: bool = True
    climate: bool = True
    all_places: bool = False
    landmarks: bool = True              # springs, wells, peaks, passes, caves… worldwide (~105 MB)

    auto_level: Optional[int] = None               # the finest level that fits (worked out in main)

    def world_level(self) -> int:
        """World heights detail: as asked, else the finest that fits the card
        (best_world_level), else 7 (~1.2 km at the equator) for a 16 GB card, 8 bigger."""
        if self.world_heights_level is not None:
            return self.world_heights_level
        if self.auto_level is not None:
            return self.auto_level
        return 7 if self.card_gb <= 16 else 8

    @classmethod
    def load(cls) -> "MapSettings":
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            # A card size saved by an older run (when 16 GB was the default) isn't
            # a choice — it kept the world heights at level 6 on the owner's 64 GB
            # card. Only a size given with --card is remembered.
            if not data.get("card_chosen"):
                data.pop("card_gb", None)
            return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self):
        MAP_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


# ── Sources ────────────────────────────────────────────────────────────────

# Natural Earth, pinned to a release so the files never change under us.
NE_RELEASE = "v5.1.2"
NE_URLS = [
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{rel}/geojson/{name}.geojson",
    "https://cdn.jsdelivr.net/gh/nvkelso/natural-earth-vector@{rel}/geojson/{name}.geojson",
]
NE_LAYERS = [
    # (file, what it is, size in bytes — measured 2026-12-02)
    ("ne_50m_land", "land (medium)", 1_636_166),
    ("ne_50m_lakes", "lakes (medium)", 876_018),
    ("ne_50m_rivers_lake_centerlines", "rivers (medium)", 827_318),
    ("ne_50m_admin_0_boundary_lines_land", "borders (medium)", 760_189),
    ("ne_50m_populated_places_simple", "towns (medium)", 850_767),
    ("ne_10m_land", "land (fine)", 10_157_965),
    ("ne_10m_lakes", "lakes (fine)", 5_043_554),
    ("ne_10m_rivers_lake_centerlines", "rivers (fine)", 7_307_743),
    ("ne_10m_admin_0_boundary_lines_land", "borders (fine)", 2_284_669),
    ("ne_10m_glaciated_areas", "ice and glaciers (fine)", 5_876_193),
    ("ne_10m_populated_places_simple", "towns (fine)", 4_932_147),
]
BUILTIN_LAYERS = ["ne_50m_land", "ne_50m_lakes", "ne_50m_rivers_lake_centerlines",
                  "ne_50m_admin_0_boundary_lines_land"]

GEONAMES = "https://download.geonames.org/export/dump/"
GEONAMES_FILES = [
    # (file, what, estimated size in bytes)
    ("cities1000.zip", "towns of 1,000+ people, worldwide (~150,000)", 9_700_000),
    ("countryInfo.txt", "countries", 32_000),
    ("featureCodes_en.txt", "what each kind of place is called", 60_000),
]
COUNTRY_FILE_ESTIMATE = 15_000_000                 # a country's own list, zipped (varies a lot)
ALL_PLACES = ("allCountries.zip", 400_000_000)     # ~1.5 GB unpacked; only with --all-places

TERRAIN_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
# Packed size of a land tile (bytes), measured on 100–200 random land tiles per
# level (2026-12-03). Whole world: level 6 ≈ 0.12 GB, 7 ≈ 0.41 GB, 8 ≈ 1.25 GB
# (each level also needs the coarser ones under it).
PACKED_TILE = {4: 35_000, 5: 35_000, 6: 35_000, 7: 35_000, 8: 27_500}
LOCAL_TILE = 60_000                                 # land tiles close up (no ocean to squash)

OVERPASS_URLS = ["https://overpass-api.de/api/interpreter",
                 "https://overpass.kumi.systems/api/interpreter"]

# WorldClim 2.1 monthly normals 1970–2000 (Fick & Hijmans 2017), 10 arc-minutes
CLIMATE_URL = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_10m_{var}.zip"
CLIMATE_VARS = ("tmin", "tmax", "prec")            # ~3.3 + 3.3 + 0.6 MB zips, deleted after
CLIMATE_ESTIMATE = 19_000_000                      # map/climate.sqlite (measured 18.5 MB)

CREDITS = """Map data in this folder
=======================
Natural Earth (naturalearthdata.com) — public domain.
GeoNames (geonames.org) — CC BY 4.0.
Terrain heights: AWS Terrain Tiles (registry.opendata.aws/terrain-tiles), made from SRTM (NASA),
  GMTED2010 (USGS), ETOPO1 (NOAA), and others — see the Terrain Tiles attribution page.
OpenStreetMap data (local.sqlite) — © OpenStreetMap contributors, ODbL 1.0 (openstreetmap.org/copyright).
Climate normals (climate.sqlite) — WorldClim 2.1: Fick, S.E. and R.J. Hijmans (2017), WorldClim 2:
  new 1-km spatial resolution climate surfaces for global land areas, International Journal of
  Climatology 37(12): 4302-4315 — CC BY 4.0 (worldclim.org).
"""


# ── Downloading ────────────────────────────────────────────────────────────

def fetch(url: str, dest: Optional[Path] = None, tries: int = 3, data: bytes = None,
          timeout: int = 120, quiet: bool = False):
    """
    Get a URL. With dest: saved there (an interrupted download carries on
    from where it stopped), returns the path. Without: returns the bytes.
    Tries again after a pause on a network error.
    """
    last = None
    for attempt in range(tries):
        try:
            headers = {"User-Agent": USER_AGENT}
            have = 0
            if dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                part = dest.with_name(dest.name + ".partial")
                have = part.stat().st_size if part.exists() else 0
                if have:
                    headers["Range"] = f"bytes={have}-"
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if dest is None:
                    return resp.read()
                total = int(resp.headers.get("Content-Length", 0)) + have
                resumed = resp.status == 206
                with open(part, "ab" if resumed else "wb") as f:
                    got = have if resumed else 0
                    while True:
                        chunk = resp.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        if not quiet:
                            _progress(got, total)
                if not quiet:
                    print()
                os.replace(part, dest)
                return dest
        except urllib.error.HTTPError as e:
            if e.code == 416 and dest is not None:          # already complete
                os.replace(dest.with_name(dest.name + ".partial"), dest)
                return dest
            last = f"HTTP {e.code}"
            if e.code in (403, 404):
                break
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            last = str(getattr(e, "reason", e))
        time.sleep(2 * (attempt + 1))
    raise ConnectionError(f"{url} — {last}")


_last_shown = [None]


def _progress(got: int, total: int):
    """One line that updates in place — only when the whole percent (or MB) changes."""
    now = min(100, got * 100 // total) if total else got // 1_000_000
    if now == _last_shown[0]:
        return
    _last_shown[0] = now
    if total:
        print(f"\r    {now:3d}%  {got / 1e6:7.1f} of {total / 1e6:.1f} MB", end="", flush=True)
    else:
        print(f"\r    {got / 1e6:7.1f} MB", end="", flush=True)


# ── Part 1: world outlines ─────────────────────────────────────────────────

def get_world(quiet=False) -> List[str]:
    """Natural Earth GeoJSON → map/vector/. Returns what failed."""
    failed = []
    for name, what, _ in NE_LAYERS:
        dest = VECTOR_DIR / f"{name}.geojson"
        if dest.exists() and dest.stat().st_size > 1000:
            continue
        print(f"  {what}")
        for template in NE_URLS:
            try:
                fetch(template.format(rel=NE_RELEASE, name=name), dest, quiet=quiet)
                break
            except ConnectionError as e:
                last = e
        else:
            print(f"    couldn't get it: {last}")
            failed.append(name)
    return failed


def pack_builtin(vector_dir: Path = VECTOR_DIR, out: Path = BUILTIN, step: float = 0.01) -> Path:
    """
    The medium-detail world the app draws the moment the map opens, before
    any of the downloads load: land, lakes, rivers and borders, coordinates
    rounded to 0.01° (about 1 km — finer than 1:50m data holds), gzipped.
    Format: {"step": 0.01, "layers": {name: [[x0, y0, dx1, dy1, …] per ring/line]}}
    with x/y in steps and each point after the first stored as the change.
    """
    layers = {}
    for name in BUILTIN_LAYERS:
        src = vector_dir / f"{name}.geojson"
        data = json.loads(src.read_text(encoding="utf-8"))
        rings = []
        for feature in data["features"]:
            geom = feature.get("geometry") or {}
            kind, coords = geom.get("type"), geom.get("coordinates") or []
            if kind == "Polygon":
                parts = coords
            elif kind == "MultiPolygon":
                parts = [ring for poly in coords for ring in poly]
            elif kind == "LineString":
                parts = [coords]
            elif kind == "MultiLineString":
                parts = coords
            else:
                continue
            for part in parts:
                flat, px, py = [], None, None
                for lon, lat, *_ in part:
                    x, y = round(lon / step), round(lat / step)
                    if (x, y) == (px, py):
                        continue                  # same spot after rounding
                    flat += [x, y] if px is None else [x - px, y - py]
                    px, py = x, y
                if len(flat) >= 4:
                    rings.append(flat)
        layers[name.replace("ne_50m_", "").replace("_lake_centerlines", "")
                    .replace("admin_0_boundary_lines_land", "borders")] = rings
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"step": step, "source": f"Natural Earth {NE_RELEASE} 1:50m (public domain)",
                          "layers": layers}, separators=(",", ":"))
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as f:
        f.write(payload)
    return out


# ── Part 2: places ─────────────────────────────────────────────────────────

# Kinds of named place kept from the country files (GeoNames feature codes):
# anywhere people live, and what matters when you're on foot
KEEP_FEATURES = {
    "PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC", "PPLL", "PPLX", "PPLF",   # towns, villages, farms
    "SPNG", "SPNS", "WLL", "WLLS", "WTRH", "RSV", "DAM",     # springs, wells, waterholes, reservoirs
    "STM", "STMI", "RV", "LK", "LKS", "PND", "PNDS", "FLLS", "CNL", "BAY", "COVE",
    "MT", "MTS", "PK", "PKS", "HLL", "HLLS", "RDGE", "PASS", "CLF", "VAL", "GRGE",
    "CAVE", "HUT", "SHLT", "BDG", "FRD", "RDJCT", "RD", "TRL",
    "FRST", "WOOD", "MOOR", "BOG", "MRSH", "DSRT", "ISL", "ISLS", "CAPE", "BCH",
    "HSP", "HSPC", "CH", "SCH", "PO", "PS", "RSTN", "ADM1", "ADM2", "AIRF", "AIRP",
}


# Natural landmarks worldwide, from GeoNames' world file (owner, 2026-12-04).
# Measured on the real file: 787,864 of them, 105 MB in locations.db. Hills
# (529k) and streams (992k) are left out on purpose — too many, too little use.
LANDMARK_FEATURES = {
    "SPNG", "SPNS", "SPNT", "WLL", "WLLS", "WTRH", "FLLS", "OAS", "GYSR",   # water
    "PK", "PKS", "MT", "MTS", "VLC",                                        # summits
    "PASS",                                                                 # passes
    "GLCR", "GRGE", "CNYN", "CAVE", "SINK",                                 # the rest
}
LANDMARKS_FILE = "landmarks.txt.gz"           # just those lines, kept (compressed) for rebuilds
LANDMARKS_ESTIMATE = 105_000_000 + 25_000_000


def get_landmarks() -> List[str]:
    """
    Step 1: GeoNames' world file (423 MB zip; skipped if the 1.5 GB world list is here)
    Step 2: only the landmark lines → map/geonames/landmarks.txt.gz
    Step 3: the zip is deleted; build_locations_db adds them
    """
    out = MAP_DIR / "geonames" / LANDMARKS_FILE
    if out.exists():
        return []
    out.parent.mkdir(parents=True, exist_ok=True)
    whole = MAP_DIR / "geonames" / "allCountries.txt"
    dest = DOWNLOADS / ALL_PLACES[0]
    if not whole.exists():
        print(f"  {ALL_PLACES[0]} (423 MB, only while it's sorted)")
        try:
            fetch(GEONAMES + ALL_PLACES[0], dest)
        except ConnectionError as e:
            print(f"    couldn't get it: {e}")
            return ["landmarks"]
    tmp = out.with_name(out.name + ".partial")
    kept = 0
    try:
        if whole.exists():
            source = open(whole, encoding="utf-8", errors="replace")
        else:
            z = zipfile.ZipFile(dest)
            source = io.TextIOWrapper(z.open("allCountries.txt"), encoding="utf-8", errors="replace")
        with source, gzip.open(tmp, "wt", encoding="utf-8") as w:
            for line in source:
                p = line.split("\t", 8)
                if len(p) > 7 and p[7] in LANDMARK_FEATURES:
                    w.write(line)
                    kept += 1
    except (OSError, zipfile.BadZipFile, KeyError) as e:
        print(f"    couldn't read it: {e}")
        tmp.unlink(missing_ok=True)
        return ["landmarks"]
    os.replace(tmp, out)
    if dest.exists():
        dest.unlink()
    print(f"  landmarks: {kept:,}")
    return []


# ── English names ───────────────────────────────────────────────────────────
# GeoNames' main name is often the local one: Irish hills and mountains come as
# "An Da Chich Anann (An Chioch Thoir)" though everyone says the Paps (owner,
# 2026-12-04). Its language-tagged names file (205 MB, kept only while it's read)
# gives the English name of most places; for landmarks with none tagged, an
# untagged alternate that reads as English ("The Paps East") is used.
ALT_NAMES = ("alternateNamesV2.zip", 205_000_000)
ENGLISH_FILE = "english_names.tsv.gz"          # geonameid → English name, for the places kept
ENGLISH_WORDS = {"the", "mountain", "mountains", "mount", "hill", "hills", "lake", "lakes", "falls", "waterfall",
                 "spring", "springs", "well", "wells", "peak", "peaks", "pass", "glen", "cave", "caves", "gorge",
                 "canyon", "river", "valley", "rock", "rocks", "ridge", "paps", "head", "point", "top", "summit",
                 "forest", "wood", "island", "bay", "cliff", "cliffs", "crag", "fell", "moor", "pike"}


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]+", (text or "").lower())}


def english_alternate(name: str, alternates: str) -> str:
    """
    For a landmark with no English name tagged: an alternate that reads as
    English — plain letters, with an English landscape word ("The Paps East",
    "Benbaun Mountain") — when the main name has none. "" if there's none.
    """
    if _words(name) & ENGLISH_WORDS:
        return ""
    picks = [a.strip() for a in (alternates or "").split(",")
             if a.strip() and a.strip() != name and a.strip().isascii() and _words(a) & ENGLISH_WORDS]
    return min(picks, key=len) if picks else ""


def english_or_local(local: str, english: str) -> str:
    """The English name only when it's really another name ("The Paps East" for
    "An Da Chich Anann") — not a spelling of the same one ("Carrauntoohill" for
    "Carrauntoohil", "Killonecaha" for "Killonecaha Hill"): then the original stays."""
    import difflib
    if not english:
        return local
    a, b = english.lower(), local.lower()
    if a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85:
        return local
    return english


def _kept_ids(folder: Path) -> set:
    """The GeoNames ids the place list will hold (the same choice as build_locations_db)."""
    ids = set()
    for src in _place_sources(folder):
        towns_only = src.name.startswith("cities")
        keep = KEEP_FEATURES | LANDMARK_FEATURES
        opener = gzip.open if src.suffix == ".gz" else open
        with opener(src, "rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.split("\t", 8)
                if len(p) > 7 and (towns_only or p[7] in keep) and p[0].isdigit():
                    ids.add(int(p[0]))
    return ids


def get_english_names(folder: Path = None) -> List[str]:
    """
    Step 1: which places the list holds
    Step 2: GeoNames' tagged names, read straight from the zip — for each of
            those places, its English name (preferred > plain; never historic
            or colloquial ones)
    Step 3: map/geonames/english_names.tsv.gz; the zip is deleted
    """
    folder = folder or MAP_DIR / "geonames"
    out = folder / ENGLISH_FILE
    if out.exists():
        return []
    ids = _kept_ids(folder)
    if not ids:
        return []
    dest = DOWNLOADS / ALT_NAMES[0]
    print(f"  {ALT_NAMES[0]} (205 MB, only while it's read — English names)")
    try:
        fetch(GEONAMES + ALT_NAMES[0], dest)
    except ConnectionError as e:
        print(f"    couldn't get it: {e}")
        return [ALT_NAMES[0]]
    best: Dict[int, tuple] = {}
    with zipfile.ZipFile(dest) as z:
        member = next(m for m in z.namelist() if m.endswith("alternateNamesV2.txt"))
        with z.open(member) as raw:
            for line in io.TextIOWrapper(raw, encoding="utf-8", errors="replace"):
                p = line.rstrip("\n").split("\t")
                if len(p) < 8 or p[2] != "en" or not p[1].isdigit():
                    continue
                gid = int(p[1])
                if gid not in ids or p[6] == "1" or p[7] == "1":        # colloquial / historic
                    continue
                rank = (0 if p[4] == "1" else 1, len(p[3]))             # preferred first, then shorter
                if gid not in best or rank < best[gid][0]:
                    best[gid] = (rank, p[3])
    tmp = out.with_name(out.name + ".partial")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        for gid, (_, name) in best.items():
            f.write(f"{gid}\t{name}\n")
    os.replace(tmp, out)
    dest.unlink(missing_ok=True)
    print(f"    {len(best):,} English names")
    return []


def _english_names(folder: Path) -> Dict[int, str]:
    path = folder / ENGLISH_FILE
    if not path.exists():
        return {}
    out = {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            gid, _, name = line.rstrip("\n").partition("\t")
            if gid.isdigit() and name:
                out[int(gid)] = name
    return out


def _place_sources(folder: Path) -> List[Path]:
    return sorted(p for p in list(folder.glob("*.txt")) + list(folder.glob("*.txt.gz"))
                  if p.name not in ("countryInfo.txt", "featureCodes_en.txt"))


def get_places(settings: MapSettings) -> List[str]:
    failed = []
    files = [f for f, _, _ in GEONAMES_FILES] + [f"{c.upper()}.zip" for c in settings.countries]
    if settings.all_places:
        files.append(ALL_PLACES[0])
    for name in files:
        dest = DOWNLOADS / name
        unpacked = MAP_DIR / "geonames" / name.replace(".zip", ".txt")
        if unpacked.exists():
            continue
        print(f"  {name}")
        try:
            fetch(GEONAMES + name, dest)
        except ConnectionError as e:
            print(f"    couldn't get it: {e}")
            failed.append(name)
            continue
        _unpack(dest, MAP_DIR / "geonames", only=(unpacked.name,))
    if settings.landmarks:
        failed += get_landmarks()
    failed += get_english_names()
    build_locations_db()
    return failed


def _unpack(zip_or_file: Path, folder: Path, only=()):
    """A zip → its files in folder (just `only`, if given); a plain file is moved.
    The download is deleted afterwards (it would take the space twice)."""
    folder.mkdir(parents=True, exist_ok=True)
    if zip_or_file.suffix == ".zip":
        with zipfile.ZipFile(zip_or_file) as z:
            for member in z.namelist():
                base = os.path.basename(member)
                if base and (not only or base in only):
                    with z.open(member) as src, open(folder / base, "wb") as out:
                        shutil.copyfileobj(src, out)
        zip_or_file.unlink()
    else:
        os.replace(zip_or_file, folder / zip_or_file.name)


def build_locations_db(folder: Path = MAP_DIR / "geonames", db_path: Path = MAP_DIR / "locations.db"):
    """
    Every GeoNames file present → map/locations.db (the table the app's map
    engine reads). Towns from cities1000 everywhere; from a country file,
    the kinds of place in KEEP_FEATURES (springs, wells, peaks, huts…).
    Rebuilt only when a source file is newer than the database.
    """
    sources = _place_sources(folder)
    if not sources:
        return 0
    english = folder / ENGLISH_FILE
    newest = sources + ([english] if english.exists() else [])
    if db_path.exists() and all(db_path.stat().st_mtime > p.stat().st_mtime for p in newest):
        return -1
    names = _english_names(folder)
    tmp = db_path.with_name(db_path.name + ".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(str(tmp))
    db.execute("""CREATE TABLE locations (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                  lat REAL NOT NULL, lon REAL NOT NULL, feature TEXT, country TEXT,
                  population INTEGER DEFAULT 0, elevation INTEGER DEFAULT 0, timezone TEXT,
                  local_name TEXT DEFAULT '')""")
    count = 0
    for src in sources:
        towns_only = src.name.startswith("cities")
        keep = KEEP_FEATURES | LANDMARK_FEATURES
        opener = gzip.open if src.suffix == ".gz" else open
        with opener(src, "rt", encoding="utf-8", errors="replace") as f:
            rows = []
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 18:
                    continue
                feature = p[7]
                if not towns_only and feature not in keep:
                    continue
                try:
                    elevation = int(p[15]) if p[15] else (int(p[16]) if p[16] and p[16] != "-9999" else 0)
                    # The name people use in English; the local one kept beside it
                    gid, local = int(p[0]), p[1]
                    shown = english_or_local(local, names.get(gid) or (
                        english_alternate(local, p[3]) if feature in LANDMARK_FEATURES else ""))
                    rows.append((gid, shown, float(p[4]), float(p[5]), feature, p[8],
                                 int(p[14] or 0), elevation, p[17], local if shown != local else ""))
                except ValueError:
                    continue
                if len(rows) >= 50_000:
                    db.executemany("INSERT OR REPLACE INTO locations VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
                    count += len(rows)
                    rows = []
            db.executemany("INSERT OR REPLACE INTO locations VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
            count += len(rows)
    for col in ("lat", "lon", "name", "feature", "population", "local_name"):
        db.execute(f"CREATE INDEX idx_{col} ON locations({col})")
    db.commit()
    db.close()
    # Windows: Prometheus may have the old one open — then it waits as .next (core/app/swap.py)
    from core.app import swap
    if not swap.swap_in(tmp, db_path):
        print("  " + swap.WAITING_NOTE)
    print(f"  locations.db: {count:,} places")
    return count


def find_place(name: str) -> Optional[Dict]:
    """A place name → {"name", "lat", "lon", "country"} from the downloaded lists (biggest first)."""
    db_path = MAP_DIR / "locations.db"
    if not db_path.exists():
        return None
    db = sqlite3.connect(str(db_path))
    try:
        town = name.split(",")[0].strip()
        row = db.execute("SELECT name, lat, lon, country FROM locations WHERE name = ? COLLATE NOCASE"
                         " ORDER BY population DESC LIMIT 1", (town,)).fetchone()
        if row is None:
            row = db.execute("SELECT name, lat, lon, country FROM locations WHERE name LIKE ?"
                             " ORDER BY population DESC LIMIT 1", (town + "%",)).fetchone()
        return dict(zip(("name", "lat", "lon", "country"), row)) if row else None
    finally:
        db.close()


def country_at(lat: float, lon: float) -> Optional[str]:
    """The country code of the nearest town (to pick the GeoNames country file)."""
    db_path = MAP_DIR / "locations.db"
    if not db_path.exists():
        return None
    db = sqlite3.connect(str(db_path))
    try:
        row = db.execute("SELECT country FROM locations WHERE population > 0 AND lat BETWEEN ? AND ?"
                         " AND lon BETWEEN ? AND ? ORDER BY (lat-?)*(lat-?)+(lon-?)*(lon-?) LIMIT 1",
                         (lat - 3, lat + 3, lon - 4, lon + 4, lat, lat, lon, lon)).fetchone()
        return row[0] if row else None
    finally:
        db.close()


# ── Part 3 and 4: heights ──────────────────────────────────────────────────

def world_tiles(level: int):
    """Every tile from zoom 0 to level (zoomed-out views need the lower levels too)."""
    return [(z, x, y) for z in range(level + 1) for x in range(2 ** z) for y in range(2 ** z)]


def area_tiles(area: Dict, from_level: int, to_level: int):
    box = map_heights.box_around(area["lat"], area["lon"], area["radius_km"])
    return [t for z in range(from_level, to_level + 1) for t in map_heights.tiles_for_box(*box, z)]


class _KeptConnections:
    """
    One open connection per download thread, used for tile after tile.
    Measured on the terrain tile server (2026-12-03, 16 threads): a new
    connection per tile 66 tiles/s, kept connections 136 tiles/s — each new
    connection spends round trips on its handshake before the tile.
    Any trouble → that thread's connection is dropped and fetch() is used.
    """

    def __init__(self):
        import threading
        self._local = threading.local()

    def _connection(self, parts):
        import http.client
        key = (parts.scheme, parts.hostname, parts.port)
        conn = getattr(self._local, "conn", None)
        if conn is not None and self._local.key == key:
            return conn
        # Step 1: through the computer's proxy when there is one
        proxy = urllib.request.getproxies().get(parts.scheme)
        if proxy and urllib.request.proxy_bypass(parts.hostname):
            proxy = None
        https = parts.scheme == "https"
        cls = http.client.HTTPSConnection if https else http.client.HTTPConnection
        port = parts.port or (443 if https else 80)
        if proxy:
            pp = urllib.parse.urlparse(proxy if "//" in proxy else "http://" + proxy)
            conn = cls(pp.hostname, pp.port or 8080, timeout=60)
            conn.set_tunnel(parts.hostname, port)
        else:
            conn = cls(parts.hostname, port, timeout=60)
        self._local.conn, self._local.key = conn, key
        return conn

    def drop(self):
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
        self._local.conn = None

    def get(self, url: str) -> bytes:
        parts = urllib.parse.urlparse(url)
        try:
            conn = self._connection(parts)
            path = parts.path + (f"?{parts.query}" if parts.query else "")
            conn.request("GET", path, headers={"User-Agent": USER_AGENT})
            resp = conn.getresponse()
            body = resp.read()
            if resp.status == 200:
                return body
        except Exception:
            pass
        # Step 2: anything else (a closed connection, an error page) → plain fetch with retries
        self.drop()
        return fetch(url, tries=4, timeout=60)


def land_check(level: int):
    """
    A test for "does this tile touch land?", for every zoom up to level.
    The map colours heights only inside the land outlines, so a tile that's
    all sea is never seen — it isn't fetched. Measured 2026-12-03 on the
    10m outlines: 47 % of level-8 tiles touch land (30,625 of 65,536).
    Step 1: the land outlines (map/vector 10m if fetched, else the built-in 50m)
    Step 2: painted onto a grid 4 cells per finest tile, every corner point
            marked too (an island smaller than a cell still counts), then grown
            one cell so a coast just crossing a tile's edge keeps it
    Step 3: a tile touches land if any of its cells does
    Returns None (fetch everything) if the outlines can't be read.
    """
    try:
        from core.app import map_layers
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF
        fine = MAP_DIR / "vector" / "ne_10m_land.geojson"
        land = map_layers.load_geojson(fine) if fine.exists() else map_layers.load_builtin()["land"]
        if not land.parts:
            return None
        n = (2 ** level) * 4
        image = QImage(n, n, QImage.Format_Grayscale8)
        image.fill(0)
        painter = QPainter(image)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255))
        for ring in land.parts:
            painter.drawPolygon(QPolygonF([QPointF(x * n, y * n) for x, y in ring]), Qt.WindingFill)
        painter.end()
        grid = np.frombuffer(image.constBits(), np.uint8).reshape(n, image.bytesPerLine())[:, :n] > 0
        for ring in land.parts:
            cells = np.clip((ring * n).astype(int), 0, n - 1)
            grid[cells[:, 1], cells[:, 0]] = True
        grown = grid.copy()
        grown[1:] |= grid[:-1]
        grown[:-1] |= grid[1:]
        grid = grown.copy()
        grid[:, 1:] |= grown[:, :-1]
        grid[:, :-1] |= grown[:, 1:]
    except Exception as e:
        print(f"  (couldn't read the land outlines: {e} — fetching sea tiles too)")
        return None
    by_zoom = {}
    for z in range(level + 1):
        k = n >> z
        by_zoom[z] = grid.reshape(2 ** z, k, 2 ** z, k).any(axis=(1, 3))     # [y, x]
    return lambda t: bool(by_zoom[t[0]][t[2], t[1]]) if t[0] in by_zoom else True


def get_heights(tiles, label: str, workers: int = 16, url: str = None, keep=None) -> int:
    """
    Height tiles → map/heights.sqlite, packed (core/app/map_heights.pack).
    Tiles already stored are skipped, so an interrupted run carries on; with
    keep (land_check), so are tiles it says no to. Coarsest first, on kept
    connections. Returns how many couldn't be fetched.
    """
    url = url or TERRAIN_URL
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    db = map_heights.open_store(MAP_DIR / "heights.sqlite")
    have = set(db.execute("SELECT z, x, y FROM tiles").fetchall())
    wanted = [t for t in tiles if keep is None or keep(t)]
    sea = len(tiles) - len(wanted)
    todo = sorted((t for t in wanted if t not in have), key=lambda t: t[0])
    if not todo:
        print(f"  {label}: all {len(wanted):,} tiles already here")
        db.close()
        return 0
    print(f"  {label}: {len(todo):,} of {len(wanted):,} tiles to fetch"
          + (f" ({sea:,} all-sea tiles left out)" if sea else ""))

    getter = _KeptConnections()

    def one(tile):
        z, x, y = tile
        png = getter.get(url.format(z=z, x=x, y=y))
        return tile, map_heights.pack(map_heights.decode_terrarium(png))

    failed, done, batch = 0, 0, []
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(one, t) for t in todo]):
            try:
                (z, x, y), blob = fut.result()
                batch.append((z, x, y, blob))
            except Exception:
                failed += 1
            done += 1
            if len(batch) >= 200 or done == len(todo):
                db.executemany("INSERT OR REPLACE INTO tiles VALUES (?,?,?,?)", batch)
                db.commit()
                batch = []
                _tile_progress(done, len(todo), failed)
    print()
    db.execute("INSERT OR REPLACE INTO meta VALUES ('source', ?)", (url.split("{")[0],))
    db.execute("INSERT OR REPLACE INTO meta VALUES ('sea_floor', ?)", (str(map_heights.SEA_FLOOR),))
    db.commit()
    db.close()
    return failed


def _tile_progress(done: int, total: int, failed: int):
    print(f"\r    {done:,} / {total:,}" + (f"  ({failed} failed)" if failed else ""), end="", flush=True)


# ── Part 4: local detail from OpenStreetMap ────────────────────────────────

def overpass_query(south, west, north, east) -> str:
    """What's worth having on foot, in the area's box (Overpass QL)."""
    box = f"({south:.5f},{west:.5f},{north:.5f},{east:.5f})"
    return f"""[out:json][timeout:900][maxsize:1073741824];
(
  node["natural"~"^(spring|peak|cave_entrance|saddle)$"]{box};
  node["amenity"~"^(drinking_water|water_point|shelter|hospital|clinic|doctors|pharmacy|fuel)$"]{box};
  node["man_made"~"^(water_well|water_tap|water_tower)$"]{box};
  node["tourism"~"^(alpine_hut|wilderness_hut|camp_site)$"]{box};
  way["waterway"~"^(river|stream|canal|brook)$"]{box};
  way["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|track|path|footway|bridleway)$"]{box};
  way["natural"~"^(water|wood|wetland)$"]{box};
  way["landuse"="forest"]{box};
  way["amenity"~"^(hospital|clinic|pharmacy|shelter)$"]{box};
);
out tags geom;"""


def _kind(tags: Dict) -> str:
    """One word for what a thing is (what the map and the assistant go by)."""
    n, a, m, t = tags.get("natural"), tags.get("amenity"), tags.get("man_made"), tags.get("tourism")
    if n == "spring" or a in ("drinking_water", "water_point") or m in ("water_well", "water_tap", "water_tower"):
        return "water"
    if a in ("hospital", "clinic", "doctors", "pharmacy"):
        return "medical"
    if a == "shelter" or t in ("alpine_hut", "wilderness_hut", "camp_site"):
        return "shelter"
    if n in ("peak", "saddle"):
        return "peak"
    if n == "cave_entrance":
        return "cave"
    if a == "fuel":
        return "fuel"
    if "waterway" in tags:
        return tags["waterway"]                        # river / stream / canal / brook
    if "highway" in tags:
        h = tags["highway"]
        return "track" if h in ("track", "path", "footway", "bridleway") else "road"
    if n == "water":
        return "lake"
    if n == "wetland":
        return "wetland"
    if n == "wood" or tags.get("landuse") == "forest":
        return "wood"
    return "other"


def store_local(data: Dict, db_path: Path = MAP_DIR / "local.sqlite") -> Dict[str, int]:
    """
    Overpass JSON → map/local.sqlite:
      points (id, kind, name, lat, lon, tags)             water, shelter, medical, peaks…
      shapes (id, kind, name, south, west, north, east,   rivers, roads, tracks, woods, lakes;
              coords)                                      coords = zlib'd float32 lat,lon pairs
    """
    import zlib
    from array import array
    tmp = db_path.with_name(db_path.name + ".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(str(tmp))
    db.execute("CREATE TABLE points (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, lat REAL, lon REAL, tags TEXT)")
    db.execute("CREATE TABLE shapes (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, south REAL, west REAL,"
               " north REAL, east REAL, coords BLOB)")
    counts: Dict[str, int] = {}
    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        kind = _kind(tags)
        name = tags.get("name:en") or tags.get("name", "")
        if el.get("type") == "node":
            db.execute("INSERT OR REPLACE INTO points VALUES (?,?,?,?,?,?)",
                       (el["id"], kind, name, el["lat"], el["lon"], json.dumps(tags, ensure_ascii=False)))
        elif el.get("geometry"):
            pts = [(g["lat"], g["lon"]) for g in el["geometry"] if g]
            if len(pts) < 2:
                continue
            lats, lons = [p[0] for p in pts], [p[1] for p in pts]
            flat = array("f", [v for p in pts for v in p])
            db.execute("INSERT OR REPLACE INTO shapes VALUES (?,?,?,?,?,?,?,?)",
                       (el["id"], kind, name, min(lats), min(lons), max(lats), max(lons),
                        zlib.compress(flat.tobytes(), 6)))
        else:
            continue
        counts[kind] = counts.get(kind, 0) + 1
    db.execute("CREATE INDEX idx_points_kind ON points(kind)")
    db.execute("CREATE INDEX idx_points_lat ON points(lat)")
    db.execute("CREATE INDEX idx_shapes_box ON shapes(south, north, west, east)")
    db.commit()
    db.close()
    from core.app import swap
    if not swap.swap_in(tmp, db_path):
        print("  " + swap.WAITING_NOTE)
    return counts


def get_local(settings: MapSettings, overpass_urls=OVERPASS_URLS) -> List[str]:
    failed = []
    area = settings.area
    # Finer heights for the area
    tiles = area_tiles(area, settings.world_level() + 1, settings.local_heights_level)
    if get_heights(tiles, f"close-up heights around {area['name']}"):
        failed.append("some close-up height tiles")
    if not settings.local_osm:
        return failed
    dest = MAP_DIR / "local.sqlite"
    meta = MAP_DIR / "local_area.json"
    if dest.exists() and meta.exists() and json.loads(meta.read_text()) == area:
        print("  OpenStreetMap detail: already here for this area")
        return failed
    print(f"  OpenStreetMap detail within {area['radius_km']} km of {area['name']} (can take a few minutes)")
    query = overpass_query(*map_heights.box_around(area["lat"], area["lon"], area["radius_km"]))
    body = urllib.parse.urlencode({"data": query}).encode()
    for url in overpass_urls:
        try:
            raw = fetch(url, data=body, timeout=1200, tries=2)
            counts = store_local(json.loads(raw))
            meta.write_text(json.dumps(area))
            print("    " + ", ".join(f"{n:,} {k}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])))
            return failed
        except (ConnectionError, ValueError) as e:
            print(f"    {url.split('/')[2]}: {e}")
    failed.append("OpenStreetMap detail")
    return failed


# ── Part 5: climate ────────────────────────────────────────────────────────

def climate_store(folder: Path, dest: Path) -> int:
    """
    WorldClim's 36 monthly grids in folder (wc2.1_10m_{tmin,tmax,prec}_MM.tif)
    → dest: one zlib'd row per latitude band, 36 × columns int16 (lows and
    highs in tenths of a degree, rain in mm; sea = -32768), each value stored
    as the step from its western neighbour (18 MB instead of 25). Returns its size.
    """
    from tools import geotiff
    from core.app import climate
    grids = []
    for var in CLIMATE_VARS:
        for month in range(1, 13):
            g = geotiff.read(folder / f"wc2.1_10m_{var}_{month:02d}.tif")
            d = g.data.astype(np.float32)
            sea = d < -1e4                               # WorldClim's nodata (-3.4e38 / -32768)
            d[sea] = 0
            d = np.round(d * (10 if var != "prec" else 1))
            d[sea] = climate.SEA
            grids.append(np.clip(d, -32768, 32767).astype("<i2"))
    cube = np.stack(grids)                               # 36 × rows × cols
    rows, cols = cube.shape[1:]
    part = dest.with_name(dest.name + ".building")
    part.unlink(missing_ok=True)
    db = sqlite3.connect(str(part))
    db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    db.execute("CREATE TABLE rows (row INTEGER PRIMARY KEY, data BLOB)")
    db.executemany("INSERT INTO meta VALUES (?, ?)", [("rows", str(rows)), ("cols", str(cols)),
                                                       ("source", "WorldClim 2.1 10m, 1970-2000")])
    for r in range(rows):
        row = np.ascontiguousarray(cube[:, r, :])
        if (row[0] == climate.SEA).all():
            continue                                     # all sea: nothing to keep
        steps = row.copy()
        steps[:, 1:] = np.diff(row, axis=1)              # int16 wraps; undone exactly by cumsum
        db.execute("INSERT INTO rows VALUES (?, ?)", (r, zlib.compress(steps.tobytes(), 9)))
    db.commit()
    db.execute("VACUUM")
    db.close()
    from core.app import swap
    if not swap.swap_in(part, dest):
        print("  " + swap.WAITING_NOTE)
        return swap.pending(dest).stat().st_size
    climate.forget()
    return dest.stat().st_size


def pack_builtin_climate(folder: Path):
    """Developers: assets/map/climate_1deg.npz from the 10′ grids (6 × 6 block averages)."""
    from tools import geotiff
    from core.app import climate
    out = {}
    for var in CLIMATE_VARS:
        months = []
        for month in range(1, 13):
            d = geotiff.read(folder / f"wc2.1_10m_{var}_{month:02d}.tif").data.astype(np.float32)
            d[d < -1e4] = np.nan
            h, w = d.shape
            with np.errstate(invalid="ignore"):
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    months.append(np.nanmean(d.reshape(h // 6, 6, w // 6, 6), axis=(1, 3)))
        out[var] = np.stack(months, -1)
    return climate.pack_builtin(out["tmin"], out["tmax"], out["prec"])


def climate_tifs(url: str = CLIMATE_URL) -> Path:
    """The 36 WorldClim grids, downloaded and unzipped (kept until the store is built)."""
    folder = DOWNLOADS / "worldclim"
    for var in CLIMATE_VARS:
        if (folder / f"wc2.1_10m_{var}_12.tif").exists():
            continue
        print(f"  WorldClim {var} (monthly normals, 10′)")
        _unpack(fetch(url.format(var=var), DOWNLOADS / f"wc2.1_10m_{var}.zip"), folder)
    return folder


def get_climate(url: str = CLIMATE_URL) -> List[str]:
    dest = MAP_DIR / "climate.sqlite"
    if dest.exists():
        return []
    folder = DOWNLOADS / "worldclim"
    try:
        climate_tifs(url)
        size = climate_store(folder, dest)
        print(f"    climate.sqlite: {size / 1e6:.1f} MB")
        shutil.rmtree(folder, ignore_errors=True)
        return []
    except (ConnectionError, ValueError, KeyError, OSError, zipfile.BadZipFile) as e:
        print(f"    couldn't get it: {e}\n    (by hand: worldclim.org → WorldClim 2.1 → 10 minutes → "
              f"tmin, tmax, prec; unzip the .tif files into {folder} and run --only climate again)")
        return ["climate"]


# ── Resources overlay (our own list, no download) ─────────────────────────

def build_resource_overlay():
    dest = MAP_DIR / "resources.geojson"
    if dest.exists() and dest.stat().st_size > 1000:
        return
    resources = {
        "type": "FeatureCollection",
        "features": [

            # ── Metal deposits ─────────────────────────────────────────
            _res("Iron Ore — Pilbara, Australia", -23.0, 117.0,
                 "metal", "iron", "World's largest iron ore deposits"),
            _res("Iron Ore — Carajás, Brazil", -6.0, -50.0,
                 "metal", "iron", "Largest iron ore mine on Earth"),
            _res("Iron Ore — Lake Superior, USA/Canada", 47.0, -87.0,
                 "metal", "iron", "Historically major iron ore region"),
            _res("Copper — Atacama, Chile", -22.0, -68.0,
                 "metal", "copper", "World's largest copper reserves"),
            _res("Copper — Zambia/DRC Copperbelt", -13.0, 27.0,
                 "metal", "copper", "Major African copper belt"),
            _res("Copper — Arizona, USA", 33.0, -110.0,
                 "metal", "copper", "Significant copper deposits"),
            _res("Tin — Southeast Asia", 4.0, 101.0,
                 "metal", "tin", "Malaysia/Indonesia/Thailand tin belt"),
            _res("Gold — Witwatersrand, South Africa", -26.5, 27.0,
                 "metal", "gold", "Historically richest gold field"),
            _res("Gold — Nevada, USA", 40.0, -116.0,
                 "metal", "gold", "Carlin Trend gold deposits"),
            _res("Gold — Siberia, Russia", 62.0, 130.0,
                 "metal", "gold", "Major Siberian gold fields"),
            _res("Aluminium/Bauxite — Queensland, Australia", -23.0, 142.0,
                 "metal", "aluminium", "Major bauxite deposits"),
            _res("Lead/Zinc — Broken Hill, Australia", -31.9, 141.4,
                 "metal", "lead_zinc", "World-class lead-zinc deposit"),

            # ── Energy resources ───────────────────────────────────────
            _res("Coal — Appalachia, USA", 37.0, -82.0,
                 "energy", "coal", "Major Appalachian coalfields"),
            _res("Coal — Yorkshire, UK", 53.5, -1.3,
                 "energy", "coal", "Historic UK coalfields"),
            _res("Coal — Ruhr, Germany", 51.5, 7.0,
                 "energy", "coal", "Major European industrial coal"),
            _res("Coal — Silesia, Poland", 50.0, 19.0,
                 "energy", "coal", "Central European coalfields"),
            _res("Coal — Shanxi, China", 37.0, 112.0,
                 "energy", "coal", "World's largest coal province"),
            _res("Coal — Queensland, Australia", -23.0, 148.0,
                 "energy", "coal", "Major Queensland coalfields"),
            _res("Oil — Persian Gulf", 26.0, 50.0,
                 "energy", "oil", "World's largest conventional oil reserves"),
            _res("Oil — West Siberia, Russia", 61.0, 72.0,
                 "energy", "oil", "Major Russian oil fields"),
            _res("Oil — Texas/Gulf Coast, USA", 30.0, -95.0,
                 "energy", "oil", "Major US oil production"),

            # ── Agricultural zones ─────────────────────────────────────
            _res("Fertile — Mississippi Valley, USA", 37.0, -90.0,
                 "agriculture", "fertile_soil",
                 "World's most productive agricultural land"),
            _res("Fertile — North European Plain", 52.0, 15.0,
                 "agriculture", "fertile_soil",
                 "Highly productive temperate agricultural zone"),
            _res("Fertile — Ganges Plain, India", 25.0, 83.0,
                 "agriculture", "fertile_soil",
                 "Major South Asian agricultural zone"),
            _res("Fertile — Yangtze Delta, China", 31.0, 120.0,
                 "agriculture", "fertile_soil",
                 "World's most intensive rice cultivation"),
            _res("Fertile — Pampas, Argentina", -34.0, -62.0,
                 "agriculture", "fertile_soil",
                 "South American breadbasket"),
            _res("Fertile — Ukrainian Steppe", 49.0, 32.0,
                 "agriculture", "fertile_soil",
                 "Chernozem — world's richest agricultural soil"),
            _res("Fertile — Murray-Darling, Australia", -34.0, 145.0,
                 "agriculture", "fertile_soil",
                 "Australia's primary food production zone"),

            # ── Salt deposits ──────────────────────────────────────────
            _res("Salt — Salar de Uyuni, Bolivia", -20.1, -67.6,
                 "mineral", "salt",
                 "World's largest salt flat — critical for preservation"),
            _res("Salt — Bonneville, USA", 40.7, -113.0,
                 "mineral", "salt", "Major North American salt flat"),
            _res("Salt — Sahara salt flats", 27.0, 9.0,
                 "mineral", "salt", "Numerous salt deposits across Sahara"),
            _res("Salt — Dead Sea region", 31.5, 35.5,
                 "mineral", "salt", "Extremely high salinity — mineral rich"),

            # ── Freshwater ─────────────────────────────────────────────
            _res("Freshwater — Great Lakes, North America", 45.0, -84.0,
                 "water", "freshwater",
                 "21% of world's surface fresh water"),
            _res("Freshwater — Lake Baikal, Russia", 53.5, 108.0,
                 "water", "freshwater",
                 "World's largest freshwater lake by volume"),
            _res("Freshwater — Amazon Basin, Brazil", -3.0, -60.0,
                 "water", "freshwater",
                 "20% of world's river discharge"),
            _res("Freshwater — Congo Basin", -4.0, 24.0,
                 "water", "freshwater",
                 "Second largest river by discharge"),
            _res("Freshwater — Ogallala Aquifer, USA", 38.0, -100.0,
                 "water", "groundwater",
                 "Major underground aquifer — Great Plains"),

            # ── Timber ────────────────────────────────────────────────
            _res("Timber — Pacific Northwest, USA/Canada", 48.0, -122.0,
                 "resource", "timber", "Major temperate rainforest timber"),
            _res("Timber — Boreal Forest, Canada", 55.0, -95.0,
                 "resource", "timber", "World's largest boreal forest"),
            _res("Timber — Boreal Forest, Russia (Taiga)", 60.0, 90.0,
                 "resource", "timber", "World's largest forest — Siberian taiga"),
            _res("Timber — Amazon Rainforest", -5.0, -60.0,
                 "resource", "timber",
                 "World's most biodiverse forest — use sustainably"),

            # ── Flint/stone ────────────────────────────────────────────
            _res("Flint — English/Danish Chalk Downs", 51.5, 0.5,
                 "mineral", "flint",
                 "High quality flint for tools — chalk downlands"),
            _res("Flint — Normandy, France", 49.5, 0.5,
                 "mineral", "flint", "Quality flint in chalk formations"),

            # ── Geothermal ─────────────────────────────────────────────
            _res("Geothermal — Iceland", 65.0, -19.0,
                 "energy", "geothermal",
                 "Abundant geothermal energy — volcanic island"),
            _res("Geothermal — Yellowstone, USA", 44.5, -110.5,
                 "energy", "geothermal",
                 "Major geothermal zone — volcanic hotspot"),
            _res("Geothermal — New Zealand", -38.0, 176.0,
                 "energy", "geothermal",
                 "Taupo Volcanic Zone — significant geothermal"),
        ]
    }
    dest.write_text(json.dumps(resources, indent=2))


def _res(name, lat, lon, category, resource_type, description):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"name": name, "category": category, "resource_type": resource_type,
                           "description": description}}


# ── Sizes and the card ─────────────────────────────────────────────────────

def estimate(settings: MapSettings) -> List[tuple]:
    """(part, bytes kept on disk) with these settings — before anything is fetched."""
    parts = [("World outlines", sum(size for _, _, size in NE_LAYERS))]
    places = sum(size for _, _, size in GEONAMES_FILES) * 4 + COUNTRY_FILE_ESTIMATE * 4 * len(settings.countries)
    if settings.all_places:
        places += ALL_PLACES[1] * 4
    parts.append(("Places", places))
    if settings.landmarks:
        parts.append(("Natural landmarks (worldwide)", LANDMARKS_ESTIMATE))
    level = settings.world_level()
    world = sum(LAND_TILES.get(z, 4 ** z) * PACKED_TILE.get(z, 30_000) for z in range(level + 1))
    parts.append((f"World heights (level {level})", world))
    if settings.area:
        tiles = area_tiles(settings.area, level + 1, settings.local_heights_level)
        local = len(tiles) * LOCAL_TILE
        if settings.local_osm:
            local += int(25_000_000 * (settings.area["radius_km"] / 40) ** 2)
        parts.append((f"Close-up of {settings.area['name']}", local))
    if settings.climate:
        parts.append(("Climate map", CLIMATE_ESTIMATE))
    return parts


def folder_size(path: Path) -> int:
    return sum(p.stat().st_size for p in Path(path).rglob("*") if p.is_file())


def best_world_level(settings: MapSettings) -> int:
    """The finest world heights level (8, 7, then 6) whose map still fits the
    card with everything else in the folder."""
    for level in (8, 7, 6):
        settings.auto_level = level
        if check_card(settings, quiet=True):
            return level
    return 6


def check_card(settings: MapSettings, force: bool = False, quiet: bool = False) -> bool:
    """Will the whole portable folder still fit the card once the map is in?"""
    from tools.make_portable import card_limit_gib
    limit = card_limit_gib(settings.card_gb) * 2 ** 30
    have_map = folder_size(MAP_DIR) if MAP_DIR.exists() else 0
    others = folder_size(ROOT_DIR) - have_map
    planned = sum(size for _, size in estimate(settings))
    total = others + max(planned, have_map)
    if quiet:
        return total <= limit
    print(f"  Folder without the map: {others / 2**30:.2f} GB · map: ~{planned / 2**30:.2f} GB"
          f" · card holds {limit / 2**30:.0f} GB")
    if total <= limit:
        return True
    print(f"  That's {total / 2**30:.1f} GB — more than a {settings.card_gb} GB card holds.\n"
          f"  Choose a bigger --card, a smaller --radius or --world-heights, or --force to fetch anyway.")
    return force


# ── Running it ─────────────────────────────────────────────────────────────

PARTS = ("world", "places", "heights", "local", "climate")


def describe(settings: MapSettings):
    print("Settings (map/map_settings.json):")
    why = ("as set with --world-heights" if settings.world_heights_level is not None
           else "the finest that fits the card")
    print(f"  card {settings.card_gb} GB ({'--card' if settings.card_chosen else 'the default; --card to change'})"
          f" · world heights level {settings.world_level()} ({why})"
          f" · close-up level {settings.local_heights_level}")
    a = settings.area
    where = a and (a["name"] if a["name"].startswith(f"{a['lat']:.3f}") else
                   f"{a['name']} ({a['lat']:.3f}, {a['lon']:.3f})")
    print(f"  area: {where}, {a['radius_km']} km" if a else
          "  close-up: none — the whole world at the same detail (--area PLACE adds one)")
    print(f"  GeoNames countries: {', '.join(settings.countries) or 'none yet'}"
          f"{' + the whole world list' if settings.all_places else ''}")
    print("  natural landmarks: " + ("springs, wells, peaks, passes, caves… worldwide" if settings.landmarks
                                     else "off (--landmarks to add)"))
    print("\nWhat it keeps on disk (estimates):")
    for name, size in estimate(settings):
        print(f"  {name:<34} {size / 1e6:8.0f} MB")
    print(f"  {'Total':<34} {sum(s for _, s in estimate(settings)) / 1e6:8.0f} MB")


def show_check():
    for label, path in (("World outlines", VECTOR_DIR), ("Places", MAP_DIR / "locations.db"),
                        ("Heights", MAP_DIR / "heights.sqlite"), ("Close-up detail", MAP_DIR / "local.sqlite"),
                        ("Climate", MAP_DIR / "climate.sqlite")):
        if not path.exists():
            print(f"  —  {label}: not yet")
            continue
        size = folder_size(path) if path.is_dir() else path.stat().st_size
        extra = ""
        if path.name == "heights.sqlite":
            db = sqlite3.connect(str(path))
            rows = db.execute("SELECT z, COUNT(*) FROM tiles GROUP BY z ORDER BY z").fetchall()
            db.close()
            extra = " · " + ", ".join(f"level {z}: {n:,}" for z, n in rows)
        if path.name == "locations.db":
            db = sqlite3.connect(str(path))
            marks = ",".join(f"'{f}'" for f in LANDMARK_FEATURES)
            towns = db.execute("SELECT COUNT(*) FROM locations WHERE feature LIKE 'PPL%'").fetchone()[0]
            lands = db.execute(f"SELECT COUNT(*) FROM locations WHERE feature IN ({marks})").fetchone()[0]
            db.close()
            extra = f" · {towns:,} towns, {lands:,} natural landmarks" + ("" if lands else " (not yet)")
        print(f"  ok {label}: {size / 1e6:.0f} MB{extra}")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Download the offline map data (see the top of this file).")
    ap.add_argument("--card", type=int, help="SD card / USB stick size in GB (16, 32, 64, 128; default 64)")
    ap.add_argument("--area", help="your area: a place name or LAT,LON")
    ap.add_argument("--radius", type=float, help="close-up radius in km (default 40)")
    ap.add_argument("--world-heights", type=int, choices=range(4, 9), help="world heights level")
    ap.add_argument("--local-heights", type=int, choices=range(9, 15), help="close-up heights level")
    ap.add_argument("--countries", help="GeoNames country codes, e.g. IE,GB")
    ap.add_argument("--no-local", action="store_true", help="no OpenStreetMap detail")
    ap.add_argument("--no-climate", action="store_true")
    ap.add_argument("--no-landmarks", action="store_true", help="no springs, peaks, passes, caves…")
    ap.add_argument("--landmarks", action="store_true", help="springs, peaks, passes, caves… (the default)")
    ap.add_argument("--all-places", action="store_true", help="also the 1.5 GB world list of every place")
    ap.add_argument("--only", help="comma list of: " + ", ".join(PARTS))
    ap.add_argument("--list", action="store_true", help="what it would fetch, and sizes")
    ap.add_argument("--check", action="store_true", help="what's already here")
    ap.add_argument("--force", action="store_true", help="fetch even if it won't fit the card")
    ap.add_argument("--pack-builtin", action="store_true", help="(developers) rebuild " + str(BUILTIN))
    args = ap.parse_args(argv)

    # Step 1: settings — what's given now, else what was chosen last time
    s = MapSettings.load()
    if args.card:
        s.card_gb = args.card
        s.card_chosen = True
    if args.world_heights is not None:
        s.world_heights_level = args.world_heights
    if args.local_heights is not None:
        s.local_heights_level = args.local_heights
    if args.countries:
        s.countries = [c.strip().upper() for c in args.countries.split(",") if c.strip()]
    if args.no_local:
        s.local_osm = False
    if args.no_climate:
        s.climate = False
    if args.no_landmarks:
        s.landmarks = False
    if args.landmarks:
        s.landmarks = True
    if args.all_places:
        s.all_places = True
    if args.radius and s.area:
        s.area["radius_km"] = args.radius

    if args.pack_builtin:
        get_world()
        out = pack_builtin()
        print(f"{out}: {out.stat().st_size / 1e6:.2f} MB")
        size = pack_builtin_climate(climate_tifs())
        print(f"assets/map/climate_1deg.npz: {size / 1e6:.2f} MB")
        return 0
    if args.check:
        show_check()
        return 0

    only = set(args.only.split(",")) if args.only else set(PARTS)
    failed = []

    # Step 2: the area — a name needs the place list first
    if args.area:
        try:
            lat, lon = (float(v) for v in args.area.split(","))
            s.area = {"name": f"{lat:.3f}, {lon:.3f}", "lat": lat, "lon": lon}
        except ValueError:
            if not (MAP_DIR / "locations.db").exists():
                print("Getting the list of towns first, to find that place…")
                failed += get_places(s)
            found = find_place(args.area)
            if not found:
                print(f"Couldn't find “{args.area}” — give it as LAT,LON instead.")
                return 1
            s.area = {"name": found["name"], "lat": found["lat"], "lon": found["lon"]}
            if not s.countries and found.get("country"):
                s.countries = [found["country"]]
        s.area["radius_km"] = args.radius or (s.area or {}).get("radius_km") or 40
        if not s.countries:
            code = country_at(s.area["lat"], s.area["lon"])
            s.countries = [code] if code else []
    if s.world_heights_level is None and not args.pack_builtin:
        s.auto_level = best_world_level(s)          # as fine as the card allows
    s.save()

    describe(s)
    if args.list:
        return 0
    print()
    if not check_card(s, args.force):
        return 1
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    (MAP_DIR / "CREDITS.txt").write_text(CREDITS, encoding="utf-8")

    # Step 3: each part in turn; one failing doesn't stop the rest
    if "world" in only:
        print("\nWorld outlines")
        failed += get_world()
    if "places" in only:
        print("\nPlaces")
        failed += get_places(s)
        build_resource_overlay()
    if "heights" in only:
        print("\nHeights")
        level = s.world_level()
        if get_heights(world_tiles(level), f"whole world to level {level}", keep=land_check(level)):
            failed.append("some world height tiles")
    if "local" in only:
        if s.area:
            print("\nClose-up")
            failed += get_local(s)
        else:
            print("\nClose-up: none (the world is the same detail everywhere; --area PLACE adds one)")
    if "climate" in only and s.climate:
        print("\nClimate")
        failed += get_climate()

    shutil.rmtree(DOWNLOADS, ignore_errors=True)
    print(f"\nMap data: {folder_size(MAP_DIR) / 1e6:.0f} MB in {MAP_DIR.resolve()}")
    if failed:
        print("Not fetched (run again to retry): " + ", ".join(failed))
        return 1
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
