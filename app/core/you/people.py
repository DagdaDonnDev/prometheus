"""
People cards (roadmap item 4) — one card per person in the group. No Qt.

Each person is a markdown file, memory/people/<Name>.md: the card's fields as
properties at the top (the same small YAML Obsidian writes), notes below.

    ---
    name: John
    relation: brother
    skills:
      - carpentry
    allergies:
      - penicillin
    carrying capacity: 80 kg
    ---
    Bad knee — no long downhill walks.

When an Obsidian vault is set, the cards are mirrored to
<vault>/Prometheus/People/<Name>.md and edits on either side come back (see
sync_vault). Medical answers and any answer naming someone read the cards
(for_prompt).
"""

import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.library.obsidian import dump_frontmatter, parse_frontmatter, safe_name

FOLDER = Path("memory") / "people"
VAULT_FOLDER = "People"                      # inside <vault>/Prometheus/

# The card, in order: (property name in the file, label on the card, a list?)
FIELDS: List[Tuple[str, str, bool]] = [
    ("relation", "Relation", False),
    ("skills", "Skills", True),
    ("allergies", "Allergies", True),
    ("conditions", "Conditions", True),
    ("medications", "Medications", True),
    ("blood type", "Blood type", False),
    ("carrying capacity", "Carrying capacity", False),
]
LIST_FIELDS = {k for k, _, is_list in FIELDS if is_list}
# What the medical side needs to know first
MEDICAL = ("allergies", "conditions", "medications", "blood type")

_lock = threading.RLock()


@dataclass
class Person:
    name: str
    fields: Dict[str, object] = field(default_factory=dict)
    notes: str = ""

    def get(self, key: str):
        value = self.fields.get(key)
        if key in LIST_FIELDS:
            return [v for v in (value or []) if str(v).strip()]
        return (value or "").strip() if isinstance(value, str) else (value or "")

    def to_text(self) -> str:
        """Step 1: name first, then the card's fields in order (empty ones too, so
        they're there to fill in Obsidian), then anything else kept; notes below."""
        props: Dict[str, object] = {"name": self.name}
        for key, _, is_list in FIELDS:
            props[key] = self.get(key) if is_list else (self.get(key) or "")
        for key, value in self.fields.items():
            if key not in props and key != "name":
                props[key] = value
        return dump_frontmatter(props) + "\n" + (self.notes.strip() + "\n" if self.notes.strip() else "")

    @staticmethod
    def from_text(text: str, fallback_name: str = "") -> "Person":
        props, body = parse_frontmatter(text)
        name = str(props.pop("name", "") or fallback_name).strip()
        fields: Dict[str, object] = {}
        for key, value in props.items():
            key = key.strip().lower().replace("_", " ")
            if key in LIST_FIELDS:
                if isinstance(value, str):
                    value = [v.strip() for v in value.split(",") if v.strip()]
                fields[key] = [str(v) for v in (value or [])]
            else:
                fields[key] = "" if value is None else (", ".join(value) if isinstance(value, list) else str(value))
        return Person(name=name, fields=fields, notes=body.strip())

    def medical_words(self) -> str:
        """'allergic to penicillin; has asthma; takes salbutamol; blood type O+' (or "")."""
        bits = []
        if self.get("allergies"):
            bits.append("allergic to " + ", ".join(self.get("allergies")))
        if self.get("conditions"):
            bits.append("has " + ", ".join(self.get("conditions")))
        if self.get("medications"):
            bits.append("takes " + ", ".join(self.get("medications")))
        if self.get("blood type"):
            bits.append("blood type " + self.get("blood type"))
        return "; ".join(bits)

    def summary(self) -> str:
        """One line for a prompt or a list: 'John (brother) — allergic to …; skills: …'."""
        head = self.name + (f" ({self.get('relation')})" if self.get("relation") else "")
        bits = []
        if self.medical_words():
            bits.append(self.medical_words())
        if self.get("skills"):
            bits.append("skills: " + ", ".join(self.get("skills")))
        if self.get("carrying capacity"):
            bits.append("carries up to " + self.get("carrying capacity"))
        return head + (" — " + "; ".join(bits) if bits else "")


def file_name(name: str) -> str:
    return (safe_name(name, 60) or "Person") + ".md"


class People:
    """The cards on disk. Every change goes straight to the person's file."""

    def __init__(self, folder: Path = None):
        self.folder = Path(folder) if folder else FOLDER

    # ── Reading ─────────────────────────────────────────────────────────────

    def all(self) -> List[Person]:
        if not self.folder.is_dir():
            return []
        out = []
        for path in sorted(self.folder.glob("*.md"), key=lambda p: p.stem.lower()):
            try:
                out.append(Person.from_text(path.read_text(encoding="utf-8"), path.stem))
            except OSError:
                continue
        return out

    def get(self, name: str) -> Optional[Person]:
        want = (name or "").strip().lower()
        for p in self.all():
            if p.name.lower() == want:
                return p
        return None

    def count(self) -> int:
        return len(self.all())

    def path_for(self, name: str) -> Path:
        return self.folder / file_name(name)

    # ── Changing ────────────────────────────────────────────────────────────

    def save(self, person: Person, old_name: str = "") -> Person:
        """Write the card; a new name moves the file (old_name = the name it had)."""
        person.name = (person.name or "").strip()
        if not person.name:
            raise ValueError("A card needs a name")
        with _lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            target = self.path_for(person.name)
            if old_name and old_name.strip().lower() != person.name.lower():
                old = self.path_for(old_name)
                if target.exists():
                    raise ValueError(f"There's already a card for {person.name}")
                if old.exists():
                    old.unlink()
            target.write_text(person.to_text(), encoding="utf-8")
        return person

    def add(self, name: str, relation: str = "") -> Person:
        if self.get(name):
            raise ValueError(f"There's already a card for {name.strip()}")
        return self.save(Person(name=name.strip(), fields={"relation": relation.strip()}))

    def delete(self, name: str) -> bool:
        with _lock:
            path = self.path_for(name)
            if path.exists():
                path.unlink()
                return True
        return False

    def set_field(self, name: str, key: str, value: str) -> Person:
        """
        One field on someone's card — what the AI's "take note that John's
        carrying capacity is 80 kg" will use (roadmap item 6). List fields gain
        the value (once); others are replaced. "notes" adds a line to the notes.
        """
        person = self.get(name)
        if person is None:
            raise KeyError(name)
        key = key.strip().lower().replace("_", " ")
        value = value.strip()
        if key == "notes":
            person.notes = (person.notes.rstrip() + "\n" + value).strip()
        elif key in LIST_FIELDS:
            items = person.get(key)
            if value.lower() not in (v.lower() for v in items):
                items.append(value)
            person.fields[key] = items
        else:
            person.fields[key] = value
        return self.save(person)

    # ── For answers ─────────────────────────────────────────────────────────

    def named_in(self, text: str) -> List[Person]:
        """Cards whose name is a whole word in the text ("john's", "John" both count)."""
        low = (text or "").lower()
        return [p for p in self.all()
                if p.name and re.search(r"(?<![\w])" + re.escape(p.name.lower()) + r"(?![\w])", low)]

    def for_prompt(self, text: str, medical: bool) -> str:
        """
        What the answer should know about the group:
          medical question → everyone with anything medical on their card
          anyone named     → their whole card line
        Empty when nothing applies.
        """
        people = self.all()
        if not people:
            return ""
        named = {p.name for p in self.named_in(text)}
        lines = []
        for p in people:
            if p.name in named:
                lines.append(p.summary())
            elif medical and p.medical_words():
                lines.append(p.name + " — " + p.medical_words())
        if not lines:
            return ""
        return ("People in their group (from their people cards — take these into account, "
                "e.g. never suggest something someone is allergic to):\n- " + "\n- ".join(lines))


# ── Obsidian mirror ─────────────────────────────────────────────────────────

def _digest(text: str) -> str:
    return hashlib.sha1(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def sync_vault(vault_root: Path, people: People = None, state_path: Path = None) -> List[str]:
    """
    Both ways, between memory/people/ and <vault>/Prometheus/People/:

    Step 1: for each name on either side, compare both files with what they
            were at the last sync (a digest kept in memory/people/.sync.json)
    Step 2: only one side changed → copy it over; both changed → the newer file
            wins; new on one side → copied; deleted on one side and the other
            unchanged since → deleted there too
    Step 3: remember the digests for next time
    Returns what happened, in plain words (for the Obsidian status line).
    """
    people = people or People()
    vault_dir = Path(vault_root) / VAULT_FOLDER
    state_path = state_path or (people.folder / ".sync.json")
    try:
        last = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    done: List[str] = []
    with _lock:
        people.folder.mkdir(parents=True, exist_ok=True)
        vault_dir.mkdir(parents=True, exist_ok=True)
        names = {p.name for p in people.folder.glob("*.md")} | {p.name for p in vault_dir.glob("*.md")}
        now: Dict[str, str] = {}
        for fname in sorted(names):
            app_file, vault_file = people.folder / fname, vault_dir / fname
            a = app_file.read_text(encoding="utf-8") if app_file.exists() else None
            v = vault_file.read_text(encoding="utf-8") if vault_file.exists() else None
            was = last.get(fname)
            a_changed = a is not None and _digest(a) != was
            v_changed = v is not None and _digest(v) != was
            if a is not None and v is not None:
                if _digest(a) == _digest(v):
                    now[fname] = _digest(a)
                    continue
                use_vault = v_changed and (not a_changed or vault_file.stat().st_mtime > app_file.stat().st_mtime)
                if use_vault:
                    app_file.write_text(v, encoding="utf-8")
                    done.append(f"{Path(fname).stem} read back")
                    now[fname] = _digest(v)
                else:
                    vault_file.write_text(a, encoding="utf-8")
                    now[fname] = _digest(a)
            elif a is not None:                                # only in the app
                if was is not None and not a_changed:          # deleted in Obsidian
                    app_file.unlink()
                    done.append(f"{Path(fname).stem} removed (deleted in Obsidian)")
                else:
                    vault_file.write_text(a, encoding="utf-8")
                    now[fname] = _digest(a)
            elif v is not None:                                # only in the vault
                if was is not None and not v_changed:          # deleted in the app
                    vault_file.unlink()
                else:
                    app_file.write_text(v, encoding="utf-8")
                    done.append(f"{Path(fname).stem} added from Obsidian")
                    now[fname] = _digest(v)
        try:
            state_path.write_text(json.dumps(now, indent=1), encoding="utf-8")
        except OSError:
            pass
    return done
