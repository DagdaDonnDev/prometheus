"""
The group rota (roadmap item 12) — night watch, chores, and who's out where and
when they're due back. No Qt. Kept in memory/rota.json. Only offered once there's
a group (two or more people cards).

Fair turns: tonight's watch order and today's chores both move on one place each
day (by the day number), so nobody always gets the 2-to-4 slot or the latrine.
"""

import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PATH = Path("memory") / "rota.json"
DEFAULT_CHORES = ["Water", "Firewood", "Cooking", "Washing up", "Checking traps", "Latrine"]
_lock = threading.RLock()


def _hm(text: str) -> Tuple[int, int]:
    h, _, m = (text or "0:00").partition(":")
    return int(h) % 24, int(m or 0) % 60


def watch(names: List[str], start: str = "22:00", end: str = "06:00", hours: float = 2.0,
          day: int = 0) -> List[Tuple[str, str, str]]:
    """
    Tonight's watch: [(from, to, name)], start to end in shifts of `hours`
    (the last shift ends at `end`). The order moves on one place each day.
    """
    if not names or hours <= 0:
        return []
    sh, sm = _hm(start)
    eh, em = _hm(end)
    t = datetime(2000, 1, 1, sh, sm)
    stop = datetime(2000, 1, 1, eh, em)
    if stop <= t:
        stop += timedelta(days=1)                          # through the night
    order = names[day % len(names):] + names[:day % len(names)]
    out, i = [], 0
    while t < stop:
        nxt = min(stop, t + timedelta(hours=hours))
        out.append((t.strftime("%H:%M"), nxt.strftime("%H:%M"), order[i % len(order)]))
        t, i = nxt, i + 1
    return out


def chores(jobs: List[str], names: List[str], day: int = 0) -> List[Tuple[str, str]]:
    """Today's chores: [(chore, name)] — everyone moves on one chore each day."""
    if not jobs or not names:
        return []
    return [(job, names[(i + day) % len(names)]) for i, job in enumerate(jobs)]


@dataclass
class Trip:
    id: int
    name: str
    where: str
    left: float                     # time.time() when they set off
    back_by: float                  # when they're due back
    back: Optional[float] = None    # when they came back (None: still out)

    def late_minutes(self, now: float = None) -> int:
        now = now or time.time()
        return max(0, int((now - self.back_by) // 60)) if self.back is None else 0

    def words(self, now: float = None) -> str:
        """'John — to the river, back by 16:00' (+ ', 20 min late')."""
        due = datetime.fromtimestamp(self.back_by).strftime("%H:%M")
        late = self.late_minutes(now)
        return f"{self.name} — {self.where}, back by {due}" + (f" · {late} min late" if late else "")


class Rota:
    def __init__(self, path: Path = None):
        self.path = Path(path) if path else PATH

    def load(self) -> Dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.setdefault("watch", {"start": "22:00", "end": "06:00", "hours": 2.0, "off": []})
        data.setdefault("chores", list(DEFAULT_CHORES))
        data.setdefault("trips", [])
        return data

    def save(self, data: Dict):
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".saving")
            tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)

    # ── Out and back ────────────────────────────────────────────────────────

    def set_off(self, name: str, where: str, back_by: float, now: float = None) -> Trip:
        data = self.load()
        tid = max([t["id"] for t in data["trips"]] + [0]) + 1
        trip = {"id": tid, "name": name.strip(), "where": where.strip() or "out",
                "left": now or time.time(), "back_by": back_by, "back": None}
        data["trips"].append(trip)
        self.save(data)
        return Trip(**trip)

    def came_back(self, trip_id: int, now: float = None):
        data = self.load()
        for t in data["trips"]:
            if t["id"] == trip_id:
                t["back"] = now or time.time()
        # keep the last 50 finished trips
        done = [t for t in data["trips"] if t["back"]]
        data["trips"] = [t for t in data["trips"] if not t["back"]] + done[-50:]
        self.save(data)

    def out_now(self) -> List[Trip]:
        return sorted((Trip(**t) for t in self.load()["trips"] if not t["back"]), key=lambda t: t.back_by)

    def overdue(self, now: float = None) -> List[Trip]:
        return [t for t in self.out_now() if t.late_minutes(now) > 0]


def back_by(text: str, now: datetime = None) -> float:
    """'16:00' → today at 16:00 (tomorrow if that's already past) as time.time()."""
    now = now or datetime.now()
    h, m = _hm(text)
    when = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if when <= now:
        when += timedelta(days=1)
    return when.timestamp()
