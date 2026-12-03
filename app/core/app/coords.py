"""
Coordinates in and out: typed into the map's search box, shown when you tap.

Reads the ways people write them down:
    53.068, -4.076             53.068 -4.076
    53.068N 4.076W             N53.068 W4.076
    53°04'05"N 4°04'34"W       53 4 5 N, 4 4 34 W
    53°4.08'N 4°4.57'W         (degrees and decimal minutes — GPS units)
Latitude first unless the letters say otherwise ("4.07W 53.06N" works too).

    parse("53°04'05\\"N 4°04'34\\"W") → (53.068, -4.076)
    decimal(53.068, -4.076) → "53.06806, -4.07611"
    dms(53.068, -4.076)     → "53°04′05″N  4°04′34″W"
"""

import re
from typing import Optional, Tuple

_TOKEN = re.compile(r"\||[NSEWnsew]|[-+]?\d+(?:\.\d+)?|[°º˚'′’\"″”]")


def parse(text: str) -> Optional[Tuple[float, float]]:
    """(lat, lon) when the text is a pair of coordinates, else None."""
    t = text.strip()
    if not t or not re.search(r"\d", t) or re.search(r"[A-Za-z]{2,}", t):
        return None                                       # words → it's a place name
    # Step 1: separators. "53.1, -4.0" / "53.1,-4.0" / "53 4 5 N; 4 4 34 W" → "|";
    # a comma inside a number ("53,068") is a decimal point
    t = re.sub(r"[,;]\s+|;", " | ", t)
    t = re.sub(r"(\d+\.\d+),", r"\1 | ", t)
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)
    if re.sub(_TOKEN.pattern, "", t).strip():
        return None                                       # something that isn't a coordinate

    # Step 2: walk the tokens. A coordinate is: [letter] deg [min [sec]] [letter].
    # Its numbers end after a decimal fraction, after three, at a sign, a
    # separator or a trailing letter.
    coords = []                          # [letter, [numbers], numbers done, letter done]
    cur = None
    for tok in _TOKEN.findall(t):
        if tok in "°º˚'′’\"″”":
            continue
        if tok == "|":
            cur = None
            continue
        if tok.isalpha():
            letter = tok.upper()
            if cur and cur[1] and not cur[3] and not cur[0]:
                cur[0], cur[3] = letter, True             # trailing: "53.1N"
                cur = None
            else:
                cur = [letter, [], False, False]          # leading: "N53.1"
                coords.append(cur)
            continue
        number = float(tok)
        signed = tok[0] in "+-"
        if cur is None or cur[2] or len(cur[1]) == 3 or (signed and cur[1]):
            cur = [None, [], False, False]
            coords.append(cur)
        cur[1].append(number)
        if "." in tok or len(cur[1]) == 3:
            cur[2] = True                                 # no more numbers for this one
    if len(coords) != 2 or not all(c[1] for c in coords):
        return None

    # Step 3: numbers → degrees, with the hemisphere's sign
    values = []
    for letter, nums, _, _ in coords:
        deg, rest = nums[0], nums[1:]
        if any(n < 0 or n >= 60 for n in rest):
            return None
        value = abs(deg) + sum(n / 60 ** (i + 1) for i, n in enumerate(rest))
        if deg < 0 or letter in ("S", "W"):
            value = -value
        values.append((value, letter))
    # Step 4: which is which — the letters decide, else latitude first
    (a, la), (b, lb) = values
    if la in ("E", "W") or lb in ("N", "S"):
        a, b = b, a
    lat, lon = a, b
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return round(lat, 6), round(lon, 6)


def decimal(lat: float, lon: float, places: int = 5) -> str:
    return f"{lat:.{places}f}, {lon:.{places}f}"


def _dms(value: float, pos: str, neg: str) -> str:
    v = abs(value)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60)
    if s == 60:
        s, m = 0, m + 1
    if m == 60:
        m, d = 0, d + 1
    return f"{d}°{m:02d}′{s:02d}″{pos if value >= 0 else neg}"


def dms(lat: float, lon: float) -> str:
    return f"{_dms(lat, 'N', 'S')}  {_dms(lon, 'E', 'W')}"


def grid_step(degrees_across: float) -> float:
    """A round grid spacing giving roughly 4–8 lines across this many degrees."""
    steps = (30, 15, 10, 5, 2, 1, 0.5, 0.25, 10 / 60, 5 / 60, 2 / 60, 1 / 60,
             30 / 3600, 15 / 3600, 10 / 3600, 5 / 3600)
    for s in steps:
        if degrees_across / s >= 4:
            return s
    return steps[-1]


def grid_label(value: float, step: float, pos: str, neg: str) -> str:
    """A grid line's label, only as fine as the spacing needs: 53°N, 53°30′N, 53°04′30″N."""
    letter = pos if value >= 0 else neg
    v = abs(value) + 1e-9
    d = int(v)
    if step >= 1:
        return f"{d}°{letter}"
    m = (v - d) * 60
    if step >= 1 / 60:
        return f"{d}°{int(round(m)):02d}′{letter}" if round(m) else f"{d}°{letter}"
    s = (m - int(m)) * 60
    return f"{d}°{int(m):02d}′{int(round(s)):02d}″{letter}"
