"""
The Library's Trash (no Qt — the mind map in ui/panels/library_map.py drags
things into it).

What goes in, and what that means:
  a book            hidden at once from searches, answers, pictures and the
                    mind map; the file stays where it is until the Trash is
                    emptied, so Restore is instant
  a book folder     every book in it, the same way
  a note            (Obsidian) moved into the vault's own `.trash` folder —
                    the one Obsidian itself uses — so it's out of the
                    library and out of Obsidian's file list
  a notes folder    the same, the whole folder

Not chapters or headings (they're part of their book or note), sections,
Wikipedia or personal documents: `can_trash` says why.

Emptying deletes for good: the books' files and page pictures, and the notes
this Trash moved into `.trash` (nothing else in there). The books' passages
then leave the index on the next `tools/ingest.py --tidy` (the window runs
it); until then they stay hidden.

memory/library_trash.json:
  {"items": [{id, node, kind, label, when, books: [[folder, source]…],
              moved: [[original path, path in .trash]…]}],
   "gone":  [[folder, source]…]}     ← emptied books, hidden until tidied
"""

import json
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from core.app.paths import PROJECT_DIR

TRASH_PATH = PROJECT_DIR / "memory" / "library_trash.json"
KB = PROJECT_DIR / "knowledge_base"
VAULT_TRASH = ".trash"                 # Obsidian's own trash folder name
MAX_GONE = 5000

_lock = threading.RLock()
_hidden_cache: Dict[str, object] = {"path": "", "mtime": None, "books": frozenset()}


# ── What the searches skip ──────────────────────────────────────────────────

def hidden_books(path: Path = None) -> frozenset:
    """{(folder, source)} of every book in the Trash (or emptied, not yet tidied).
    Cheap to call on every search: re-read only when the file changes."""
    path = Path(path or TRASH_PATH)
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return frozenset()
    if _hidden_cache["path"] == str(path) and _hidden_cache["mtime"] == mtime:
        return _hidden_cache["books"]
    data = _read(path)
    books = {tuple(b) for item in data["items"] for b in item.get("books", [])}
    books |= {tuple(b) for b in data["gone"]}
    _hidden_cache.update(path=str(path), mtime=mtime, books=frozenset(books))
    return _hidden_cache["books"]


def drop_hidden(results: List[Dict], path: Path = None) -> List[Dict]:
    """Search results without the passages of books in the Trash."""
    hidden = hidden_books(path)
    if not hidden or not results:
        return results
    return [r for r in results if (r.get("domain"), r.get("source")) not in hidden]


def _read(path: Path) -> Dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"items": list(data.get("items") or []), "gone": list(data.get("gone") or [])}


# ── What can go in ──────────────────────────────────────────────────────────

def can_trash(node, vault: Optional[Path] = None) -> str:
    """"" when this card can go in the Trash, else why not (plain words)."""
    kind, nid = node.kind, node.id
    if kind == "book" and node.data.get("source"):
        return ""
    if kind == "folder" and nid.startswith("f:"):
        return ""
    if kind in ("chapter", "heading"):
        return "Chapters and headings are part of their book or note — drag the whole book or note instead."
    if kind == "note" and nid.startswith("d:"):
        return "Personal documents are removed in Library › Personal documents."
    if (kind == "note" and nid.startswith("n:")) or (kind == "folder" and nid.startswith("nf:")):
        if vault is None:
            return "Your Obsidian vault isn't set (Settings › Obsidian)."
        target = _note_path(node, vault)
        if target is None:
            return "That's a group of notes by letter, not a folder — drag the notes themselves."
        return ""
    if kind == "folder":
        return "That's a group by letter, not a folder — drag what's in it instead."
    return {"root": "That's the whole library.",
            "section": "Sections show what each part of the app reads — drag books or folders instead.",
            "notes": "That's all your notes — drag notes or folders instead.",
            "docs": "Personal documents are removed in Library › Personal documents.",
            "wiki": "Wikipedia is removed in Settings › This copy.",
            }.get(kind, "That can't go in the Trash.")


def _note_path(node, vault: Path) -> Optional[Path]:
    """The file or folder in the vault a notes card stands for."""
    if node.id.startswith("n:"):
        p = Path(node.data.get("path") or node.id[2:])
    else:
        rel = node.id[3:]
        p = Path(vault) / rel
        if not p.is_dir():
            return None                       # "nf:x/0" — a letter group, not a folder
    try:
        rel = p.resolve().relative_to(Path(vault).resolve())
    except ValueError:
        return None
    if VAULT_TRASH in rel.parts or not p.exists():
        return None                           # already in Obsidian's trash, or gone
    return p.resolve()


def _free(path: Path) -> Path:
    """path, or "name (2).md", "name (3).md"… if something's there already."""
    if not path.exists():
        return path
    for i in range(2, 1000):
        other = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not other.exists():
            return other
    return path.with_name(f"{path.stem} ({int(time.time())}){path.suffix}")


# ── The Trash itself ────────────────────────────────────────────────────────

class Trash:
    def __init__(self, path: Path = None, kb: Path = None):
        self.path = Path(path or TRASH_PATH)
        self.kb = Path(kb or KB)

    def _save(self, data: Dict):
        """Written to a side file, then swapped in (never half a file)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".saving")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def items(self) -> List[Dict]:
        """What's in the Trash, newest first."""
        return list(reversed(_read(self.path)["items"]))

    def count(self) -> int:
        return len(_read(self.path)["items"])

    def put(self, node, vault: Optional[Path] = None) -> Dict:
        """
        Into the Trash. Raises ValueError (with why) when it can't go in.
        Step 1: books → listed (hidden at once); notes → moved to <vault>/.trash
        Step 2: one entry, so Restore puts it all back together
        """
        why = can_trash(node, vault)
        if why:
            raise ValueError(why)
        item = {"id": f"t{time.time_ns()}", "node": node.id, "kind": node.kind, "label": node.label,
                "when": datetime.now().isoformat(timespec="seconds"), "books": [], "moved": []}
        with _lock:
            # Step 1
            if node.id.startswith(("b:", "f:")):
                if node.kind == "book":
                    item["books"] = [[node.data["folder"], node.data["source"]]]
                else:
                    item["books"] = [[c.data["folder"], c.data["source"]] for c in node.walk()
                                     if c.kind == "book" and c.data.get("source")]
                item["kind"] = "book" if node.kind == "book" else "folder"
            else:
                src = _note_path(node, vault)
                rel = src.relative_to(Path(vault).resolve())
                dst = _free(Path(vault).resolve() / VAULT_TRASH / rel)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                item["moved"] = [[str(src), str(dst)]]
                item["kind"] = "note" if node.kind == "note" else "notes folder"
            # Step 2
            data = _read(self.path)
            data["items"].append(item)
            self._save(data)
        return item

    def restore(self, item_id: str) -> str:
        """Back where it was. Returns where it went back to, in words ("" if not found)."""
        with _lock:
            data = _read(self.path)
            item = next((i for i in data["items"] if i["id"] == item_id), None)
            if item is None:
                return ""
            renamed = []
            for original, now in item.get("moved", []):
                src, dst = Path(now), _free(Path(original))
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
                    if dst.name != Path(original).name:
                        renamed.append(dst.name)
            data["items"] = [i for i in data["items"] if i["id"] != item_id]
            self._save(data)
        # (a note made since with the same name keeps its name; this one gets "(2)")
        return item["label"] + (f" (as {', '.join(renamed)})" if renamed else "")

    def empty(self) -> Tuple[int, int]:
        """
        Delete for good. Returns (books deleted, notes deleted).
        Step 1: each book's file and its page pictures (knowledge_base/<folder>/_images)
        Step 2: each note or folder this Trash moved into the vault's .trash
        Step 3: emptied books stay hidden ("gone") until ingest --tidy drops
                their passages from the index
        """
        from core.library.search_all import book_file, _files
        with _lock:
            data = _read(self.path)
            books = notes = 0
            for item in data["items"]:
                # Step 1
                for folder, source in item.get("books", []):
                    _files.pop(folder, None)            # its file list may be stale
                    f = book_file(folder, source, self.kb)
                    if f is not None and f.exists():
                        try:
                            f.unlink()
                            books += 1
                        except OSError:
                            continue
                    for pic in (self.kb / folder / "_images").glob(f"{source}_p*.jpg"):
                        try:
                            pic.unlink()
                        except OSError:
                            pass
                    data["gone"].append([folder, source])
                # Step 2
                for _, now in item.get("moved", []):
                    p = Path(now)
                    try:
                        if p.is_dir():
                            notes += sum(1 for _ in p.rglob("*.md"))
                            shutil.rmtree(p)
                        elif p.exists():
                            p.unlink()
                            notes += 1
                    except OSError:
                        pass
            # Step 3
            data["items"] = []
            data["gone"] = data["gone"][-MAX_GONE:]
            self._save(data)
        return books, notes

    def tidied(self, still_there: Set[tuple]):
        """After ingest --tidy: forget emptied books no longer in the index."""
        with _lock:
            data = _read(self.path)
            data["gone"] = [g for g in data["gone"] if tuple(g) in still_there]
            self._save(data)


def describe(item: Dict) -> str:
    """"Book · 3 Dec 14:05" — what it is and when it went in."""
    try:
        when = datetime.fromisoformat(item["when"]).strftime("%d %b %H:%M").lstrip("0")
    except (KeyError, ValueError):
        when = ""
    kind = {"book": "Book", "folder": f"Folder of {len(item.get('books', []))} books",
            "note": "Note", "notes folder": "Notes folder"}.get(item.get("kind"), "")
    return " · ".join(b for b in (kind, when) if b)
