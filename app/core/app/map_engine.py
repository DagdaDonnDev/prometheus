"""
Map Engine
==========
Loads and queries all offline map data.
Serves vector geometry for rendering.
Handles location lookup, reverse geocoding, resource queries.

No internet required after tools/bootstrap_map.py has been run.
"""

import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Optional, List, Dict, Tuple, Any
from dataclasses import dataclass


MAP_DIR = Path("map")


# ── Data classes ───────────────────────────────────────────────────────────

def _toward(lat1, lon1, lat2, lon2) -> str:
    """Which way from the first spot to the second: north, north-east, …"""
    import math
    y = math.sin(math.radians(lon2 - lon1)) * math.cos(math.radians(lat2))
    x = (math.cos(math.radians(lat1)) * math.sin(math.radians(lat2))
         - math.sin(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.cos(math.radians(lon2 - lon1)))
    bearing = (math.degrees(math.atan2(y, x)) + 360) % 360
    return ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][
        int((bearing + 22.5) // 45) % 8]


def describe_landmark(f: Dict) -> str:
    """'Carrauntoohil (peak, 1,038 m) — 4.5 km south'."""
    what = f["what"] + (f", {f['height']:,} m" if f["kind"] == "summit" and f["height"] > 0 else "")
    where = f"{f['km']:.1f} km {f['toward']}" if f["km"] >= 0.1 else "right here"
    return (f"{f['name']} ({what})" if f["name"] else what.capitalize()) + f" — {where}"


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def _fold(text: str) -> str:
    """Lower case without accents: "São Paulo" → "sao paulo"."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower()


@dataclass
class Location:
    name:       str
    lat:        float
    lon:        float
    feature:    str
    country:    str
    population: int
    elevation:  int
    local_name: str = ""        # the local name when the English one is shown ("An Da Chich Anann")

@dataclass
class Resource:
    name:          str
    lat:           float
    lon:           float
    category:      str
    resource_type: str
    description:   str

@dataclass
class MapBounds:
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float

    @classmethod
    def from_centre(cls, lat: float, lon: float, radius_deg: float):
        return cls(
            min_lat=lat - radius_deg,
            max_lat=lat + radius_deg,
            min_lon=lon - radius_deg,
            max_lon=lon + radius_deg,
        )


# ── Biome definitions ──────────────────────────────────────────────────────

# The biome comes from the climate zone (core/app/climate.py, worked out from
# the month-by-month normals) — these latitude bands are only the fallback
# for a spot the climate data doesn't cover (out at sea)
BIOME_RULES = [
    # (lat_min, lat_max, description, color_hint)
    (66.5,  90.0, "Arctic / Tundra",           "#e8f4f8"),
    (55.0,  66.5, "Boreal Forest (Taiga)",      "#2d6a2d"),
    (40.0,  55.0, "Temperate Forest",           "#4a8a4a"),
    (30.0,  40.0, "Mediterranean / Grassland",  "#c8b560"),
    (23.5,  30.0, "Subtropical Desert",         "#e8d080"),
    (10.0,  23.5, "Tropical Savanna",           "#8ab840"),
    (-10.0, 10.0, "Tropical Rainforest",        "#1a6a1a"),
    (-23.5,-10.0, "Tropical Savanna",           "#8ab840"),
    (-30.0,-23.5, "Subtropical Desert",         "#e8d080"),
    (-40.0,-30.0, "Mediterranean / Grassland",  "#c8b560"),
    (-55.0,-40.0, "Temperate Forest",           "#4a8a4a"),
    (-66.5,-55.0, "Subantarctic",               "#9ab8b8"),
    (-90.0,-66.5, "Antarctic",                  "#ffffff"),
]

SURVIVAL_CONTEXT = {
    "Arctic / Tundra": {
        "water": "Melt ice/snow — never eat raw. Boil everything.",
        "food": "Hunt caribou, fish, seals. Plants minimal in summer only.",
        "shelter": "Insulation from ground critical. Snow shelter viable.",
        "hazards": "Hypothermia, frostbite, polar bear (Arctic), whiteout.",
        "season": "Extreme light/dark cycles. Winter survival is primary challenge.",
    },
    "Boreal Forest (Taiga)": {
        "water": "Rivers and lakes abundant. Always purify.",
        "food": "Large game (moose, deer, bear), fish, berries in summer, pine inner bark.",
        "shelter": "Timber abundant. Insulation critical in winter.",
        "hazards": "Hypothermia, bears, wolves, dense navigation difficulty.",
        "season": "Long cold winters. Short productive summer.",
    },
    "Temperate Forest": {
        "water": "Rivers and streams common. Purify all surface water.",
        "food": "Deer, rabbit, fish, acorns, berries, nettles, dandelion.",
        "shelter": "Timber abundant. Four seasons — prepare for cold winters.",
        "hazards": "Lyme disease (ticks), mild flooding, occasional severe storms.",
        "season": "Four distinct seasons. Best survival conditions globally.",
    },
    "Mediterranean / Grassland": {
        "water": "Seasonal — wet winters, dry summers. Find springs and wells.",
        "food": "Grains, olives, grapes naturally. Game moderate.",
        "shelter": "Dry stone or adobe excellent in this climate.",
        "hazards": "Summer drought and fire risk. Flash floods in winter.",
        "season": "Ideal agriculture zone. Mild enough year-round.",
    },
    "Subtropical Desert": {
        "water": "CRITICAL PRIORITY. Dry riverbeds, dew collection, deep wells.",
        "food": "Prickly pear, mesquite, agave. Camels/reptiles. Hunt at night.",
        "shelter": "Shade is survival. Underground or rock overhangs.",
        "hazards": "Heat stroke, dehydration, flash floods, venomous animals.",
        "season": "Extreme heat in summer. Navigate and work at night.",
    },
    "Tropical Savanna": {
        "water": "Seasonal rivers. Follow animal trails to water.",
        "food": "Large game abundant, root vegetables, fruit trees near water.",
        "shelter": "Elevation for airflow. Thorn barriers against predators.",
        "hazards": "Malaria, large predators, seasonal flooding, heat.",
        "season": "Wet/dry season cycle. Plan around water availability.",
    },
    "Tropical Rainforest": {
        "water": "Abundant but ALWAYS purify. Parasites are serious risk.",
        "food": "Extraordinary diversity. Learn local plants carefully.",
        "shelter": "Elevated off ground. Rainproof essential.",
        "hazards": "Infections, parasites, snakes, insects, navigation loss.",
        "season": "Year-round warmth. Wet/less wet rather than seasons.",
    },
    "Cold Desert": {
        "water": "CRITICAL PRIORITY. Snowmelt streams in spring, springs at the foot of hills.",
        "food": "Sparse — small game, nomads' herds, few plants.",
        "shelter": "Out of the wind; insulate from frozen ground in winter.",
        "hazards": "Dehydration in summer, severe cold in winter, dust storms.",
        "season": "Hot days and freezing nights; harsh winters.",
    },
    "Steppe / Dry Grassland": {
        "water": "Scarce. Rivers, springs, wells; follow green lines of vegetation.",
        "food": "Grazing game, grass seeds, roots. Herding country.",
        "shelter": "Little timber — earth, sod, felt, hides. Break the wind.",
        "hazards": "Drought, grass fires, exposure to wind, temperature swings.",
        "season": "Short wet season; long dry one. Plan around water.",
    },
    "Mountain Tundra": {
        "water": "Snowmelt and streams. Purify — animals graze up here too.",
        "food": "Very little above the tree line. Go down for food.",
        "shelter": "Below the ridge, out of the wind; rock and snow.",
        "hazards": "Hypothermia, altitude sickness, sudden weather, avalanches, falls.",
        "season": "Cold even in summer. Weather changes within the hour.",
    },
    "Ice Cap": {
        "water": "Melt snow/ice. Never eat it raw.",
        "food": "Nothing. Carry it.",
        "shelter": "Snow construction essential.",
        "hazards": "Extreme cold, crevasses, whiteout.",
        "season": "Frozen all year. Get off the ice.",
    },
    "Subantarctic": {
        "water": "Glacial melt. Purify.",
        "food": "Seabirds, fish, seals on coast. Minimal plant food.",
        "shelter": "Wind protection critical. Cold and wet.",
        "hazards": "Hypothermia, wind exposure, isolation.",
        "season": "Harsh year-round. Summer brief.",
    },
    "Antarctic": {
        "water": "Melt snow/ice. Never eat raw.",
        "food": "Coastal: fish, seals, penguins. Inland: nothing.",
        "shelter": "Snow construction essential.",
        "hazards": "Extreme cold, blizzards, crevasses.",
        "season": "Survival only. No long-term habitation without resupply.",
    },
}


# ── Map engine ─────────────────────────────────────────────────────────────

class MapEngine:
    """
    Core map data engine.
    Loads vector data, serves queries, handles location lookup.
    """

    def __init__(self):
        self._locations_db: Optional[sqlite3.Connection] = None
        self._resources: List[Resource] = []
        self._geodata: Dict[str, Any] = {}
        self.ready = False
        self._load()

    def _load(self):
        """Load all available map data."""
        self._load_locations_db()
        self._load_resources()
        self._load_geodata()
        self.ready = True

    def _load_locations_db(self):
        db_path = MAP_DIR / "locations.db"
        if db_path.exists():
            try:
                self._locations_db = sqlite3.connect(
                    str(db_path),
                    check_same_thread=False
                )
                self._locations_db.row_factory = sqlite3.Row
                # Lists built since 2026-12-04 keep the local name beside the English one
                self._has_local = any(r[1] == "local_name" for r in
                                      self._locations_db.execute("PRAGMA table_info(locations)"))
            except Exception:
                self._locations_db = None

    def _load_resources(self):
        res_path = MAP_DIR / "resources.geojson"
        if res_path.exists():
            try:
                data = json.loads(res_path.read_text())
                for feat in data.get("features", []):
                    props = feat["properties"]
                    coords = feat["geometry"]["coordinates"]
                    self._resources.append(Resource(
                        name=props["name"],
                        lat=coords[1],
                        lon=coords[0],
                        category=props["category"],
                        resource_type=props["resource_type"],
                        description=props["description"],
                    ))
            except Exception:
                pass

    def _load_geodata(self):
        """Load lightweight vector data into memory for rendering."""
        # Load country outlines (simplified)
        countries_dir = MAP_DIR / "ne_countries"
        if countries_dir.exists():
            shp = list(countries_dir.glob("*.shp"))
            if shp:
                try:
                    self._geodata["countries"] = shp[0]
                except Exception:
                    pass

    # ── Location queries ───────────────────────────────────────────────────

    def search_locations(
        self,
        query: str,
        limit: int = 10,
        near: Optional[Tuple[float, float]] = None,
    ) -> List[Location]:
        """
        Places and natural landmarks by name (owner, 2026-12-04: "searching on
        the map still doesn't work … for landmarks, placenames or coordinates").
        Step 1: "Cork, Ireland" / "Cork, IE" → the name, and a country to prefer
        Step 2: GeoNames' list (map/locations.db) — exact names, then names
                starting with it, then containing it (only while there are few:
                the "contains" pass reads every row) — else the Natural Earth
                towns the map already draws (~7,300)
        Step 3: rank: the wanted country, exact before starts-with before
                contains, then towns of 50,000+ by size, then the rest NEAREST
                to `near` (the map's centre) — there are hundreds of springs
                called "Spring" and the one you mean is the close one.
                Accents don't matter ("sao paulo" finds São Paulo).
        """
        name, _, where = query.partition(",")
        name, where = name.strip(), _fold(where.strip())
        if not name:
            return []
        want = _fold(name)
        found: List[Location] = []
        if self._locations_db:
            seen = set()
            try:
                local = getattr(self, "_has_local", False)     # the Irish / local name finds it too
                for sql, arg in (("name = ? COLLATE NOCASE", name), ("name LIKE ?", f"{name}%"),
                                 ("name LIKE ?", f"%{name}%")):
                    if sql.startswith("name LIKE ?") and arg.startswith("%") and len(found) >= 10:
                        break
                    where_sql = f"({sql} OR {sql.replace('name', 'local_name', 1)})" if local else sql
                    rows = self._locations_db.execute(
                        f"SELECT * FROM locations WHERE {where_sql} ORDER BY population DESC LIMIT 300",
                        (arg, arg) if local else (arg,)).fetchall()
                    for r in rows:
                        if r[0] not in seen:
                            seen.add(r[0])
                            found.append(self._row_to_location(r))
            except Exception:
                found = []
        if not found:
            found = [loc for loc in self._natural_earth_towns() if want in _fold(loc.name)]
        countries = self._country_names()

        def rank(loc: Location):
            names = [_fold(loc.name)] + ([_fold(loc.local_name)] if loc.local_name else [])
            how = min(0 if got == want else 1 if got.startswith(want) else 2 for got in names)
            here = 0 if not where or where in (_fold(loc.country), _fold(countries.get(loc.country, ""))) else 1
            big = (loc.population or 0) >= 50_000
            far = _km(near[0], near[1], loc.lat, loc.lon) if near else 0
            return (here, how, 0 if big else 1, -(loc.population or 0) if big else far)
        return sorted(found, key=rank)[:limit]

    def describe_result(self, loc: Location, near: Optional[Tuple[float, float]] = None) -> str:
        """One search result in words: "Snowdon — mountain, 2,516 m · India, 7,950 km E"
        (the distance from `near`, so same-named springs can be told apart)."""
        from core.app.map_layers import LANDMARK_WORDS
        feature = loc.feature or ""
        if feature in LANDMARK_WORDS:
            what = LANDMARK_WORDS[feature] + (f", {loc.elevation:,} m" if loc.elevation and
                                             feature in ("PK", "PKS", "MT", "MTS", "VLC", "PASS") else "")
        elif feature.startswith("PPLC"):
            what = "capital"
        elif feature.startswith("PPL"):
            what = "city" if (loc.population or 0) >= 100_000 else "town" if (loc.population or 0) >= 2_000 \
                else "village"
        else:
            what = "place"
        country = self._country_names().get(loc.country, "") or loc.country
        far = ""
        if near:
            km = _km(near[0], near[1], loc.lat, loc.lon)
            far = f"{km:,.0f} km {_toward(near[0], near[1], loc.lat, loc.lon)}" if km >= 1 else "here"
        # The local name too, so either reads right ("The Paps East (An Da Chich Anann)")
        local = re.sub(r"\s*\(.*\)\s*$", "", loc.local_name or "")
        shown = loc.name + (f" ({local})" if local and _fold(local) not in _fold(loc.name) else "")
        return f"{shown} — {what}" + (f" · {country}" if country else "") + (f", {far}" if far else "")

    @staticmethod
    def exact(results: List[Location], query: str) -> List[Location]:
        """The results named exactly what was typed (before any ", country")."""
        want = _fold(query.partition(",")[0].strip())
        return [r for r in results if want in (_fold(r.name), _fold(r.local_name))]

    def _natural_earth_towns(self) -> List[Location]:
        """The towns in map/vector (fine list if there, else medium), read once."""
        if getattr(self, "_ne_towns", None) is None:
            towns, self._ne_countries = [], {}
            for stem in ("ne_10m_populated_places_simple", "ne_50m_populated_places_simple"):
                path = MAP_DIR / "vector" / f"{stem}.geojson"
                if not path.exists():
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                from core.app.map_layers import place_name
                for f in data.get("features", []):
                    pr = f.get("properties") or {}
                    lon, lat = ((f.get("geometry") or {}).get("coordinates") or [None, None])[:2]
                    if lon is None or not pr.get("name"):
                        continue
                    code = pr.get("iso_a2") or ""
                    if code and pr.get("adm0name"):
                        self._ne_countries[code] = pr["adm0name"]
                    towns.append(Location(name=place_name(pr["name"]), lat=float(lat), lon=float(lon),
                                          feature="PPL", country=code, population=int(pr.get("pop_max") or 0),
                                          elevation=0))
                break
            self._ne_towns = towns
        return self._ne_towns

    def _country_names(self) -> Dict[str, str]:
        """Country code → name (from the Natural Earth towns), for "Cork, Ireland"."""
        self._natural_earth_towns()
        return getattr(self, "_ne_countries", {}) or {}

    def nearby_landmarks(self, lat: float, lon: float, km: float = 15, limit: int = 6) -> List[Dict]:
        """
        Natural landmarks near a spot, nearest first: [{name, kind, what,
        height, km, toward}] — what = "spring", toward = "north-west". The
        nearest water is always included if there's any within 30 km.
        """
        if not self._locations_db:
            return []
        from core.app.map_layers import LANDMARK_KINDS, LANDMARK_WORDS, landmark_kind, place_name
        import math

        def around(radius, codes, n):
            dlat = radius / 111.0
            dlon = radius / (111.0 * max(0.05, math.cos(math.radians(lat))))
            marks = ",".join(f"'{c}'" for c in codes)
            try:
                return self._locations_db.execute(
                    f"SELECT name, lat, lon, feature, elevation FROM locations WHERE lat BETWEEN ? AND ? "
                    f"AND lon BETWEEN ? AND ? AND +feature IN ({marks}) LIMIT ?",
                    (lat - dlat, lat + dlat, lon - dlon, lon + dlon, n)).fetchall()
            except Exception:
                return []
        every = set().union(*LANDMARK_KINDS.values())
        rows = list(around(km, every, 2000))
        if not any(r["feature"] in LANDMARK_KINDS["water"] for r in rows):
            rows += around(30, LANDMARK_KINDS["water"], 500)
        found, seen = [], set()
        for r in rows:
            if r[0] in seen:
                continue
            d = self._haversine(lat, lon, r["lat"], r["lon"])
            found.append({"name": place_name(r["name"]), "kind": landmark_kind(r["feature"]),
                          "what": LANDMARK_WORDS.get(r["feature"], r["feature"].lower()),
                          "height": r["elevation"] or 0, "km": d, "toward": _toward(lat, lon, r["lat"], r["lon"])})
        found.sort(key=lambda f: f["km"])
        out = found[:limit]
        water = next((f for f in found if f["kind"] == "water"), None)
        if water and water not in out:
            out = out[:limit - 1] + [water]
        return out

    def has_place_list(self) -> bool:
        return self._locations_db is not None

    def reverse_geocode(
        self,
        lat: float,
        lon: float,
        radius_km: float = 50
    ) -> Optional[Location]:
        """Find nearest named place to coordinates."""
        if not self._locations_db:
            return None

        # Convert km to rough degrees
        radius_deg = radius_km / 111.0

        try:
            rows = self._locations_db.execute(
                """SELECT *, (
                       (lat - ?) * (lat - ?) +
                       (lon - ?) * (lon - ?)
                   ) as dist
                   FROM locations
                   WHERE lat BETWEEN ? AND ?
                   AND lon BETWEEN ? AND ?
                   ORDER BY dist ASC
                   LIMIT 1""",
                (lat, lat, lon, lon,
                 lat - radius_deg, lat + radius_deg,
                 lon - radius_deg, lon + radius_deg)
            ).fetchone()

            return self._row_to_location(rows) if rows else None
        except Exception:
            return None

    def locations_in_bounds(
        self,
        bounds: MapBounds,
        limit: int = 200,
        min_population: int = 0
    ) -> List[Location]:
        """Get all locations within a bounding box."""
        if not self._locations_db:
            return []

        try:
            rows = self._locations_db.execute(
                """SELECT * FROM locations
                   WHERE lat BETWEEN ? AND ?
                   AND lon BETWEEN ? AND ?
                   AND population >= ?
                   ORDER BY population DESC
                   LIMIT ?""",
                (bounds.min_lat, bounds.max_lat,
                 bounds.min_lon, bounds.max_lon,
                 min_population, limit)
            ).fetchall()
            return [self._row_to_location(r) for r in rows]
        except Exception:
            return []

    def _row_to_location(self, row) -> Location:
        from core.app.map_layers import place_name
        return Location(
            name=place_name(row["name"]),
            lat=row["lat"],
            lon=row["lon"],
            feature=row["feature"] or "",
            country=row["country"] or "",
            population=row["population"] or 0,
            elevation=row["elevation"] or 0,
            local_name=(row["local_name"] or "") if "local_name" in row.keys() else "",
        )

    # ── Resource queries ───────────────────────────────────────────────────

    def resources_in_bounds(self, bounds: MapBounds) -> List[Resource]:
        """Get resources within a bounding box."""
        return [
            r for r in self._resources
            if bounds.min_lat <= r.lat <= bounds.max_lat
            and bounds.min_lon <= r.lon <= bounds.max_lon
        ]

    def nearest_resources(
        self,
        lat: float,
        lon: float,
        radius_km: float = 500,
        categories: Optional[List[str]] = None
    ) -> List[Resource]:
        """Find nearest resources to a point."""
        results = []
        for r in self._resources:
            if categories and r.category not in categories:
                continue
            dist = self._haversine(lat, lon, r.lat, r.lon)
            if dist <= radius_km:
                results.append((dist, r))

        results.sort(key=lambda x: x[0])
        return [r for _, r in results]

    # ── Biome and survival context ─────────────────────────────────────────

    def get_biome(self, lat: float, lon: float) -> str:
        """Biome for a spot: from its climate zone, else the latitude band."""
        try:
            from core.app import climate
            n = climate.normals(lat, lon)
            biome = climate.biome_for(n.zone, lat) if n else ""
            if biome:
                return biome
        except Exception:
            pass
        for lat_min, lat_max, biome, _ in BIOME_RULES:
            if lat_min <= lat <= lat_max:
                return biome
        return "Unknown"

    def get_survival_context(self, lat: float, lon: float) -> Dict:
        """
        Get survival-relevant context for a location.
        Returns biome info, nearby resources, and survival notes.
        """
        biome = self.get_biome(lat, lon)
        context = SURVIVAL_CONTEXT.get(biome, {})

        # Get nearby location name
        nearest = self.reverse_geocode(lat, lon, radius_km=100)

        # Get nearby resources
        resources = self.nearest_resources(lat, lon, radius_km=300)
        resource_summary = {}
        for r in resources[:10]:
            cat = r.category
            if cat not in resource_summary:
                resource_summary[cat] = []
            resource_summary[cat].append(r.name)

        return {
            "biome": biome,
            "nearest_place": nearest.name if nearest else "Unknown",
            "lat": lat,
            "lon": lon,
            "survival": context,
            "nearby_resources": resource_summary,
        }

    def context_for_prompt(self, lat: float, lon: float, with_weather: bool = True) -> str:
        """
        Format location context for injection into LLM prompt.
        Used when user's location is known.
        """
        ctx = self.get_survival_context(lat, lon)
        biome = ctx["biome"]
        nearest = ctx["nearest_place"]
        survival = ctx["survival"]
        resources = ctx["nearby_resources"]

        lines = [
            f"User location context:",
            f"Biome: {biome}",
            f"Nearest known place: {nearest}",
        ]

        if survival:
            lines.append(f"Water in this biome: {survival.get('water', 'Unknown')}")
            lines.append(f"Food in this biome: {survival.get('food', 'Unknown')}")
            lines.append(f"Hazards: {survival.get('hazards', 'Unknown')}")

        if resources:
            for category, names in list(resources.items())[:3]:
                lines.append(f"Nearby {category}: {', '.join(names[:2])}")

        # Natural landmarks: the nearest water and high ground, with distance and direction
        marks = self.nearby_landmarks(lat, lon, km=15, limit=6)
        water = [describe_landmark(f) for f in marks if f["kind"] == "water"][:2]
        high = [describe_landmark(f) for f in marks if f["kind"] in ("summit", "pass")][:2]
        if water:
            lines.append("Nearest water on the map: " + "; ".join(water))
        if high:
            lines.append("High ground and passes nearby: " + "; ".join(high))

        # The weather: this month's normal, sun and moon, and anything reported
        if with_weather:
            try:
                from core.app import weather
                lines.append(weather.here(lat, lon, weather.shared_log()).for_prompt())
            except Exception:
                pass
        return "\n".join(lines)

    # ── Utility ────────────────────────────────────────────────────────────

    def _haversine(
        self, lat1: float, lon1: float,
        lat2: float, lon2: float
    ) -> float:
        """Distance between two points in km."""
        R = 6371
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (math.sin(dlat/2)**2 +
             math.cos(math.radians(lat1)) *
             math.cos(math.radians(lat2)) *
             math.sin(dlon/2)**2)
        return R * 2 * math.asin(math.sqrt(a))

    def latlon_to_pixels(
        self,
        lat: float, lon: float,
        bounds: MapBounds,
        width: int, height: int
    ) -> Tuple[int, int]:
        """Convert lat/lon to pixel coordinates within bounds."""
        x = int((lon - bounds.min_lon) /
                (bounds.max_lon - bounds.min_lon) * width)
        # Latitude is inverted (north = top)
        y = int((bounds.max_lat - lat) /
                (bounds.max_lat - bounds.min_lat) * height)
        return x, y

    def pixels_to_latlon(
        self,
        x: int, y: int,
        bounds: MapBounds,
        width: int, height: int
    ) -> Tuple[float, float]:
        """Convert pixel coordinates back to lat/lon."""
        lon = bounds.min_lon + (x / width) * (bounds.max_lon - bounds.min_lon)
        lat = bounds.max_lat - (y / height) * (bounds.max_lat - bounds.min_lat)
        return lat, lon

    def is_ready(self) -> bool:
        return self.ready

    def status(self) -> str:
        parts = []
        if self._locations_db:
            try:
                count = self._locations_db.execute(
                    "SELECT COUNT(*) FROM locations"
                ).fetchone()[0]
                parts.append(f"{count:,} locations")
            except Exception:
                parts.append("locations DB")
        if self._resources:
            parts.append(f"{len(self._resources)} resources")
        if not parts:
            return "No map data — run tools/bootstrap_map.py"
        return "Map: " + ", ".join(parts)
