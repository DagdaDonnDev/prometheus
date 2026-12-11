"""
Gaps — questions the library couldn't answer, kept so Study can fill them the
next time there's a connection (owner, 2026-12-10: "do 1": learn from its own
gaps).

    memory/gaps.json   {"gaps": [Gap, …], "last_fill": "YYYY-MM-DD"}

What counts as a gap (decided in core/answers/pipeline.py, recorded by the
window once the answer is shown):
- "nothing"   — the question names a subject and nothing in the library was on it
- "no steps"  — a how-to where the books mention it but don't give the steps
- "missing"   — a named thing (a film, a person…) with no article
- "unchecked" — a high-risk answer whose figures weren't in its passages

Filling (`fill`, run on a thread by the window when it's online and idle, or
by the Study page's "Fill now"):
Step 1: the gaps asked most, not tried today, a few at a time
Step 2: Study reads a handful of pages on it (the same Study as the Study page)
Step 3: the new notes are read back against the question — on the subject,
        and (when a librarian is given) the librarian finds the answer in them
Step 4: answered → "filled"; not → tried again another day; after MAX_TRIES
        days → "not online" (the wikis don't have it either)

No Qt here.
"""

import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional

GAPS_FILE = Path("memory") / "gaps.json"
MAX_TRIES = 3                 # days it looks online before giving up on one
PER_RUN = 3                   # gaps filled per run (each a few minutes of reading)
MINUTES_EACH = 3
PAGES_EACH = 4
KEEP_DONE = 60                # filled / given-up gaps kept for the list

WHY = {
    "nothing": "nothing in the library on it",
    "no steps": "the books mention it but don't give the steps",
    "missing": "not in the library",
    "unchecked": "some figures in the answer weren't in the books",
}

# The start of a question that isn't the subject ("how do I", "what is the")
_LEAD = re.compile(
    r"^\s*(?:(?:hey|ok|okay|so|and|but|please|quick question)[,\s]+)*"
    r"(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
    r"(?:how (?:do|can|could|would|should|to|did|does) (?:i |you |we |one |people |they )?|how to |"
    r"what (?:is|are|was|were|'s)(?: the| a| an)? |what's(?: the| a| an)? |who (?:is|was|were|are) |"
    r"tell me (?:about|how to|how)(?: the| a| an)? |explain(?: how| what)?(?: the| a| an)? |"
    r"where (?:is|are|can i find|do i find) |why (?:is|are|do|does) |when (?:is|are|do|does|did|should) |"
    r"do you (?:know|have) (?:anything )?(?:about|of)? ?|is there (?:a|an|any) |"
    r"give me (?:the )?(?:steps (?:for|to)|instructions for) |show me how to |what |which )",
    re.I)


@dataclass
class Gap:
    question: str                   # what they asked (with the last question when it leaned on it)
    topic: str                      # what Study reads about ("make charcoal from wood")
    section: str                    # the chat section it was asked in
    why: str                        # a key of WHY
    asked: int = 1
    first: str = ""
    last: str = ""
    status: str = "open"            # open | filled | not online
    tries: int = 0
    tried_on: str = ""
    notes: List[str] = field(default_factory=list)   # note files that answered it
    filled_on: str = ""

    def words(self) -> str:
        return WHY.get(self.why, self.why)


def topic_for(question: str) -> str:
    """'How do I make charcoal from wood?' → 'make charcoal from wood' (≤7 words)."""
    text = " ".join((question or "").split()).strip(" ?!.")
    for _ in range(2):                                   # "ok so how do I …"
        text = _LEAD.sub("", text).strip()
    text = re.sub(r"\s+(?:please|for me|then|again|now)$", "", text, flags=re.I)
    words = text.split()
    if not words:
        return ""
    from core.ai.librarian import subject_words
    if len(words) > 7:
        # Too long to search well: just the words that say what it's about
        words = subject_words(text)[:5] or words[:6]
    return " ".join(words)


def _same(a: str, b: str) -> bool:
    from core.library.study import same_subject
    from core.ai.librarian import subject_words
    if same_subject(a, b):
        return True
    sa, sb = set(subject_words(a)), set(subject_words(b))
    return bool(sa) and sa == sb


class Gaps:
    def __init__(self, path: Path = None):
        self.path = Path(path or GAPS_FILE)

    # ── Reading and writing ──────────────────────────────────────────────────

    def _load(self) -> Dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            data["gaps"] = [Gap(**{k: v for k, v in g.items() if k in Gap.__dataclass_fields__})
                            for g in data.get("gaps", [])]
            return data
        except Exception:
            return {"gaps": [], "last_fill": ""}

    def _save(self, data: Dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        out = dict(data, gaps=[asdict(g) for g in data["gaps"]])
        tmp = self.path.with_suffix(".saving")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def all(self) -> List[Gap]:
        return self._load()["gaps"]

    def open(self) -> List[Gap]:
        """Waiting to be filled, most asked first."""
        return sorted([g for g in self.all() if g.status == "open"], key=lambda g: (-g.asked, g.first))

    def count(self) -> int:
        return len(self.open())

    # ── Recording ────────────────────────────────────────────────────────────

    def add(self, question: str, section: str, why: str, topic: str = "") -> Optional[Gap]:
        """
        One question the library fell short on. The same subject asked again
        counts up instead of adding a line (and opens a filled one again —
        the notes didn't answer it after all).
        """
        topic = topic_for(topic or question)
        if not topic or why not in WHY:
            return None
        from core.ai.librarian import subject_words
        if not subject_words(topic):
            return None                                   # "tell me something" — nothing to study
        now = time.strftime("%Y-%m-%d %H:%M")
        data = self._load()
        for g in data["gaps"]:
            if _same(g.topic, topic):
                g.asked += 1
                g.last = now
                if why == "unchecked" or g.why != "unchecked":
                    g.why = why if g.why == "unchecked" else g.why
                if g.status == "filled" and g.filled_on != date.today().isoformat():
                    g.status, g.tries = "open", 0         # asked again after it was "filled"
                self._save(data)
                return g
        gap = Gap(question=" ".join(question.split())[:300], topic=topic, section=section, why=why,
                  first=now, last=now)
        data["gaps"].append(gap)
        self._trim(data)
        self._save(data)
        return gap

    def remove(self, topic: str) -> bool:
        data = self._load()
        before = len(data["gaps"])
        data["gaps"] = [g for g in data["gaps"] if g.topic != topic]
        if len(data["gaps"]) != before:
            self._save(data)
            return True
        return False

    def _trim(self, data: Dict):
        done = [g for g in data["gaps"] if g.status != "open"]
        if len(done) > KEEP_DONE:
            drop = {id(g) for g in sorted(done, key=lambda g: g.last)[:len(done) - KEEP_DONE]}
            data["gaps"] = [g for g in data["gaps"] if id(g) not in drop]

    # ── Filling ──────────────────────────────────────────────────────────────

    def due(self, today: str = "") -> List[Gap]:
        """Open gaps not tried today, most asked first."""
        today = today or date.today().isoformat()
        return [g for g in self.open() if g.tried_on != today]

    def finished(self, topic: str, answered: bool, notes: List[str], today: str = ""):
        """Step 4: what one try came to."""
        today = today or date.today().isoformat()
        data = self._load()
        for g in data["gaps"]:
            if g.topic != topic:
                continue
            g.tries += 1
            g.tried_on = today
            if answered:
                g.status, g.notes, g.filled_on = "filled", list(notes)[:6], today
            elif g.tries >= MAX_TRIES:
                g.status = "not online"
        data["last_fill"] = today
        self._save(data)


# ── Step 3: did the new notes answer it? ─────────────────────────────────────

def notes_of(topic: str, state_path: Path = None) -> List[Path]:
    """The note files Study has for a subject (merged subjects included)."""
    from core.library import study
    state = study._load_state(state_path)
    name = study.existing_subject(topic, state_path) or topic
    t = state.get("topics", {}).get(name, {})
    out = []
    for key in t.get("pages", []):
        f = state.get("pages", {}).get(key, {}).get("file")
        if f and Path(f).exists():
            out.append(Path(f))
    return out


def answered_by(question: str, notes: List[Path],
                extract: Optional[Callable[[str, list], object]] = None) -> List[Path]:
    """
    The notes that answer the question: on its subject (the same test the
    answers use), and — with a librarian — it finds the answer in them, the
    same way it would when the question is asked again in a chat.
    """
    from core.ai.librarian import relevant
    texts = []
    for f in notes:
        try:
            texts.append((f, f.read_text(encoding="utf-8")))
        except OSError:
            continue
    on = [(f, t) for f, t in texts if relevant(question, f"{f.stem} {t}")]
    if not on or extract is None:
        return [f for f, _ in on]
    try:
        facts = extract(question, [(f.stem, t) for f, t in on[:4]])
    except Exception:
        return [f for f, _ in on]
    if getattr(facts, "failed", False):
        return [f for f, _ in on]                     # couldn't ask: on-subject notes will do
    if not getattr(facts, "found", False):
        return []
    cited = facts.cited() if hasattr(facts, "cited") else set()
    picked = [on[n - 1][0] for n in sorted(cited) if 0 < n <= len(on[:4])]
    return picked or [f for f, _ in on[:1]]


@dataclass
class Filled:
    topic: str
    answered: bool
    notes: List[str]
    read: int = 0
    error: str = ""


def fill(complete: Callable[[str, str], str], extract=None, gaps: Gaps = None, limit: int = PER_RUN,
         minutes: float = MINUTES_EACH, pages: int = PAGES_EACH, say: Callable[[str], None] = None,
         stopped: Callable[[], bool] = None, study_args: Dict = None) -> List[Filled]:
    """
    Steps 1-4 for up to `limit` gaps. `complete` writes the notes (Study's
    model), `extract(question, passages)` is the librarian's check (None =
    on-subject notes count). `study_args` go to Study (tests: fetch, shelf…).
    """
    from core.library import study
    gaps = gaps or Gaps()
    say = say or (lambda s: None)
    stopped = stopped or (lambda: False)
    args = dict(study_args or {})
    out = []
    for gap in gaps.due()[:limit]:
        if stopped():
            break
        say(f"Reading about {gap.topic}")
        topic = study.existing_subject(gap.topic, args.get("state_path")) or gap.topic
        try:
            run = study.Study(topic, complete, minutes=minutes, max_pages=pages, **args)
            p = run.run()
        except Exception as e:
            gaps.finished(gap.topic, False, [])
            out.append(Filled(gap.topic, False, [], 0, str(e)))
            continue
        if stopped():
            # cut short (they started chatting): not a real try — the notes so far stay
            out.append(Filled(gap.topic, False, [], p.read, "stopped"))
            break
        found = answered_by(gap.question, notes_of(run.topic, args.get("state_path")), extract)
        gaps.finished(gap.topic, bool(found), [f.stem for f in found])
        out.append(Filled(gap.topic, bool(found), [f.stem for f in found], p.read))
        say(f"{gap.topic}: " + ("answered by the new notes" if found else "not answered yet"))
    return out
