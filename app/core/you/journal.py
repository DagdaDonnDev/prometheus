"""
The journal (roadmap item 5): what happened, in your words — typed or spoken.
No Qt. Kept in memory/journal.sqlite (in the backups, never sent anywhere).

Each entry gets, by itself: the date and time, the day number, where you are
(the place you set on the map, or your estimate) and the weather you reported
there today. All of it can be changed before or after saving.

The AI reads it when a question is about what happened ("when did we last
find water?") — on by default, Settings → You → "Let Prometheus read my journal".
"""

import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PATH = Path("memory") / "journal.sqlite"
_lock = threading.RLock()


@dataclass
class Entry:
    id: int
    created: datetime
    day: int
    text: str
    place: str = ""
    weather: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None

    def meta(self) -> str:
        """'Tue 8 Dec, 14:05 · Day 12 · Glenveagh · rain, windy'."""
        bits = [self.created.strftime("%a %d %b, %H:%M").replace(" 0", " ")]
        if self.day:
            bits.append(f"Day {self.day}")
        if self.place:
            bits.append(self.place)
        if self.weather:
            bits.append(self.weather)
        return " · ".join(bits)


class Journal:
    def __init__(self, path: Path = None):
        self.path = Path(path) if path else PATH

    def _db(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path))
        db.execute("CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                   "created TEXT NOT NULL, day INTEGER, text TEXT NOT NULL, place TEXT, weather TEXT, "
                   "lat REAL, lon REAL)")
        db.execute("CREATE INDEX IF NOT EXISTS entries_created ON entries(created)")
        return db

    @staticmethod
    def _row(r) -> Entry:
        return Entry(id=r[0], created=datetime.fromisoformat(r[1]), day=r[2] or 0, text=r[3],
                     place=r[4] or "", weather=r[5] or "", lat=r[6], lon=r[7])

    # ── Changing ────────────────────────────────────────────────────────────

    def add(self, text: str, day: int = 0, place: str = "", weather: str = "",
            where: Tuple[float, float] = None, when: datetime = None) -> Entry:
        text = (text or "").strip()
        if not text:
            raise ValueError("An entry needs some words")
        when = (when or datetime.now()).replace(microsecond=0)
        lat, lon = where if where else (None, None)
        with _lock:
            db = self._db()
            cur = db.execute("INSERT INTO entries (created, day, text, place, weather, lat, lon) "
                             "VALUES (?,?,?,?,?,?,?)", (when.isoformat(), day, text, place, weather, lat, lon))
            db.commit()
            new_id = cur.lastrowid
            db.close()
        return Entry(new_id, when, day, text, place, weather, lat, lon)

    def update(self, entry_id: int, text: str = None, place: str = None, weather: str = None):
        sets, args = [], []
        for col, value in (("text", text), ("place", place), ("weather", weather)):
            if value is not None:
                sets.append(f"{col} = ?")
                args.append(value.strip())
        if not sets:
            return
        with _lock:
            db = self._db()
            db.execute(f"UPDATE entries SET {', '.join(sets)} WHERE id = ?", args + [entry_id])
            db.commit()
            db.close()

    def delete(self, entry_id: int):
        with _lock:
            db = self._db()
            db.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
            db.commit()
            db.close()

    # ── Reading ─────────────────────────────────────────────────────────────

    def all(self, query: str = "", limit: int = 500) -> List[Entry]:
        """Newest first; query = words that must all be in the text, place or weather."""
        sql, args = "SELECT id, created, day, text, place, weather, lat, lon FROM entries", []
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 1]
        if words:
            sql += " WHERE " + " AND ".join(["lower(text || ' ' || coalesce(place,'') || ' ' || "
                                             "coalesce(weather,'')) LIKE ?"] * len(words))
            args += [f"%{w}%" for w in words]
        sql += " ORDER BY created DESC, id DESC LIMIT ?"
        args.append(limit)
        if not self.path.exists():
            return []
        with _lock:
            db = self._db()
            rows = db.execute(sql, args).fetchall()
            db.close()
        return [self._row(r) for r in rows]

    def newest(self) -> Optional[Entry]:
        got = self.all(limit=1)
        return got[0] if got else None

    def count(self) -> int:
        if not self.path.exists():
            return 0
        with _lock:
            db = self._db()
            n = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
            db.close()
        return n

    def with_places(self) -> List[Entry]:
        """Entries that know where they were written (for pins on the map)."""
        return [e for e in self.all() if e.lat is not None and e.lon is not None]

    # ── For answers ─────────────────────────────────────────────────────────

    def for_prompt(self, question: str, limit: int = 4, words: int = 60, asked: bool = False) -> str:
        """
        Step 1: is the question about what happened? (wants_journal)
        Step 2: the entries on its subject (core/ai/librarian.relevant), newest
                first; none on the subject → the newest few
        Step 3: each with its date, day and place, cut to `words`
        """
        if not asked and not wants_journal(question):        # (asked: the AI's journal tool)
            return ""
        entries = self.all(limit=300)
        if not entries:
            return ""
        from core.ai.librarian import relevant, subject_words
        topic = _JOURNAL_TALK.sub(" ", question)
        on_subject = [e for e in entries if subject_words(topic) and relevant(topic, e.text + " " + e.place)]
        picked = (on_subject or entries)[:limit]
        lines = []
        for e in picked:
            text = " ".join(e.text.split()[:words]) + ("…" if len(e.text.split()) > words else "")
            lines.append(f"- {e.meta()}: {text}")
        return ("From their journal (newest first — what they wrote, with when and where):\n"
                + "\n".join(lines))


_ASKS = re.compile(r"\b(journal|diary|log(?:ged)?|wrote|written|note[sd]?|when did (?:we|i)|last time|"
                   r"what did (?:we|i) (?:do|find|see|eat)|did (?:we|i) (?:find|see|go|eat|meet)|"
                   r"how long (?:ago|since)|yesterday|last (?:week|night|month))\b", re.I)
# Words about looking back, not the subject ("when did we last FIND WATER" → water)
_JOURNAL_TALK = re.compile(r"\b(journal|diary|log(?:ged)?|in my|did|we|i|when|last|time|what|where|write|wrote|"
                           r"find|found|see|saw|get|got|go|went|make|made|do|did|have|had|yesterday|week|"
                           r"night|month|ago|since|how long)\b", re.I)


def wants_journal(text: str) -> bool:
    """Does the question look back at what happened?"""
    return bool(_ASKS.search(text or ""))


def group(entries: List[Entry], today: date = None) -> List[Tuple[str, List[Entry]]]:
    """[('Today', […]), ('Yesterday', […]), ('This week', […]), ('Earlier', […])] — empty ones left out."""
    today = today or date.today()
    out: Dict[str, List[Entry]] = {"Today": [], "Yesterday": [], "This week": [], "Earlier": []}
    for e in entries:
        d = e.created.date()
        key = ("Today" if d == today else "Yesterday" if d == today - timedelta(days=1)
               else "This week" if today - d < timedelta(days=7) else "Earlier")
        out[key].append(e)
    return [(k, v) for k, v in out.items() if v]
