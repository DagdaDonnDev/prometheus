"""
The same book more than once (owner: "inventory should show duplicate copies as
'can be deleted'").

The importer already skips a book whose contents match one it has (it keeps the
first by path, A to Z), but the extra file stays on the card. And a whole second
copy of the library often sits in prometheus_setup/knowledge_base (where books
were gathered before being copied in).

    find(kb, setup)   → [Copy(keep, extra, size)]
                        Step 1: group every book by size (no reading yet)
                        Step 2: only same-size files are read, and compared by
                                SHA-256 — the same check the importer uses
                        Step 3: in each group the first path (A to Z) inside the
                                app's library is kept; the others are extras
    delete(copies)    → (files, bytes) removed — only the extras, never the kept one
    python -m core.library.copies [--delete]
No Qt here.
"""

import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BOOKS = {".pdf", ".txt", ".md", ".epub", ".html", ".htm", ".djvu", ".mobi"}
SKIP_PARTS = {"wikipedia", "_images", "study"}


@dataclass
class Copy:
    keep: Path
    extra: Path
    size: int


def _books(folder: Optional[Path]):
    if not folder or not folder.is_dir():
        return
    for f in folder.rglob("*"):
        if f.is_file() and f.suffix.lower() in BOOKS and not (SKIP_PARTS & set(f.parts)) and f.name != "README.md":
            yield f


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def find(kb: Path, setup: Optional[Path] = None) -> List[Copy]:
    # Step 1
    by_size: Dict[int, List[Path]] = {}
    for root in (kb, setup):
        for f in _books(root):
            try:
                by_size.setdefault(f.stat().st_size, []).append(f)
            except OSError:
                continue
    # Step 2
    out: List[Copy] = []
    for size, files in by_size.items():
        if len(files) < 2 or size == 0:
            continue
        by_sha: Dict[str, List[Path]] = {}
        for f in files:
            try:
                by_sha.setdefault(_sha(f), []).append(f)
            except OSError:
                continue
        # Step 3
        for same in by_sha.values():
            if len(same) < 2:
                continue
            inside = sorted((f for f in same if kb in f.parents), key=lambda f: str(f).lower())
            outside = sorted((f for f in same if kb not in f.parents), key=lambda f: str(f).lower())
            keep = (inside or outside)[0]
            out += [Copy(keep, f, size) for f in inside + outside if f != keep]
    return sorted(out, key=lambda c: -c.size)


def delete(copies: List[Copy]) -> Tuple[int, int]:
    files = size = 0
    for c in copies:
        if c.extra == c.keep or not c.keep.exists():
            continue                          # never remove the last copy
        try:
            c.extra.unlink()
            files += 1
            size += c.size
        except OSError as e:
            print(f"  couldn't delete {c.extra}: {e}")
    return files, size


def main():
    from core.app.paths import PROJECT_DIR, setup_dir
    kb, setup = PROJECT_DIR / "knowledge_base", setup_dir() / "knowledge_base"
    copies = find(kb, setup if setup.is_dir() else None)
    if not copies:
        print("No duplicate copies.")
        return 0
    total = sum(c.size for c in copies)
    print(f"{len(copies)} extra cop{'y' if len(copies) == 1 else 'ies'}, {total / 1e9:.2f} GB:")
    for c in copies[:50]:
        print(f"  {c.extra}  (the same as {c.keep.name})")
    if "--delete" in sys.argv:
        files, size = delete(copies)
        print(f"Deleted {files} extra cop{'y' if files == 1 else 'ies'} ({size / 1e9:.2f} GB). "
              "The kept copies are untouched.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
