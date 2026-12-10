"""
"About you" filled in from a file you already have (owner, 2026-12-10: "if
there is an existing md file about the user auto fill the data in the about
you section, or allow the user to choose a file … letting the ai parse it").
No Qt.

Step 1: properties at the top of a Markdown note (name:, location:, work:,
        people:, likes:, skills:… — Obsidian's Properties)
Step 2: "Key: value" lines in the text ("Name: Sam", "- Lives in: Galway")
Step 3: the rest, read by the small model (core/you/notice's format) — every
        value must be made of words the file has (notice._grounded)
Nothing is saved until you choose: proposals() → you tick → apply().

find_in_vault(vault) → notes that look like they're about you (About me, Me,
Profile, Bio…), outside Prometheus's own folder.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

# A note's property names → the profile's fields
_KEYS = {
    "name": "name", "full name": "name", "first name": "name", "called": "name",
    "location": "location_estimate", "lives in": "location_estimate", "live in": "location_estimate",
    "home": "location_estimate", "town": "location_estimate", "city": "location_estimate",
    "where": "location_estimate", "from": "location_estimate", "based in": "location_estimate",
    "work": "work", "job": "work", "occupation": "work", "profession": "work", "role": "work",
    "people": "mentioned_people", "family": "mentioned_people", "friends": "mentioned_people",
    "pets": "mentioned_people", "partner": "mentioned_people", "kids": "mentioned_people",
    "likes": "likes", "like": "likes", "interests": "likes", "hobbies": "likes", "favourites": "likes",
    "favorites": "likes",
    "dislikes": "dislikes", "dislike": "dislikes", "hates": "dislikes",
    "skills": "known_skills", "skill": "known_skills", "can do": "known_skills", "trades": "known_skills",
    "notes": "notes", "health": "notes", "allergies": "notes", "medical": "notes", "about": "notes",
}
LISTS = {"mentioned_people", "likes", "dislikes", "known_skills", "notes"}
LABELS = {"name": "Your name", "location_estimate": "Location", "work": "Work", "mentioned_people": "People",
          "likes": "Likes", "dislikes": "Doesn't like", "known_skills": "Skills", "notes": "Notes"}

ABOUT_SYSTEM = (
    "You read a note a person wrote about THEMSELVES. Reply with one fact per line, exactly in this "
    "form, or the single word NONE:\n"
    "name: <their name>\nlocation: <where they live>\nwork: <their job>\n"
    "person: <Name> (<relation>)   e.g. Kate (sister), Max (dog)\n"
    "like: <something they like>\ndislike: <something they dislike>\nskill: <something they can do>\n"
    "Only what the note plainly says. No guesses. At most 20 lines."
)

_ABOUT_NAMES = re.compile(r"^(about ?me|about myself|me|myself|my profile|profile|bio|biography|who i am|"
                          r"personal info|personal details|about)$", re.I)


@dataclass
class Proposal:
    field: str
    value: str
    how: str                # "property" | "line" | "model" — where it came from (shown)

    def words(self) -> str:
        return f"{LABELS.get(self.field, self.field)}: {self.value}"


def find_in_vault(vault: Optional[Path]) -> List[Path]:
    """Notes in the vault that look like they're about you (not in Prometheus/ or dot-folders)."""
    if not vault or not Path(vault).is_dir():
        return []
    out = []
    for p in Path(vault).rglob("*.md"):
        rel = p.relative_to(vault).parts
        if rel[0] == "Prometheus" or any(x.startswith(".") for x in rel):
            continue
        if _ABOUT_NAMES.match(p.stem.strip()):
            out.append(p)
    return sorted(out, key=lambda p: (len(p.relative_to(vault).parts), p.stem.lower()))[:5]


def _split(value) -> List[str]:
    if isinstance(value, list):
        items = value
    else:
        items = re.split(r"\s*[,;]\s*|\s+and\s+", str(value or ""))
    return [" ".join(str(i).strip(" -*•\"'").split()) for i in items if str(i).strip(" -*•\"'")]


def _add(out: List[Proposal], field: str, value: str, how: str):
    value = " ".join(str(value).split()).strip(" .")
    if not value or len(value) > 120:
        return
    if any(p.field == field and p.value.lower() == value.lower() for p in out):
        return
    if field not in LISTS and any(p.field == field for p in out):
        return                                       # one name, one place, one job — the first found
    out.append(Proposal(field, value, how))


def proposals(text: str, complete: Optional[Callable[[str, str], str]] = None) -> List[Proposal]:
    """What the file says about them, field by field (nothing saved)."""
    from core.library.obsidian import parse_frontmatter
    out: List[Proposal] = []
    # Step 1
    try:
        props, body = parse_frontmatter(text or "")
    except Exception:
        props, body = {}, text or ""
    for key, value in (props or {}).items():
        field = _KEYS.get(str(key).strip().lower())
        if not field or value in (None, "", []):
            continue
        for v in (_split(value) if field in LISTS else [value if not isinstance(value, list) else ", ".join(
                map(str, value))]):
            _add(out, field, v, "property")
    # Step 2
    rest = []
    for line in (body or "").splitlines():
        m = re.match(r"^\s*(?:[-*•]\s*)?\**([A-Za-z][A-Za-z ]{1,20}?)\**\s*[:=—-]\s*(.+?)\s*$", line)
        field = _KEYS.get(m.group(1).strip().lower()) if m else None
        if field:
            for v in (_split(m.group(2)) if field in LISTS else [m.group(2)]):
                _add(out, field, v, "line")
        elif line.strip():
            rest.append(line.strip())
    # Step 3
    prose = "\n".join(rest).strip()
    if complete is not None and len(prose.split()) >= 5:
        from core.you.notice import parse
        try:
            raw = complete(ABOUT_SYSTEM, prose[:6000])
        except Exception:
            raw = ""
        for claim in parse(raw, prose):
            for v in (_split(claim.value) if claim.field in LISTS and claim.field != "mentioned_people"
                      else [claim.value]):
                _add(out, claim.field, v, "model")      # "hiking, baking sourdough" → two likes
    return out


def apply(memory, chosen: List[Proposal]) -> int:
    """The ticked ones into memory (lists: added once; name/place/work: replaced). Returns how many."""
    u = memory.data.setdefault("user", {})
    n = 0
    for p in chosen:
        if p.field in LISTS:
            items = [x for x in (u.get(p.field) or []) if isinstance(x, str)]
            if p.value.lower() not in (x.lower() for x in items):
                items.append(p.value)
                u[p.field] = items
                n += 1
        elif u.get(p.field) != p.value:
            u[p.field] = p.value
            n += 1
    if n:
        memory.save()
    return n
