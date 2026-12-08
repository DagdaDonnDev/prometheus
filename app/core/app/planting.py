"""
The planting calendar (roadmap item 7) — from the climate data the map already
has (core/app/climate.normals): when frosts usually end and start, how long the
growing season is, and what can go in the ground each month where you are.
No Qt; the page is Tools › Planting.

How it's worked out (estimates, and they say so):
  Step 1: the twelve monthly averages become a smooth year — each month's value
          sits on its 15th, the days between are filled in on a straight line
  Step 2: frost risk = the average night low under FROST_LOW (4 °C): on such
          nights a frost is fairly likely. The last spring frost is the end of
          that stretch before the warm months; the first autumn frost its start
          after them. (Dublin: mid-April / mid-November; Moscow: early May / early
          October — about right for a typical year.)
  Step 3: the growing season = the days the average temperature is 5 °C or more
          (the usual "thermal growing season")
  Step 4: each crop has a sowing temperature range and is either hardy (light
          frost is fine) or tender (only after the last frost, plus a margin,
          and with enough frost-free days left to ripen). A month counts when at
          least 10 of its days qualify.
The crop figures are the common seed-packet timings; the farming books in the
library have the detail for your soil — the page has a button to ask them.
"""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

FROST_LOW = 4.0                 # °C average night low: below this, frosts are fairly likely
GROW_MEAN = 5.0                 # °C average temperature: above this, plants grow
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
_MID = [15, 46, 74, 105, 135, 166, 196, 227, 258, 288, 319, 349]          # day of year of each 15th


@dataclass
class Crop:
    name: str
    low: float                  # coolest average temperature to sow / plant out in, °C
    high: float                 # warmest (above it, cool crops bolt or fail), °C
    hardy: bool                 # light frost is fine
    days: int                   # sowing to harvest, roughly
    after_frost_weeks: int = 0  # tender crops: weeks after the last frost (−2 = two weeks before)
    indoors_weeks: int = 0      # start indoors this many weeks before planting out (0 = sow outside)
    how: str = "sow"            # sow | plant (tubers, sets, seedlings)


CROPS = [
    Crop("Broad beans", 5, 18, True, 100),
    Crop("Peas", 7, 22, True, 70),
    Crop("Onions (sets)", 6, 20, True, 100, how="plant"),
    Crop("Spinach", 6, 18, True, 45),
    Crop("Radish", 6, 22, True, 28),
    Crop("Lettuce", 7, 22, True, 50),
    Crop("Carrots", 8, 22, True, 75),
    Crop("Beetroot", 8, 22, True, 65),
    Crop("Cabbage and kale", 7, 20, True, 90, indoors_weeks=5),
    Crop("Potatoes", 7, 22, False, 100, after_frost_weeks=-2, how="plant"),
    Crop("French and runner beans", 13, 28, False, 60, after_frost_weeks=1),
    Crop("Courgettes and squash", 13, 30, False, 60, after_frost_weeks=2, indoors_weeks=4),
    Crop("Tomatoes", 13, 30, False, 80, after_frost_weeks=2, indoors_weeks=7, how="plant"),
    Crop("Sweetcorn", 14, 32, False, 85, after_frost_weeks=2, indoors_weeks=4),
]


def daily(monthly: List[float]) -> List[float]:
    """Step 1: 12 monthly values → 365 daily ones (each month's value on its 15th)."""
    out = []
    for d in range(1, 366):
        # the two 15ths either side (wrapping round the year)
        i = max((k for k in range(12) if _MID[k] <= d), default=-1)
        a, b = (i, (i + 1) % 12) if i >= 0 else (11, 0)
        da, db = _MID[a], _MID[b]
        if b <= a:
            db += 365
        dd = d if d >= da else d + 365
        t = (dd - da) / (db - da)
        out.append(monthly[a] + (monthly[b] - monthly[a]) * t)
    return out


def day_to_date(d: int, year: int = None) -> date:
    return date(year or date.today().year, 1, 1) + timedelta(days=(d - 1) % 365)


def nice(d: Optional[int]) -> str:
    """Day of year → 'mid April' / 'early May' / 'late October'."""
    if d is None:
        return ""
    when = day_to_date(d, 2025)                                # any non-leap year
    part = "early" if when.day <= 10 else "mid" if when.day <= 20 else "late"
    return f"{part} {MONTHS[when.month - 1]}"


@dataclass
class Season:
    last_frost: Optional[int]       # day of year (None: no frost in a usual year, or frost all year)
    first_frost: Optional[int]
    frost: str                      # "none" | "all year" | "some"
    growing_days: int
    mean: List[float]               # daily average temperature
    low: List[float]                # daily average night low

    def frost_free_days(self) -> int:
        if self.frost == "none":
            return 365
        if self.frost == "all year":
            return 0
        return (self.first_frost - self.last_frost) % 365

    def words(self) -> List[str]:
        out = []
        if self.frost == "none":
            out.append("Frost is unusual here in a normal year.")
        elif self.frost == "all year":
            out.append("Frost is possible in any month here.")
        else:
            out.append(f"Last frost usually around {nice(self.last_frost)}; first frost around "
                       f"{nice(self.first_frost)} — about {self.frost_free_days()} frost-free days.")
        out.append(f"Growing season (average 5 °C or more): about {self.growing_days} days a year.")
        return out


def season(normals) -> Season:
    """Steps 2–3: frost dates and the growing season from climate.normals(…)."""
    low = daily(list(normals.low))
    mean = daily([(a + b) / 2 for a, b in zip(normals.low, normals.high)])
    frosty = [x < FROST_LOW for x in low]
    growing = sum(1 for x in mean if x >= GROW_MEAN)
    if not any(frosty):
        return Season(None, None, "none", growing, mean, low)
    if all(frosty):
        return Season(None, None, "all year", growing, mean, low)
    # From the warmest night, walk back to the last frosty night (spring) and
    # forward to the first one (autumn) — works north and south of the equator
    warm = max(range(365), key=lambda i: low[i])
    back = next(k for k in range(1, 366) if frosty[(warm - k) % 365])
    fwd = next(k for k in range(1, 366) if frosty[(warm + k) % 365])
    last = (warm - back) % 365 + 1
    first = (warm + fwd) % 365 + 1
    return Season(last, first, "some", growing, mean, low)


def good_days(crop: Crop, s: Season) -> List[int]:
    """Step 4: the days of the year this crop can go in outside."""
    out = []
    for d in range(1, 366):
        m = s.mean[d - 1]
        if not (crop.low <= m <= crop.high):
            continue
        if not crop.hardy:
            if s.frost == "all year":
                continue
            if s.frost == "some":
                # The window opens `after_frost_weeks` after the last frost (before
                # it, for potatoes) and the crop must be ready before the first frost
                offset = crop.after_frost_weeks * 7
                start = s.last_frost + offset
                window = s.frost_free_days() - offset
                if ((d - start) % 365) + crop.days > window:
                    continue
        out.append(d)
    return out


def months_for(days: List[int], at_least: int = 10) -> List[int]:
    """Months (0–11) with at least `at_least` of the days."""
    count = [0] * 12
    for d in days:
        count[day_to_date(d, 2025).month - 1] += 1
    return [m for m in range(12) if count[m] >= at_least]


def calendar(normals) -> Dict[str, object]:
    """{"season": Season, "crops": {name: {"outside": [months], "indoors": [months], "how": …}}}."""
    s = season(normals)
    crops = {}
    for c in CROPS:
        days = good_days(c, s)
        outside = months_for(days)
        indoors = []
        if c.indoors_weeks and days and s.frost == "some":      # (no frost: no need to start indoors)
            indoors = months_for([((d - 1 - c.indoors_weeks * 7) % 365) + 1 for d in days])
        crops[c.name] = {"outside": outside, "indoors": indoors, "how": c.how, "crop": c}
    return {"season": s, "crops": crops}


def this_month(cal: Dict, month: int) -> Dict[str, List[str]]:
    """What to do in a month (0–11): {"sow": […], "plant": […], "indoors": […]}."""
    out = {"sow": [], "plant": [], "indoors": []}
    for name, c in cal["crops"].items():
        if month in c["outside"]:
            if c["crop"].indoors_weeks and c["crop"].how == "sow":
                out["plant"].append(name + " (plants raised indoors, or sow outside)")
            else:
                out["plant" if c["how"] == "plant" or c["crop"].indoors_weeks else "sow"].append(name)
        if month in c["indoors"]:
            out["indoors"].append(name)
    return out
