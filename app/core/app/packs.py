"""
Packs: a library (or Wikipedia) zipped up to go beside a Prometheus download, and brought
in on another computer without reading every book again.

A pack is a zip with prometheus_pack.json at its top:
  {"kind": "library" | "wikipedia", "made": "2026-12-15", "files": n, "books": n,
   "bytes": n, "has_index": true, "has_vectors": false, "from": "<version>"}
and the same paths as the app folder (knowledge_base/…, memory/…).

  make(kind, out_zip, root)   tools/make_release.py --library / --wikipedia
  find(root)                  zips beside the app (and a folder or two up) with that file
  bring_in(zip, root)         the first-launch setup screen (python -m core.app.packs --import ZIP)

Bringing a library in:
  - this copy has no library of its own yet → everything: the books, their page pictures,
    the passages and the word search the other computer already made. The importer's note of
    which file it read (memory/processed_sources.json) is keyed by path + the file's time,
    and a zip doesn't keep exact times — so each entry is re-keyed from the file as it lands,
    and the word search is told the passages it was built from are these. Ready in minutes,
    not the hours of reading every PDF again.
  - this copy already has books → only books it hasn't got, then the importer reads those.
Standard library only (no Qt): it runs as its own process with percent lines.
"""

import hashlib
import json
import os
import shutil
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

PACK_FILE = "prometheus_pack.json"
KINDS = ("library", "wikipedia")
STORED = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".zip", ".gz", ".bz2", ".zst", ".epub", ".mp3", ".npy"}
WIKI_FILES = ("wikipedia_full.sqlite", "wikipedia_search.sqlite")
LIBRARY_MEMORY = ("chunks_fallback.json", "processed_sources.json", "library_search.sqlite")
DONE_FILE = Path("memory/packs.json")             # which packs this copy has brought in


@dataclass
class Pack:
    path: Path
    kind: str
    info: Dict = field(default_factory=dict)

    @property
    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    def words(self) -> str:
        what = {"library": "Library", "wikipedia": "Wikipedia"}.get(self.kind, self.kind)
        books = self.info.get("books")
        made = self.info.get("made", "")
        return (f"{what} — {self.path.name}" + (f", {books:,} books" if books else "")
                + (f", made {made}" if made else ""))


def _say(line: str):
    print(line, flush=True)


# ── Making one ───────────────────────────────────────────────────────────────────────

def _library_files(root: Path, vectors: bool) -> List[Path]:
    kb = root / "knowledge_base"
    files = []
    if kb.is_dir():
        for f in sorted(kb.rglob("*")):
            rel = f.relative_to(root)
            if not f.is_file() or rel.parts[1] == "wikipedia" or f.name in WIKI_FILES \
                    or f.name.startswith(".") or f.suffix in (".part", ".building", ".next"):
                continue
            files.append(f)
    for name in LIBRARY_MEMORY:
        if (root / "memory" / name).is_file():
            files.append(root / "memory" / name)
    if vectors and (root / "memory" / "chroma_db").is_dir():
        files += [f for f in sorted((root / "memory" / "chroma_db").rglob("*")) if f.is_file()]
    return files


def _wikipedia_files(root: Path) -> List[Path]:
    kb = root / "knowledge_base"
    files = [f for f in sorted((kb / "wikipedia").rglob("*")) if f.is_file()] if (kb / "wikipedia").is_dir() else []
    files += [kb / n for n in WIKI_FILES if (kb / n).is_file()]
    return files


def make(kind: str, out_zip: Path, root: Path, vectors: bool = False, version: str = "",
         say: Callable[[str], None] = _say) -> Optional[Path]:
    """
    Step 1: the files (library: books, page pictures, titles, the passages + word search;
            wikipedia: the articles and their search)
    Step 2: zip them (pictures and PDFs stored as they are — they don't squeeze — the
            rest squeezed), percent lines as it goes
    Step 3: prometheus_pack.json first in the zip, so finding a pack reads only that
    None when there's nothing to pack.
    """
    root = Path(root)
    files = _library_files(root, vectors) if kind == "library" else _wikipedia_files(root)
    books = [f for f in files if "knowledge_base" in f.parts and "_images" not in f.parts
             and f.suffix.lower() in (".pdf", ".txt", ".md", ".epub", ".html", ".htm")]
    if not files or (kind == "library" and not books):
        say(f"[X] Nothing to pack for {kind}")
        return None
    total = sum(f.stat().st_size for f in files)
    info = {"kind": kind, "made": time.strftime("%Y-%m-%d"), "files": len(files), "books": len(books),
            "bytes": total, "from": version,
            "has_index": (root / "memory" / "library_search.sqlite") in files,
            "has_vectors": any("chroma_db" in f.parts for f in files)}
    out_zip = Path(out_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_zip.with_name(out_zip.name + ".part")
    done, shown = 0, -1
    with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
        z.writestr(PACK_FILE, json.dumps(info, indent=1))
        for f in files:
            how = zipfile.ZIP_STORED if f.suffix.lower() in STORED or f.suffix == ".sqlite" \
                else zipfile.ZIP_DEFLATED
            z.write(f, f.relative_to(root).as_posix(), compress_type=how, compresslevel=6)
            done += f.stat().st_size
            pct = int(done * 100 / total) if total else 100
            if pct != shown:
                shown = pct
                say(f"Packing the {kind}: {pct}%")
    os.replace(tmp, out_zip)
    say(f"[OK] {out_zip.name}: {len(books):,} books, {len(files):,} files, {out_zip.stat().st_size / 1e9:.2f} GB")
    return out_zip


# ── Finding them ─────────────────────────────────────────────────────────────────────

def read_info(path: Path) -> Optional[Dict]:
    try:
        with zipfile.ZipFile(path) as z:
            info = json.loads(z.read(PACK_FILE).decode("utf-8"))
        return info if info.get("kind") in KINDS else None
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None


def places(root: Path) -> List[Path]:
    """Where a pack beside the download would be: the app folder, the folder the app
    folder is in (the unzipped download), and the one above that (both zips side by side)."""
    root = Path(root).resolve()
    out = []
    for p in (root, root.parent, root.parent.parent):
        if p not in out:
            out.append(p)
    return out


def find(root: Path) -> List[Pack]:
    found = []
    for folder in places(root):
        try:
            zips = sorted(folder.glob("*.zip"))
        except OSError:
            continue
        for z in zips:
            info = read_info(z)
            if info and all(p.path != z for p in found):
                found.append(Pack(z, info["kind"], info))
    return found


def _done(root: Path) -> Dict:
    try:
        return json.loads((Path(root) / DONE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stamp(pack: Pack) -> str:
    return f"{pack.path.name}:{pack.size}"


def brought_in(root: Path, pack: Pack) -> bool:
    return stamp(pack) in _done(root)


def waiting(root: Path) -> List[Pack]:
    """Packs beside the app this copy hasn't brought in yet."""
    return [p for p in find(root) if not brought_in(root, p)]


# ── Bringing one in ──────────────────────────────────────────────────────────────────

def _has_library(root: Path) -> bool:
    """Has this copy read any books of its own? (the hand-written guides don't count)"""
    try:
        done = json.loads((root / "memory" / "processed_sources.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(not str(e.get("file", "")).lower().endswith(".md") for e in done.values())


def _rekey(processed: Dict, root: Path) -> Dict:
    """
    The importer's key is md5(path + the file's modified time). A zip keeps times only
    to two seconds, so every entry is keyed again from the file as it now is — else the
    importer would think every book is new and read them all again.
    """
    fresh = {}
    for entry in processed.values():
        rel = Path(str(entry.get("file", "")).replace("\\", "/"))
        f = root / rel
        if not f.is_file():
            continue
        entry["file"] = str(rel)
        fresh[hashlib.md5(f"{rel}{f.stat().st_mtime}".encode()).hexdigest()] = entry
    return fresh


def _extract(z: zipfile.ZipFile, names: List[str], root: Path, what: str, say, skip_same: bool = True) -> int:
    """Write each entry under root (never outside it); same size already there → skipped."""
    total = sum(z.getinfo(n).file_size for n in names) or 1
    done, shown, wrote = 0, -1, 0
    base = root.resolve()
    for n in names:
        info = z.getinfo(n)
        target = (root / n).resolve()
        if base not in target.parents:                       # a name like ../../x: never
            continue
        if skip_same and target.is_file() and target.stat().st_size == info.file_size:
            done += info.file_size
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".unpacking")
        with z.open(info) as src, open(tmp, "wb") as out:
            shutil.copyfileobj(src, out, 1 << 20)
        os.replace(tmp, target)
        wrote += 1
        done += info.file_size
        pct = int(done * 100 / total)
        if pct != shown:
            shown = pct
            say(f"{what}: {pct}%")
    return wrote


def _swap_memory(z: zipfile.ZipFile, name: str, root: Path) -> Path:
    """A memory/ file from the pack, swapped in (Windows may have it open → .next)."""
    from core.app import swap
    target = root / "memory" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".unpacking")
    with z.open(f"memory/{name}") as src, open(tmp, "wb") as out:
        shutil.copyfileobj(src, out, 1 << 20)
    swap.swap_in(tmp, target)
    return target


def bring_in(path: Path, root: Path, say: Callable[[str], None] = _say) -> bool:
    """Step by step in the docstring at the top. True when it's in."""
    root = Path(root)
    path = Path(path)
    info = read_info(path)
    if not info:
        say(f"[X] {path.name} isn't a Prometheus library or Wikipedia zip")
        return False
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n != PACK_FILE and not n.endswith("/")]
        books = [n for n in names if n.startswith("knowledge_base/")]
        memory = [n[len("memory/"):] for n in names if n.startswith("memory/")]
        if info["kind"] == "wikipedia":
            _extract(z, books, root, "Bringing in Wikipedia", say)
        elif not _has_library(root) and "processed_sources.json" in memory:
            # Step A: everything — the books and what the other computer made from them
            _extract(z, books, root, "Bringing in the library", say)
            vectors = [n for n in names if n.startswith("memory/chroma_db/")]
            if vectors:
                _extract(z, vectors, root, "Bringing in the meaning search", say, skip_same=False)
            processed = json.loads(z.read("memory/processed_sources.json").decode("utf-8"))
            mine = root / "memory" / "processed_sources.json"
            try:
                processed.update(json.loads(mine.read_text(encoding="utf-8")))   # (guides it read here)
            except (OSError, ValueError):
                pass
            mine.parent.mkdir(parents=True, exist_ok=True)
            tmp = mine.with_name(mine.name + ".unpacking")
            tmp.write_text(json.dumps(_rekey(processed, root), ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, mine)
            if "chunks_fallback.json" in memory:
                chunks = _swap_memory(z, "chunks_fallback.json", root)
                if "library_search.sqlite" in memory:
                    _index_for(z, root, chunks)
            say("[OK] Library brought in — its books, pictures and search, nothing read again")
        else:
            # Step B: this copy has its own books — add the ones it hasn't got, then read them
            fresh = [n for n in books if not (root / n).exists()]
            _extract(z, fresh, root, "Adding the books this copy hasn't got", say)
            say(f"{len(fresh):,} new files — reading them into the library (a minute per few books)…")
            if not _run_importer(root, say):
                return False
    record = _done(root)
    record[f"{path.name}:{path.stat().st_size}"] = {"kind": info["kind"], "on": time.strftime("%Y-%m-%d %H:%M")}
    (root / DONE_FILE).parent.mkdir(parents=True, exist_ok=True)
    (root / DONE_FILE).write_text(json.dumps(record, indent=1), encoding="utf-8")
    return True


def _index_for(z: zipfile.ZipFile, root: Path, chunks: Path):
    """The pack's word search, told it matches the passages as they landed here."""
    import sqlite3
    from core.app import swap
    from core.library.library_index import source_signature
    target = root / "memory" / "library_search.sqlite"
    tmp = target.with_name(target.name + ".unpacking")
    with z.open("memory/library_search.sqlite") as src, open(tmp, "wb") as out:
        shutil.copyfileobj(src, out, 1 << 20)
    db = sqlite3.connect(str(tmp))
    try:
        db.execute("UPDATE meta SET value=? WHERE key='signature'", (source_signature(chunks),))
        db.commit()
    finally:
        db.close()
    swap.swap_in(tmp, target)


def _run_importer(root: Path, say) -> bool:
    import subprocess
    from core.app import quiet
    proc = subprocess.Popen([sys.executable, "-u", "tools/ingest.py"], cwd=str(root), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                            **quiet.tool())
    for line in proc.stdout:
        if line.strip():
            say(line.rstrip()[:200])
    return proc.wait() == 0


def main(argv: List[str]) -> int:
    """
    python -m core.app.packs --find                 packs beside this copy
    python -m core.app.packs --import ZIP           bring one in
    python -m core.app.packs --make library|wikipedia OUT.zip [--vectors]
    """
    from core.app.paths import PROJECT_DIR
    if argv[:1] == ["--find"]:
        for p in find(PROJECT_DIR):
            print(("(already in) " if brought_in(PROJECT_DIR, p) else "") + p.words())
        return 0
    if argv[:1] == ["--import"] and len(argv) > 1:
        return 0 if bring_in(Path(argv[1]), PROJECT_DIR) else 1
    if argv[:1] == ["--make"] and len(argv) > 2 and argv[1] in KINDS:
        return 0 if make(argv[1], Path(argv[2]), PROJECT_DIR, vectors="--vectors" in argv) else 1
    print(main.__doc__)
    return 1


if __name__ == "__main__":
    from core.app.paths import PROJECT_DIR as _here
    os.chdir(_here)
    sys.path.insert(0, str(_here))
    sys.exit(main(sys.argv[1:]))
