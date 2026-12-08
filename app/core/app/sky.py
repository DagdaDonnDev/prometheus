"""
Sunrise, sunset, daylight and the moon, worked out from the date and the
spot — nothing downloaded, nothing online. Assumes the clock is right (a
Raspberry Pi needs an RTC module for that once it's been off).

Accurate to a minute or two (the standard sunrise equation, with the usual
0.83° allowance for the sun's size and the air bending its light); hills,
weather and height change what you actually see by a few minutes more.

    s = sun_day(date(2026, 12, 3), 53.07, -4.07)
    s.sunrise, s.sunset            # aware datetimes in UTC (None at polar day/night)
    s.dawn, s.dusk                 # civil twilight: enough light to work by
    s.daylight                     # timedelta; s.polar = "day" | "night" | ""
    moon(datetime.now(timezone.utc)) → Moon(age_days, lit 0–1, name)
    local_offset_hours(lon)        # the clock offset to show a far-away place's times in
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

J2000 = 2451545.0
UNIX_JD = 2440587.5
SYNODIC = 29.530588853               # days from new moon to new moon
NEW_MOON_JD = 2451550.1              # a known new moon (6 January 2000)


def _jd(when: datetime) -> float:
    return when.timestamp() / 86400.0 + UNIX_JD


def _from_jd(jd: float) -> datetime:
    return datetime.fromtimestamp((jd - UNIX_JD) * 86400.0, tz=timezone.utc)


@dataclass
class SunDay:
    sunrise: Optional[datetime]
    sunset: Optional[datetime]
    dawn: Optional[datetime]
    dusk: Optional[datetime]
    noon: datetime
    daylight: timedelta
    polar: str = ""                  # "day" (sun never sets), "night" (never rises), else ""


def _sun_angles(day: date, lon: float):
    """Step 1: solar noon and the sun's declination for that date at that longitude."""
    noon_utc = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
    n = round(_jd(noon_utc) - J2000 + 0.0008)
    j_star = n - lon / 360.0                              # mean solar noon (east is positive)
    m = math.radians((357.5291 + 0.98560028 * j_star) % 360)
    c = 1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    lam = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)
    transit = J2000 + j_star + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)
    decl = math.asin(math.sin(lam) * math.sin(math.radians(23.4397)))
    return transit, decl


def _hour_angle(lat: float, decl: float, altitude: float) -> Optional[float]:
    """Step 2: how far (in degrees of turn) from noon the sun crosses that altitude."""
    phi = math.radians(lat)
    cos_w = (math.sin(math.radians(altitude)) - math.sin(phi) * math.sin(decl)) / (math.cos(phi) * math.cos(decl))
    if cos_w > 1:
        return None                                       # stays below it all day
    if cos_w < -1:
        return 180.0                                      # stays above it all day
    return math.degrees(math.acos(cos_w))


def sun_day(day: date, lat: float, lon: float) -> SunDay:
    lat = max(-89.9, min(89.9, lat))
    transit, decl = _sun_angles(day, lon)
    noon = _from_jd(transit)

    def pair(altitude):
        w = _hour_angle(lat, decl, altitude)
        if w is None or w >= 180:
            return None, None, w
        return _from_jd(transit - w / 360), _from_jd(transit + w / 360), w

    rise, set_, w = pair(-0.833)
    dawn, dusk, _ = pair(-6.0)
    polar = "night" if w is None else ("day" if w >= 180 else "")
    daylight = timedelta(hours=24) if polar == "day" else (
        timedelta(0) if polar == "night" else set_ - rise)
    return SunDay(rise, set_, dawn, dusk, noon, daylight, polar)


# ── The moon ───────────────────────────────────────────────────────────────

@dataclass
class Moon:
    age: float          # days since new moon
    lit: float          # 0 (new) … 1 (full)
    name: str


def moon(when: datetime) -> Moon:
    age = (_jd(when) - NEW_MOON_JD) % SYNODIC
    lit = (1 - math.cos(2 * math.pi * age / SYNODIC)) / 2
    eighth = SYNODIC / 8
    names = ("New moon", "Waxing crescent", "First quarter", "Waxing gibbous",
             "Full moon", "Waning gibbous", "Last quarter", "Waning crescent")
    name = names[int(((age + eighth / 2) % SYNODIC) // eighth)]
    return Moon(age, lit, name)


# ── Showing times ──────────────────────────────────────────────────────────

def device_offset_hours(when: datetime = None) -> float:
    when = when or datetime.now(timezone.utc)
    return when.astimezone().utcoffset().total_seconds() / 3600


def local_offset_hours(lon: float, when: datetime = None) -> float:
    """
    The clock offset to show this place's times in. This device's own clock
    when the place is within ~2 hours of it (that covers summer time and
    countries whose zone isn't their sun time); otherwise the sun's own
    zone for that longitude (whole hours — so a few minutes off at worst
    for the sun, but an hour out where a country's clocks are unusual).
    """
    mine = device_offset_hours(when)
    sun_zone = round(lon / 15)
    return mine if abs(mine - sun_zone) <= 2 else float(sun_zone)


def clock(t: Optional[datetime], offset_hours: float) -> str:
    if t is None:
        return "—"
    return (t + timedelta(hours=offset_hours)).strftime("%H:%M")


def length(d: timedelta) -> str:
    minutes = round(d.total_seconds() / 60)
    return f"{minutes // 60} h {minutes % 60:02d} m"


def sun_line(day: date, lat: float, lon: float, offset_hours: float = None) -> str:
    """'Sunrise 08:11 · sunset 16:02 · 7 h 51 m of daylight' (or the polar case)."""
    s = sun_day(day, lat, lon)
    if s.polar == "day":
        return "The sun doesn't set today (midnight sun)"
    if s.polar == "night":
        line = "The sun doesn't rise today (polar night)"
        if s.dawn:
            off = local_offset_hours(lon) if offset_hours is None else offset_hours
            line += f" · twilight {clock(s.dawn, off)}–{clock(s.dusk, off)}"
        return line
    off = local_offset_hours(lon) if offset_hours is None else offset_hours
    return f"Sunrise {clock(s.sunrise, off)} · sunset {clock(s.sunset, off)} · {length(s.daylight)} of daylight"


def first_light_line(day: date, lat: float, lon: float, offset_hours: float = None) -> str:
    """'First light 07:30 · last light 16:43' (civil twilight), or ''."""
    s = sun_day(day, lat, lon)
    if not s.dawn or not s.dusk:
        return ""
    off = local_offset_hours(lon) if offset_hours is None else offset_hours
    return f"First light {clock(s.dawn, off)} · last light {clock(s.dusk, off)}"


@dataclass
class SunNow:
    azimuth: float          # degrees clockwise from true north (90 = east)
    elevation: float        # degrees above the horizon (below 0: down)


def sun_position(when: datetime, lat: float, lon: float) -> SunNow:
    """
    Where the sun is in the sky right now — for the sun compass (owner,
    2026-12-04). The same sunrise equation as above: noon at this longitude,
    the hour angle since then, then the usual azimuth/elevation formulas.
    Good to about a degree.
    """
    when = when.astimezone(timezone.utc)
    transit, decl = _sun_angles(when.date(), lon)
    hour = math.radians(((_jd(when) - transit) * 360.0 + 180.0) % 360.0 - 180.0)
    phi = math.radians(lat)
    elev = math.asin(math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(hour))
    az = math.degrees(math.atan2(math.sin(hour), math.cos(hour) * math.sin(phi) - math.tan(decl) * math.cos(phi)))
    return SunNow(azimuth=(az + 180.0) % 360.0, elevation=math.degrees(elev))


# ── In words (You › Status, and the AI's sky tool) ─────────────────────────

def daylight_words(lat: float, lon: float, now: datetime = None):
    """('Daylight left: 3 h 12 min', 'Sunrise 08:11 · sunset 16:02') for this spot right now."""
    now = now or datetime.now(timezone.utc)
    offset = local_offset_hours(lon, now)
    today = (now + timedelta(hours=offset)).date()
    day = sun_day(today, lat, lon)
    if day.polar == "day":
        return "The sun doesn't set today", "Polar day"
    if day.polar == "night":
        return "The sun doesn't rise today", "Polar night"
    times = f"Sunrise {clock(day.sunrise, offset)} · sunset {clock(day.sunset, offset)}"
    if day.sunrise and now < day.sunrise:
        return f"Dark — sunrise in {length(day.sunrise - now)}", times
    if day.sunset and now < day.sunset:
        return f"Daylight left: {length(day.sunset - now)}", times
    tomorrow = sun_day(today + timedelta(days=1), lat, lon)
    if tomorrow.sunrise:
        return f"Dark — sunrise in {length(tomorrow.sunrise - now)} ({clock(tomorrow.sunrise, offset)})", times
    return "Dark", times
