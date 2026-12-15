"""
What this copy of Prometheus has, what's missing, and the command that gets
each missing part — for Settings › This copy (owner, 2026-12-04: "where do we
see the modules installed and missing?"). Until now that took four command-line
checks (make_portable --check, bootstrap_map --check, ollama_local --status,
setup_voice --check).

No Qt here. scan() is slow-ish (folder sizes, a database count) — call it on a
thread. Each Item may carry a Job: the program and arguments the page runs
(the same tools as the command line, so both stay one way of doing things).

Step 1: the AI — Ollama, the models Settings uses
Step 2: voice — Piper, Whisper
Step 3: Python packages from requirements.txt
Step 4: map — outlines, places + landmarks, heights, close-up, climate
Step 5: library — books not imported yet, the word index, Wikipedia
Step 6: storage — the biggest folders, and whether it fits the card
"""

import importlib.metadata
import importlib.util
import json
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from core.app.paths import PROJECT_DIR

OK, MISSING, OUTSIDE, PARTIAL = "ok", "missing", "outside", "partial"
OPTIONAL = "optional"          # not there, and fine without (owner: close-up paths are optional)
BOOK_TYPES = (".txt", ".md", ".pdf", ".html", ".htm", ".json")


@dataclass
class Job:
    """A command the page runs, from the app folder (python -u <args…>)."""
    label: str                 # the button: "Download", "Bring it in"…
    args: List[str]            # after the Python program
    online: bool = False       # needs an internet connection
    size: str = ""             # "about 150 MB"
    restart: bool = True       # the running app only sees it after a restart
    long: str = ""             # "a few hours" — said before it starts
    confirm: str = ""          # asked first (deleting something), with a named red button


@dataclass
class Item:
    group: str
    name: str
    state: str                 # ok / missing / outside / partial
    detail: str = ""
    job: Optional[Job] = None
    size_bytes: int = 0


@dataclass
class Report:
    items: List[Item] = field(default_factory=list)
    folders: List[tuple] = field(default_factory=list)   # (bytes, name)
    total: int = 0
    card_gb: int = 64
    limit_gib: int = 56

    def missing(self) -> List[Item]:
        return [i for i in self.items if i.state not in (OK, OPTIONAL)]


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def gb(n: int) -> str:
    return f"{n / 2**30:.1f} GB" if n >= 2**30 else f"{n / 2**20:.0f} MB"


def _inside(path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


# ── Step 1 ──────────────────────────────────────────────────────────────────

def ai_items(root: Path) -> List[Item]:
    from core.ai import ollama_local as ol
    items = []
    exe = ol.find_ollama()
    if exe and _inside(exe, root):
        items.append(Item("The AI", "Ollama (runs the models)", OK, "in this folder",
                          size_bytes=_size(root / "ollama") if (root / "ollama").is_dir() else 0))
    elif exe:
        items.append(Item("The AI", "Ollama (runs the models)", OUTSIDE,
                          f"installed on this computer ({exe}), not in this folder — another computer won't have it",
                          Job("Copy into this folder", ["tools/make_portable.py", "--only", "ollama"],
                              size="1–6 GB, with every graphics card's libraries")))
    else:
        name = ol.archive_name()
        items.append(Item("The AI", "Ollama (runs the models)", MISSING,
                          "not here yet — downloaded into this folder (it then goes wherever the folder goes)"
                          if name else "not installed — get it from ollama.com/download, then come back here",
                          Job("Download", ["-m", "core.ai.ollama_local", "--download"], online=True,
                              size=ol.SIZES.get(name, "")) if name else None))
    for name in ol._configured_models():
        here = ol._find_manifest(root / "models", name)
        if here:
            items.append(Item("The AI", name, OK, "in this folder",
                              size_bytes=sum(_blob_size(root / "models", d) for d in ol._digests(here))))
        elif ol._find_manifest(ol.default_store(), name):
            items.append(Item("The AI", name, OUTSIDE, f"in Ollama's own folder ({ol.default_store()})",
                              Job("Bring it in", ["-m", "core.ai.ollama_local", "--move", name],
                                  size="0.5–3 GB")))
        else:
            items.append(Item("The AI", name, MISSING, "not downloaded",
                              Job("Download", ["-m", "core.ai.ollama_local", "--pull", name], online=True,
                                  size="0.5–3 GB")))
    return items


def _blob_size(store: Path, digest: str) -> int:
    p = store / "blobs" / digest.replace(":", "-")
    try:
        return p.stat().st_size
    except OSError:
        return 0


# ── Step 2 ──────────────────────────────────────────────────────────────────

def voice_items(root: Path, whisper_size: str = "tiny") -> List[Item]:
    items = []
    try:
        from core.voice.voice_manager import VoiceManager
        piper = VoiceManager().find_piper()
    except Exception:
        piper = None
    setup = Job("Set up voice", ["tools/setup_voice.py"], online=True, size="about 100 MB")
    if piper and _inside(piper, root):
        items.append(Item("Voice", "Piper (speaking)", OK, "in this folder"))
    elif piper:
        items.append(Item("Voice", "Piper (speaking)", OUTSIDE, f"found at {piper}",
                          Job("Copy into this folder", ["tools/make_portable.py", "--only", "voice"])))
    else:
        items.append(Item("Voice", "Piper (speaking)", MISSING, "replies aren't read aloud", setup))
    voices = sorted(p.stem for p in (root / "voices").rglob("*.onnx")) if (root / "voices").is_dir() else []
    items.append(Item("Voice", "Voices", OK if voices else MISSING,
                      ", ".join(voices[:6]) + ("…" if len(voices) > 6 else "") if voices else "none in voices\\",
                      None if voices else setup))
    model = root / "models" / "whisper" / whisper_size / "model.bin"
    items.append(Item("Voice", f"Whisper '{whisper_size}' (listening)", OK if model.is_file() else MISSING,
                      "in this folder" if model.is_file() else "voice input is off",
                      None if model.is_file() else setup))
    return items


# ── Step 3 ──────────────────────────────────────────────────────────────────

def requirement_names(path: Path) -> List[str]:
    names = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                for mark in "<>=!~[; ":
                    line = line.split(mark, 1)[0]
                names.append(line.strip())
    except OSError:
        pass
    return [n for n in names if n]


def installed(name: str) -> bool:
    try:
        importlib.metadata.version(name)
        return True
    except importlib.metadata.PackageNotFoundError:
        return False


WHAT_FOR = {
    "PySide6-Essentials": "the window itself", "requests": "talking to Ollama", "numpy": "the map and maths",
    "chromadb": "search by meaning (word search still works)",
    "sentence-transformers": "search by meaning (word search still works)",
    "faster-whisper": "voice input", "sounddevice": "voice input",
    "PyMuPDF": "showing PDF pages in the reader, importing PDFs",
    "python-docx": "importing Word documents", "beautifulsoup4": "importing web pages",
    "lxml": "importing web pages", "dulwich": "updating itself (unless git is installed)",
}


def package_items(root: Path) -> List[Item]:
    names = requirement_names(root / "requirements.txt")
    missing = [n for n in names if not installed(n)]
    portable = _inside(sys.prefix, root / "runtime")
    job = None
    if missing:
        job = (Job("Install", ["tools/make_portable.py", "--only", "python"], online=True, size="up to 1 GB")
               if portable else
               Job("Install", ["-m", "pip", "install", *missing], online=True, size="up to 1 GB"))
    items = [Item("Python packages", n, OK if n not in missing else MISSING,
                  WHAT_FOR.get(n, ""), job if n in missing else None) for n in names]
    where = "this folder's own Python" if portable else f"the Python on this computer ({sys.prefix})"
    # Only Windows gets a Python inside the folder (python.org's embeddable
    # build); elsewhere the computer's own Python is the normal way
    own = portable or os.name != "nt"
    items.insert(0, Item("Python packages", "Python " + sys.version.split()[0],
                         OK if own else OUTSIDE, f"running from {where}"
                         + ("" if own else " — another computer may not have it"),
                         None if own else Job("Put Python in this folder",
                                              ["tools/make_portable.py", "--only", "python"], online=True,
                                              size="about 1 GB with the packages")))
    return items


# ── Step 4 ──────────────────────────────────────────────────────────────────

def map_items(root: Path, point=None) -> List[Item]:
    from core.app.map_heights import LAND_TILES
    d = root / "map"
    get = lambda part, size, **kw: Job("Download", ["tools/bootstrap_map.py", "--only", part], online=True,
                                       size=size, **kw)
    items = []
    fine = (d / "vector" / "ne_10m_land.geojson").exists()
    items.append(Item("Map", "Coastlines, rivers, borders", OK if fine else PARTIAL,
                      "fine detail" if fine else "the built-in rough copy only",
                      None if fine else get("world", "about 150 MB")))
    places = d / "locations.db"
    if places.exists():
        towns = landmarks = 0
        try:
            db = sqlite3.connect(f"file:{places}?mode=ro", uri=True)
            towns = db.execute("SELECT COUNT(*) FROM locations WHERE feature LIKE 'PPL%'").fetchone()[0]
            landmarks = db.execute("SELECT COUNT(*) FROM locations WHERE feature IN "
                                   "('SPNG','SPNS','SPNT','WLL','WLLS','WTRH','FLLS','OAS','GYSR','PK','PKS',"
                                   "'MT','MTS','VLC','PASS','GLCR','GRGE','CNYN','CAVE','SINK')").fetchone()[0]
            db.close()
        except sqlite3.Error:
            pass
        items.append(Item("Map", "Towns and places", OK, f"{towns:,} towns", size_bytes=_size(places)))
        english = (d / "geonames" / "english_names.tsv.gz").exists()
        items.append(Item("Map", "English place names", OK if english else PARTIAL,
                          "the names people use in English — the Paps, not An Da Chich Anann" if english else
                          "many hills and mountains show their local name until these are fetched "
                          "(An Da Chich Anann for the Paps); the local name stays searchable",
                          None if english else get("places", "205 MB download, a few MB kept")))
        items.append(Item("Map", "Natural landmarks", OK if landmarks else MISSING,
                          f"{landmarks:,} springs, wells, peaks, passes, caves…" if landmarks else
                          "springs, wells, peaks, passes, caves — none yet",
                          None if landmarks else get("places", "about 150 MB")))
    else:
        items.append(Item("Map", "Towns and places", MISSING, "only big towns from the outlines",
                          get("places", "about 200 MB")))
        items.append(Item("Map", "Natural landmarks", MISSING, "come with the places",
                          get("places", "about 200 MB")))
    heights = d / "heights.sqlite"
    level = 0
    if heights.exists():
        try:
            db = sqlite3.connect(f"file:{heights}?mode=ro", uri=True)
            done = [z for z, n in db.execute("SELECT z, COUNT(*) FROM tiles GROUP BY z")
                    if n >= 0.9 * min(4 ** z, LAND_TILES.get(z, 4 ** z * 0.35))]
            db.close()
            level = max(done, default=0)
        except sqlite3.Error:
            pass
    items.append(Item("Map", "Hills and mountains (heights)", OK if level >= 8 else PARTIAL if level else MISSING,
                      f"world to level {level} of 8" if level else "the map is flat without them",
                      None if level >= 8 else get("heights", "about 1.3 GB for level 8",
                                                  long="an hour or so"),
                      size_bytes=_size(heights) if heights.exists() else 0))
    local = d / "local.sqlite"
    if local.exists():
        items.append(Item("Map", "Close-up paths and streams (your area)", OK, "OpenStreetMap detail",
                          size_bytes=_size(local)))
    elif point:
        items.append(Item("Map", "Close-up paths and streams (your area)", OPTIONAL,
                          "roads, tracks, streams and woods within 40 km of where you are",
                          Job("Download", ["tools/bootstrap_map.py", "--only", "local",
                                           "--area", f"{point[0]:.4f},{point[1]:.4f}"],
                              online=True, size="about 100–300 MB")))
    else:
        items.append(Item("Map", "Close-up paths and streams (your area)", OPTIONAL,
                          "first mark where you are: Map, tap your spot, This is where I am"))
    climate = d / "climate.sqlite"
    items.append(Item("Map", "Climate (normal weather by month)", OK if climate.exists() else PARTIAL,
                      "fine detail" if climate.exists() else "the built-in 1° copy",
                      None if climate.exists() else get("climate", "about 60 MB")))
    return items


# ── Step 5 ──────────────────────────────────────────────────────────────────

def new_books(root: Path) -> List[Path]:
    """Files in knowledge_base/<section>/ the importer hasn't read (same test it uses)."""
    import hashlib
    try:
        done = set(json.loads((root / "memory" / "processed_sources.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        done = set()
    kb = root / "knowledge_base"
    found = []
    if not kb.is_dir():
        return found
    cwd = Path.cwd()
    for section in sorted(kb.iterdir()):
        if not section.is_dir() or section.name.startswith((".", "_")) or section.name == "wikipedia":
            continue
        for f in section.rglob("*"):
            if f.suffix.lower() not in BOOK_TYPES or f.name == "README.md" or "_images" in f.parts \
                    or not f.is_file():
                continue
            # the importer runs from the app folder, so its keys use that relative path
            try:
                rel = f.relative_to(root) if root.resolve() == cwd.resolve() else f
            except ValueError:
                rel = f
            key = hashlib.md5(f"{rel}{f.stat().st_mtime}".encode()).hexdigest()
            if key not in done:
                found.append(f)
    return found


def library_items(root: Path) -> List[Item]:
    items = []
    kb = root / "knowledge_base"
    books = [f for f in kb.rglob("*") if f.suffix.lower() in (".pdf", ".txt", ".md", ".epub")
             and "wikipedia" not in f.parts and "_images" not in f.parts and f.name != "README.md"] \
        if kb.is_dir() else []
    fresh = new_books(root)
    # Books the importer found no text in (scanned pages) — recorded, not "not imported"
    unreadable = []
    try:
        done = json.loads((root / "memory" / "processed_sources.json").read_text(encoding="utf-8"))
        unreadable = [Path(e["file"]).name for e in done.values() if e.get("unreadable")]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    items.append(Item("Library", "Books and guides", OK if not fresh else PARTIAL,
                      f"{len(books):,} files" + (f" — {len(fresh)} not imported yet: "
                                                  + ", ".join(f.name for f in fresh[:3])
                                                  + ("…" if len(fresh) > 3 else "") if fresh else ""),
                      Job("Import them", ["tools/ingest.py"], long="a minute per few books")
                      if fresh else None))
    if unreadable:
        # Text recognition (core/library/ocr) reads them — installed with the Python packages
        from core.library import ocr
        can = ocr.available()
        items.append(Item("Library", "Scanned books (no text to search)", OPTIONAL,
                          f"{len(unreadable)}: " + ", ".join(unreadable[:3]) + ("…" if len(unreadable) > 3 else "")
                          + " — pictures of pages with no text in them. "
                          + ("Text recognition can read them (about a second or two a page)." if can else
                             "Install text recognition (rapidocr, in Python packages above) to read them; "
                             "until then they open in the reader but can't be searched or quoted."),
                          Job("Read them", ["tools/ingest.py", "--ocr"], long="a second or two a page")
                          if can else None))
    # The same book twice (core/library/copies): extra copies can go
    try:
        from core.app.paths import setup_dir
        from core.library import copies
        setup_kb = setup_dir(root) / "knowledge_base"
        twins = copies.find(kb, setup_kb if setup_kb.is_dir() else None)
    except Exception:
        twins = []
    if twins:
        extra = sum(c.size for c in twins)
        names = ", ".join(c.extra.name for c in twins[:3]) + ("…" if len(twins) > 3 else "")
        items.append(Item("Library", "Duplicate copies — can be deleted", OPTIONAL,
                          f"{len(twins)} extra cop{'y' if len(twins) == 1 else 'ies'}, {gb(extra)}: {names}. "
                          "The same book is kept once; only the extras go.",
                          Job("Delete the extra copies", ["-m", "core.library.copies", "--delete"], restart=False,
                              confirm=f"Delete {len(twins)} extra cop{'y' if len(twins) == 1 else 'ies'} "
                                      f"({gb(extra)})? One copy of each book is kept."),
                          size_bytes=extra))
    # A library or Wikipedia zip beside this copy (core/app/packs: made by make_release.py)
    from core.app import packs
    for pack in packs.find(root):
        if packs.brought_in(root, pack):
            continue
        items.append(Item("Library", pack.words(), MISSING if pack.kind == "library" else OPTIONAL,
                          f"beside this copy: {pack.path}",
                          Job("Bring it in", ["-m", "core.app.packs", "--import", str(pack.path)],
                              size=gb(pack.size), long="a few minutes per few GB"),
                          size_bytes=pack.size))
    from core.library.library_index import LibraryIndex
    index = LibraryIndex(root / "memory" / "library_search.sqlite")
    chunks = root / "memory" / "chunks_fallback.json"
    is_fresh = index.fresh(chunks) if chunks.exists() else index.ready()
    index.close()
    items.append(Item("Library", "Word search index", OK if is_fresh else MISSING,
                      "up to date" if is_fresh else "searches are slower until it's built",
                      None if is_fresh else Job("Build it", ["tools/ingest.py", "--library-index"])))
    simple = kb / "wikipedia"
    simple_n = sum(1 for _ in simple.glob("*.txt")) if simple.is_dir() else 0
    full = kb / "wikipedia_full.sqlite"
    if full.exists():
        items.append(Item("Library", "Wikipedia (top articles)", OK, gb(_size(full)), size_bytes=_size(full)))
    items.append(Item("Library", "Simple English Wikipedia", OK if simple_n else MISSING,
                      f"{simple_n:,} articles" if simple_n else "not downloaded",
                      None if simple_n else Job("Download", ["tools/ingest.py", "--download-wikipedia",
                                                            "--extract-only"], online=True,
                                                size="about 300 MB", long="10–20 minutes")))
    if not full.exists():
        items.append(Item("Library", "Wikipedia (top million articles)", OPTIONAL,
                          "the full English Wikipedia's best million articles",
                          Job("Download and build", ["tools/ingest.py", "--download-wikipedia-full",
                                                     "--top", "1000000"], online=True,
                              size="27 GB download, about 15 GB kept", long="several hours")))
    return items


# ── Step 6 ──────────────────────────────────────────────────────────────────

def storage(root: Path, report: Report):
    from core.app.config import CONFIG_PATH  # noqa: F401  (the app folder is set up)
    report.folders = sorted(((_size(p), p.name) for p in root.iterdir()), reverse=True)
    report.total = sum(n for n, _ in report.folders)
    try:
        report.card_gb = int(json.loads((root / "map" / "map_settings.json").read_text()).get("card_gb") or 64)
    except (OSError, ValueError):
        report.card_gb = 64
    report.limit_gib = {16: 14, 32: 28, 64: 56, 128: 113, 256: 227}.get(report.card_gb, int(report.card_gb * 0.88))


# ── Step 7 ──────────────────────────────────────────────────────────────────

def check_items(root: Path) -> List[Item]:
    """
    The answer test (tools/bench.py): real questions through the real models.
    Quick (~20) or all (~100); each run is compared with the one before.
    """
    logs = root / "logs"
    runs = sorted(logs.glob("bench_*.json")) if logs.is_dir() else []
    reports = sorted(logs.glob("bench_*.md")) if logs.is_dir() else []
    last = ""
    if runs:
        try:
            data = json.loads(runs[-1].read_text(encoding="utf-8"))
            rows = data.get("rows", [])
            ok = sum(1 for r in rows if not r.get("problems"))
            when = runs[-1].stem.replace("bench_", "").replace("_", " ")[:16]
            last = f"last run {when}: {ok} of {len(rows)} passed"
        except (OSError, ValueError):
            last = ""
    elif reports:
        last = "last run " + reports[-1].stem.replace("bench_", "").replace("_", " ")
    what = " — asks real questions with the real models, checks the risky answers' figures against the " \
           "books, and compares with the run before"
    return [Item("Check", "Test answers on this computer (quick)", OK if reports else MISSING,
                 (last or "not run yet") + what,
                 Job("Run the quick test", ["tools/bench.py", "--quick"], restart=False, long="a few minutes")),
            Item("Check", "Test answers on this computer (all ~100)", OPTIONAL,
                 "every section's everyday questions, plus ones nothing can answer (it must say so)",
                 Job("Run the full test", ["tools/bench.py"], restart=False,
                     long="about an hour on a graphics card, several on a processor"))]


def scan(root: Path = PROJECT_DIR, point=None, whisper_size: str = "tiny", sizes: bool = True) -> Report:
    """Everything, in page order. point = (lat, lon) of where they are, if set."""
    root = Path(root)
    report = Report()
    for part in (lambda: ai_items(root), lambda: voice_items(root, whisper_size), lambda: package_items(root),
                 lambda: map_items(root, point), lambda: library_items(root), lambda: check_items(root)):
        try:
            report.items += part()
        except Exception as e:                   # one broken check doesn't hide the rest
            report.items.append(Item("Problems", "A check failed", PARTIAL, str(e)[:200]))
    if sizes:
        storage(root, report)
    return report
