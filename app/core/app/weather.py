"""
Weather: what's normal for here and now, plus what people have seen.

Nothing can be looked up live, so the app has three things to go on:
  normal   the month's usual lows, highs and rain (core/app/climate.py)
  sky      sunrise, sunset, daylight, the moon (core/app/sky.py)
  reports  what someone saw and wrote down — temperature, sky, rain, wind —
           kept in memory/weather.sqlite with where and when

`here(lat, lon)` gathers them into a Today (for the map panel, the Info
panel and the assistant's context). Reports count for "now" within 25 km
and 12 hours; older ones within 3 days are shown as "earlier".
"""

import math
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from core.app import climate, sky

SKIES = ("Clear", "Some cloud", "Cloudy", "Fog or mist")
FALLING = ("Nothing", "Drizzle", "Rain", "Heavy rain", "Sleet", "Snow", "Hail", "Thunderstorm")
WINDS = ("Calm", "Breeze", "Strong wind", "Gale")
NEAR_KM = 25
NOW_HOURS = 12
EARLIER_DAYS = 3


@dataclass
class Report:
    id: int
    when: datetime                  # UTC
    lat: float
    lon: float
    place: str
    temp_c: Optional[float]
    sky: str
    falling: str
    wind: str
    note: str
    km: float = 0.0                 # filled in by near(): how far from the asked spot

    def words(self) -> str:
        """'6 °C, cloudy, rain, strong wind — "roads icy"'."""
        bits = []
        if self.temp_c is not None:
            bits.append(f"{self.temp_c:.0f} °C")
        if self.sky:
            bits.append(self.sky.lower())
        if self.falling and self.falling != "Nothing":
            bits.append(self.falling.lower())
        if self.wind and self.wind != "Calm":
            bits.append(self.wind.lower())
        elif self.wind == "Calm":
            bits.append("calm")
        line = ", ".join(bits) or "no details"
        if self.note:
            line += f' — "{self.note}"'
        return line


def ago(when: datetime, now: datetime = None) -> str:
    now = now or datetime.now(timezone.utc)
    mins = max(0, int((now - when).total_seconds() // 60))
    if mins < 2:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    hours = mins // 60
    if hours < 24:
        return f"{hours} h ago"
    return f"{hours // 24} day{'s' if hours >= 48 else ''} ago"


def km_between(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


class WeatherLog:
    """memory/weather.sqlite — every report anyone has made on this device."""

    def __init__(self, path: Path = Path("memory") / "weather.sqlite"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.execute("""CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, lat REAL, lon REAL, place TEXT,
            temp_c REAL, sky TEXT, falling TEXT, wind TEXT, note TEXT)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS reports_at ON reports (at)")
        self.db.commit()

    def add(self, lat: float, lon: float, place: str = "", temp_c: Optional[float] = None,
            sky: str = "", falling: str = "", wind: str = "", note: str = "",
            when: datetime = None) -> int:
        when = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self._lock:
            cur = self.db.execute(
                "INSERT INTO reports (at, lat, lon, place, temp_c, sky, falling, wind, note)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (when.isoformat(), lat, lon, place, temp_c, sky, falling, wind, note.strip()))
            self.db.commit()
            return cur.lastrowid

    def delete(self, report_id: int):
        with self._lock:
            self.db.execute("DELETE FROM reports WHERE id = ?", (report_id,))
            self.db.commit()

    def near(self, lat: float, lon: float, km: float = NEAR_KM, days: float = EARLIER_DAYS,
             now: datetime = None) -> List[Report]:
        """Reports within km and the last `days`, newest first."""
        now = now or datetime.now(timezone.utc)
        since = (now - timedelta(days=days)).isoformat()
        # A box first (cheap), then the true distance
        dlat = km / 111.0
        dlon = km / max(1.0, 111.0 * math.cos(math.radians(lat)))
        with self._lock:
            rows = self.db.execute(
                "SELECT id, at, lat, lon, place, temp_c, sky, falling, wind, note FROM reports"
                " WHERE at >= ? AND at <= ? AND lat BETWEEN ? AND ? ORDER BY at DESC",
                (since, (now + timedelta(minutes=5)).isoformat(), lat - dlat, lat + dlat)).fetchall()
        found = []
        for r in rows:
            if abs(((r[3] - lon + 180) % 360) - 180) > dlon:
                continue
            d = km_between(lat, lon, r[2], r[3])
            if d <= km:
                found.append(Report(r[0], datetime.fromisoformat(r[1]), r[2], r[3], r[4] or "",
                                    r[5], r[6] or "", r[7] or "", r[8] or "", r[9] or "", d))
        return found

    def close(self):
        with self._lock:
            self.db.close()


@dataclass
class Today:
    lat: float
    lon: float
    normals: Optional[climate.Normals]
    month: int
    normal: str                       # "Normal for December: 1 to 6 °C, 160 mm of rain"
    zone: str                         # "Cfb — oceanic — mild, wet all year"
    sun: str                          # "Sunrise 08:09 · sunset 16:02 · 7 h 53 m of daylight"
    light: str                        # "First light 07:30 · last light 16:43"
    moon: str                         # "Waxing gibbous, 78% lit"
    frost: str                        # "Frost likely at night" / ""
    reports: List[Report] = field(default_factory=list)
    now: datetime = None

    def latest(self) -> Optional[Report]:
        fresh = [r for r in self.reports if (self.now - r.when) <= timedelta(hours=NOW_HOURS)]
        return fresh[0] if fresh else None

    def report_line(self, r: Report) -> str:
        where = f" ({r.km:.0f} km away)" if r.km >= 2 else ""
        line = f"Reported {ago(r.when, self.now)}{where}: {r.words()}"
        if r.temp_c is not None and self.normals:
            line += f" · {climate.compare(self.normals, self.month, r.temp_c)}"
        return line

    def lines(self) -> List[str]:
        """Everything worth saying, plain, in order (empty parts left out)."""
        out = [x for x in (self.normal, self.frost, self.sun, self.light, self.moon) if x]
        latest = self.latest()
        if latest:
            out.append(self.report_line(latest))
        elif self.reports:
            out.append("Last report: " + self.report_line(self.reports[0])[len("Reported "):])
        return out

    def for_prompt(self) -> str:
        """The assistant's version: says what's measured and what's only the usual."""
        out = []
        if self.zone:
            out.append(f"Climate here: {self.zone}.")
        if self.normal:
            out.append(self.normal + " (long-term average, not a forecast).")
        if self.frost:
            out.append(self.frost + ".")
        if self.sun:
            out.append(self.sun + ".")
        if self.moon:
            out.append(f"Moon: {self.moon}.")
        latest = self.latest()
        if latest:
            out.append(f"They reported the weather here {ago(latest.when, self.now)}: {latest.words()}.")
        else:
            out.append("Nobody has reported today's actual weather here — if it matters, ask them.")
        return "\n".join(out)


def here(lat: float, lon: float, log: Optional[WeatherLog] = None, now: datetime = None,
         map_dir: Path = None) -> Today:
    """Step by step: normals for this month → sun and moon → reports nearby."""
    now = now or datetime.now(timezone.utc)
    off = sky.local_offset_hours(lon, now)
    local_day = (now + timedelta(hours=off)).date()
    month = local_day.month

    # Step 1: the usual for this month, and the climate zone
    n = climate.normals(lat, lon, map_dir)
    normal = climate.month_line(n, month) if n else ""
    zone = f"{n.zone} — {climate.zone_words(n.zone)}" if n and n.zone else ""
    frost = ""
    if n and n.low[month - 1] < 0:
        frost = "Frost most nights" if n.high[month - 1] < 3 else "Frost likely at night"
    elif n and n.low[month - 1] < 3:
        frost = "Frost possible on clear nights"

    # Step 2: sun and moon
    sun = sky.sun_line(local_day, lat, lon, off)
    light = sky.first_light_line(local_day, lat, lon, off)
    m = sky.moon(now)
    moon = f"{m.name}, {m.lit * 100:.0f}% lit"

    # Step 3: what people saw
    reports = log.near(lat, lon, now=now) if log else []
    return Today(lat, lon, n, month, normal, zone, sun, light, moon, frost, reports, now)


# Sections where the weather nearly always matters, and words that bring it
# into any other section's (or the companion's) answer
WEATHER_TABS = {"survival", "navigation", "farming", "build"}
_WEATHER_WORDS = re.compile(
    r"\b(weather|rain\w*|snow\w*|frost\w*|freez\w*|cold|hot|heat|warm\w*|temperature|"
    r"wind\w*|storm\w*|sunrise|sunset|daylight|dark(?:ness)?|moon\w*|season\w*|month|"
    r"winter|summer|spring|autumn|fall|tonight|today|tomorrow|plant(?:ing)?|sow\w*|harvest\w*)\b", re.I)


def wanted(tab_id: str, text: str) -> bool:
    """Should this answer get the weather lines? (They cost ~80 words of prompt.)"""
    return tab_id in WEATHER_TABS or bool(_WEATHER_WORDS.search(text or ""))


_shared = None


def shared_log() -> WeatherLog:
    """One log for the whole app (memory/weather.sqlite)."""
    global _shared
    if _shared is None:
        _shared = WeatherLog()
    return _shared
