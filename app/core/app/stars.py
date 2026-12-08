"""
The star finder (roadmap item 8): for where you are and a time, the bright
stars, the planets and the moon that are up — which way, how high, how bright.
No Qt, no data files; the page is Tools › Night sky.

How it's worked out:
  Step 1: the time → days since J2000 → sidereal time at your longitude
  Step 2: stars — positions from a built-in list of the ~40 brightest (J2000; a
          few arc-minutes of drift since, far below what the eye can tell)
  Step 3: planets — JPL's "approximate positions of the planets" (Standish,
          Keplerian elements valid 1800–2050, good to a fraction of a degree):
          each planet's and Earth's place round the sun → as seen from Earth
  Step 4: the moon — the short Meeus series (about a degree)
  Step 5: right ascension / declination → compass direction and height above
          the horizon for you
Checked against oppositions and Venus's greatest elongations (tests).
"""

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Tuple

J2000 = datetime(2000, 1, 1, 12, 0, tzinfo=timezone.utc)
OBLIQUITY = 23.43928                       # degrees

# name, RA (hours), Dec (degrees), magnitude, how to find it
STARS = [
    ("Sirius", 6.7525, -16.7161, -1.46, "the brightest star, below and left of Orion's belt"),
    ("Canopus", 6.3992, -52.6957, -0.74, "second brightest, low in the south from the tropics"),
    ("Arcturus", 14.2610, 19.1825, -0.05, "follow the curve of the Plough's handle — arc to Arcturus"),
    ("Rigil Kentaurus", 14.6600, -60.8340, -0.27, "Alpha Centauri, the pointer near the Southern Cross"),
    ("Vega", 18.6156, 38.7837, 0.03, "bright blue-white, high in summer evenings (north)"),
    ("Capella", 5.2782, 45.9980, 0.08, "yellow, high in winter evenings (north)"),
    ("Rigel", 5.2423, -8.2016, 0.13, "Orion's bright foot, below the belt"),
    ("Procyon", 7.6550, 5.2250, 0.34, "left of Orion, with Sirius and Betelgeuse a big triangle"),
    ("Achernar", 1.6286, -57.2368, 0.46, "the end of the river Eridanus, far south"),
    ("Betelgeuse", 5.9195, 7.4071, 0.50, "Orion's orange shoulder, above the belt"),
    ("Hadar", 14.0637, -60.3730, 0.61, "the second pointer to the Southern Cross"),
    ("Altair", 19.8464, 8.8683, 0.76, "the bottom of the Summer Triangle"),
    ("Acrux", 12.4433, -63.0991, 0.76, "the foot of the Southern Cross"),
    ("Aldebaran", 4.5987, 16.5093, 0.86, "Taurus's orange eye — follow Orion's belt up and right"),
    ("Antares", 16.4901, -26.4320, 0.96, "the red heart of Scorpius"),
    ("Spica", 13.4199, -11.1613, 0.97, "follow the Plough's handle: arc to Arcturus, speed on to Spica"),
    ("Pollux", 7.7553, 28.0262, 1.14, "the brighter of the Gemini twins"),
    ("Fomalhaut", 22.9608, -29.6222, 1.16, "alone low in the southern autumn sky"),
    ("Deneb", 20.6905, 45.2803, 1.25, "the top of the Summer Triangle, tail of the Swan"),
    ("Mimosa", 12.7953, -59.6888, 1.25, "the left arm of the Southern Cross"),
    ("Regulus", 10.1395, 11.9672, 1.40, "the heart of Leo, at the bottom of the backwards question mark"),
    ("Adhara", 6.9771, -28.9721, 1.50, "below Sirius"),
    ("Castor", 7.5767, 31.8883, 1.58, "the other Gemini twin"),
    ("Shaula", 17.5601, -37.1038, 1.62, "the sting in Scorpius's tail"),
    ("Gacrux", 12.5194, -57.1132, 1.63, "the head of the Southern Cross — the long bar points south"),
    ("Bellatrix", 5.4189, 6.3497, 1.64, "Orion's other shoulder"),
    ("Elnath", 5.4382, 28.6075, 1.65, "a horn of Taurus"),
    ("Alnilam", 5.6036, -1.2019, 1.69, "the middle star of Orion's belt"),
    ("Alnitak", 5.6793, -1.9426, 1.77, "the left star of Orion's belt"),
    ("Alioth", 12.9005, 55.9598, 1.76, "in the Plough's handle"),
    ("Dubhe", 11.0621, 61.7510, 1.79, "a Plough pointer — with Merak it points to the North Star"),
    ("Mirfak", 3.4054, 49.8612, 1.79, "the brightest in Perseus"),
    ("Alkaid", 13.7923, 49.3133, 1.86, "the end of the Plough's handle"),
    ("Merak", 11.0307, 56.3824, 2.37, "the other Plough pointer"),
    ("Polaris", 2.5303, 89.2641, 1.98, "the North Star — stays put; under it is north"),
    ("Mintaka", 5.5334, -0.2991, 2.23, "the right star of Orion's belt"),
]

# Standish (JPL), table 1: a (au), e, I, L, long. perihelion, long. node — value and rate per century
ELEMENTS = {
    "Mercury": ((0.38709927, 0.00000037), (0.20563593, 0.00001906), (7.00497902, -0.00594749),
                (252.25032350, 149472.67411175), (77.45779628, 0.16047689), (48.33076593, -0.12534081)),
    "Venus":   ((0.72333566, 0.00000390), (0.00677672, -0.00004107), (3.39467605, -0.00078890),
                (181.97909950, 58517.81538729), (131.60246718, 0.00268329), (76.67984255, -0.27769418)),
    "Earth":   ((1.00000261, 0.00000562), (0.01671123, -0.00004392), (-0.00001531, -0.01294668),
                (100.46457166, 35999.37244981), (102.93768193, 0.32327364), (0.0, 0.0)),
    "Mars":    ((1.52371034, 0.00001847), (0.09339410, 0.00007882), (1.84969142, -0.00813131),
                (-4.55343205, 19140.30268499), (-23.94362959, 0.44441088), (49.55953891, -0.29257343)),
    "Jupiter": ((5.20288700, -0.00011607), (0.04838624, -0.00013253), (1.30439695, -0.00183714),
                (34.39644051, 3034.74612775), (14.72847983, 0.21252668), (100.47390909, 0.20469106)),
    "Saturn":  ((9.53667594, -0.00125060), (0.05386179, -0.00050991), (2.48599187, 0.00193609),
                (49.95424423, 1222.49362201), (92.59887831, -0.41897216), (113.66242448, -0.28867794)),
}
# Typical brightness (they vary; enough to rank what you'll notice first)
PLANET_MAG = {"Mercury": 0.0, "Venus": -4.2, "Mars": 0.5, "Jupiter": -2.3, "Saturn": 0.6}
PLANET_HINT = {"Mercury": "low near where the sun set or will rise", "Venus": "the brightest point in the sky "
               "after the moon — the 'evening' or 'morning star'", "Mars": "steady, reddish",
               "Jupiter": "very bright, steady, doesn't twinkle", "Saturn": "steady, pale yellow"}


@dataclass
class Body:
    name: str
    kind: str                     # star | planet | moon
    az: float                     # degrees from north, clockwise
    alt: float                    # degrees above the horizon
    mag: float
    hint: str = ""

    def toward(self) -> str:
        return compass(self.az)

    def words(self) -> str:
        """'Jupiter — south-east, 34° up'."""
        return f"{self.name} — {self.toward()}, {self.alt:.0f}° up"


def compass(az: float) -> str:
    names = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
    return names[int(((az % 360) + 22.5) // 45) % 8]


def days(when: datetime) -> float:
    """Step 1: days since J2000 (UT)."""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when - J2000).total_seconds() / 86400.0


def sidereal_degrees(when: datetime, lon: float) -> float:
    """Local sidereal time in degrees (GMST, IAU 1982 to a second or so, + longitude east)."""
    d = days(when)
    t = d / 36525.0
    gmst = 280.46061837 + 360.98564736629 * d + 0.000387933 * t * t - t ** 3 / 38710000.0
    return (gmst + lon) % 360


def horizontal(ra_deg: float, dec_deg: float, when: datetime, lat: float, lon: float) -> Tuple[float, float]:
    """Step 5: (azimuth from north, altitude) for a right ascension / declination."""
    ha = math.radians((sidereal_degrees(when, lon) - ra_deg) % 360)
    dec, phi = math.radians(dec_deg), math.radians(lat)
    sin_alt = math.sin(dec) * math.sin(phi) + math.cos(dec) * math.cos(phi) * math.cos(ha)
    alt = math.asin(max(-1.0, min(1.0, sin_alt)))
    az = math.atan2(-math.cos(dec) * math.sin(ha),
                    math.sin(dec) * math.cos(phi) - math.cos(dec) * math.sin(phi) * math.cos(ha))
    return math.degrees(az) % 360, math.degrees(alt)


def _kepler(m: float, e: float) -> float:
    E = m + e * math.sin(m)
    for _ in range(12):
        E -= (E - e * math.sin(E) - m) / (1 - e * math.cos(E))
    return E


def heliocentric(name: str, when: datetime) -> Tuple[float, float, float]:
    """Step 3: a planet's place round the sun (ecliptic x, y, z in au)."""
    t = days(when) / 36525.0
    (a0, ar), (e0, er), (i0, ir), (L0, Lr), (w0, wr), (n0, nr) = ELEMENTS[name]
    a, e, i = a0 + ar * t, e0 + er * t, math.radians(i0 + ir * t)
    L, peri, node = L0 + Lr * t, w0 + wr * t, n0 + nr * t
    arg = math.radians(peri - node)
    M = math.radians(((L - peri) + 180) % 360 - 180)
    E = _kepler(M, e)
    x1, y1 = a * (math.cos(E) - e), a * math.sqrt(1 - e * e) * math.sin(E)
    n = math.radians(node)
    cw, sw, cn, sn, ci, si = math.cos(arg), math.sin(arg), math.cos(n), math.sin(n), math.cos(i), math.sin(i)
    x = (cw * cn - sw * sn * ci) * x1 + (-sw * cn - cw * sn * ci) * y1
    y = (cw * sn + sw * cn * ci) * x1 + (-sw * sn + cw * cn * ci) * y1
    z = (sw * si) * x1 + (cw * si) * y1
    return x, y, z


def _ecliptic_to_equatorial(x: float, y: float, z: float) -> Tuple[float, float]:
    eps = math.radians(OBLIQUITY)
    xe, ye, ze = x, y * math.cos(eps) - z * math.sin(eps), y * math.sin(eps) + z * math.cos(eps)
    ra = math.degrees(math.atan2(ye, xe)) % 360
    dec = math.degrees(math.atan2(ze, math.hypot(xe, ye)))
    return ra, dec


def planet_radec(name: str, when: datetime) -> Tuple[float, float]:
    px, py, pz = heliocentric(name, when)
    ex, ey, ez = heliocentric("Earth", when)
    return _ecliptic_to_equatorial(px - ex, py - ey, pz - ez)


def sun_radec(when: datetime) -> Tuple[float, float]:
    ex, ey, ez = heliocentric("Earth", when)
    return _ecliptic_to_equatorial(-ex, -ey, -ez)


def moon_radec(when: datetime) -> Tuple[float, float]:
    """Step 4: the short Meeus series — about a degree."""
    d = days(when)
    L = math.radians((218.316 + 13.176396 * d) % 360)
    M = math.radians((134.963 + 13.064993 * d) % 360)
    F = math.radians((93.272 + 13.229350 * d) % 360)
    lam = L + math.radians(6.289) * math.sin(M)
    beta = math.radians(5.128) * math.sin(F)
    x, y, z = math.cos(beta) * math.cos(lam), math.cos(beta) * math.sin(lam), math.sin(beta)
    return _ecliptic_to_equatorial(x, y, z)


def elongation(name: str, when: datetime) -> float:
    """Angle between a planet and the sun as seen from Earth (degrees)."""
    r1, d1 = map(math.radians, planet_radec(name, when))
    r2, d2 = map(math.radians, sun_radec(when))
    c = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def sun_altitude(when: datetime, lat: float, lon: float) -> float:
    ra, dec = sun_radec(when)
    return horizontal(ra, dec, when, lat, lon)[1]


def darkness(when: datetime, lat: float, lon: float) -> str:
    """'day' | 'twilight' | 'dark' (sun more than 12° down: the bright stars all show)."""
    a = sun_altitude(when, lat, lon)
    return "day" if a > -0.8 else "twilight" if a > -12 else "dark"


def whats_up(when: datetime, lat: float, lon: float, min_alt: float = 5.0, faintest: float = 2.0) -> List[Body]:
    """Everything above min_alt, brightest first: the moon, planets, then stars."""
    out: List[Body] = []
    ra, dec = moon_radec(when)
    az, alt = horizontal(ra, dec, when, lat, lon)
    if alt >= min_alt:
        from core.app import sky
        out.append(Body("The moon", "moon", az, alt, -10, sky.moon(when).name.lower()))
    for name in PLANET_MAG:
        if name == "Mercury" and elongation(name, when) < 15:
            continue                                         # lost in the sun's glare
        ra, dec = planet_radec(name, when)
        az, alt = horizontal(ra, dec, when, lat, lon)
        if alt >= min_alt:
            out.append(Body(name, "planet", az, alt, PLANET_MAG[name], PLANET_HINT[name]))
    for name, ra_h, dec, mag, hint in STARS:
        if mag > faintest and name != "Polaris":
            continue
        az, alt = horizontal(ra_h * 15, dec, when, lat, lon)
        if alt >= min_alt:
            out.append(Body(name, "star", az, alt, mag, hint))
    out.sort(key=lambda b: b.mag)
    return out


def find_south_pole_or_north(when: datetime, lat: float, lon: float) -> str:
    """How to find a direction by the stars here and now (or '' if it can't be seen)."""
    if lat >= 0:
        ra, dec = STARS[[s[0] for s in STARS].index("Polaris")][1:3]
        az, alt = horizontal(ra * 15, dec, when, lat, lon)
        if alt < 2:
            return "The North Star is too low to see from here."
        return (f"North: the North Star (Polaris) is {alt:.0f}° up, almost exactly north. Find the Plough; "
                "the two stars at the end of its pan (Dubhe and Merak) point to it.")
    names = [s[0] for s in STARS]
    acrux, gacrux = (STARS[names.index(n)] for n in ("Acrux", "Gacrux"))
    a_az, a_alt = horizontal(acrux[1] * 15, acrux[2], when, lat, lon)
    if a_alt < 2:
        return "The Southern Cross is below the horizon now."
    return ("South: find the Southern Cross; follow its long bar (from Gacrux at the top through Acrux at the "
            "foot) about four and a half times its length — the point below that on the horizon is south.")
