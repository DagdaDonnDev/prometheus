"""
Make what goes on the download page: the app, and (separately) your library.

    python tools/make_release.py                    Prometheus-<version>.zip
    python tools/make_release.py --library          + Prometheus-Library-<date>.zip
    python tools/make_release.py --wikipedia        + Prometheus-Wikipedia-<date>.zip
    python tools/make_release.py --vectors          the library zip also carries the meaning search
    python tools/make_release.py --no-runtime       leave the portable Python out
    python tools/make_release.py --out FOLDER       where they go (default app/dist/release)

The app zip holds what's in git (the code, Prometheus.exe, the hand-written guides) plus
the portable Python if this copy has one (app/runtime, made by make_portable.py — then a
Windows computer needs nothing installed). Never in it: your books, chats, notes, memory,
models, map data, voices (character voices are yours alone), logs. On first launch the
setup screen brings in a library zip found beside it and downloads the rest.

Step 1: the version (date + commit)
Step 2: the app zip, under one "Prometheus" folder, with release.json and Start here.txt
Step 3: the library / Wikipedia zips (core/app/packs.py)
Step 4: SHA256SUMS.txt beside them, and the sizes
"""

import hashlib
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
TOP = APP.parent
os.chdir(APP)
sys.path.insert(0, str(APP))

FOLDER = "Prometheus"
# in git, but not for the people downloading it
LEAVE_OUT = ("CLAUDE.md", "app/packaging/android/")
STORED = {".exe", ".dll", ".pyd", ".png", ".jpg", ".gz", ".zip", ".npz", ".ico", ".whl"}

START_HERE = """Prometheus — start here

1. Double-click Prometheus.exe (Windows) or run prometheus.sh (Linux / macOS).
2. The first time, it opens a setup screen:
   - If you downloaded a library zip (Prometheus-Library-….zip), put it beside this
     folder first: the setup screen finds it and brings the books in.
   - Tick what to download — the AI (needed to chat), voice, maps, Wikipedia — and
     press Set up. It needs the internet once; after that Prometheus works offline.
3. Everything stays in this folder. Copy the folder to a USB stick or SD card and it
   runs on another computer as it is.

Windows may say "Windows protected your PC" the first time (the program isn't signed):
press More info, then Run anyway.
"""


def _git(*args) -> str:
    """git's answer, or "" when git isn't installed (GitHub Desktop doesn't add it to PATH)."""
    try:
        done = subprocess.run(["git", *args], cwd=TOP, capture_output=True)
        return done.stdout.decode("utf-8") if done.returncode == 0 else ""
    except OSError:
        return ""


def _repo():
    """The repository through dulwich (in requirements.txt; the updater uses it too)."""
    try:
        from dulwich.repo import Repo
        return Repo(str(TOP))
    except Exception:
        return None


def version() -> dict:
    sha = _git("rev-parse", "HEAD").strip()
    if not sha and _repo() is not None:
        sha = _repo().head().decode("ascii")
    return {"version": time.strftime("%Y.%m.%d") + (f"-{sha[:7]}" if sha else ""), "commit": sha,
            "made": time.strftime("%Y-%m-%d %H:%M")}


def tracked() -> list:
    """Every file git keeps (so nothing local — books, chats, models — can slip in):
    git ls-files, else the same list read with dulwich."""
    listed = _git("ls-files", "-z")
    if listed:
        names = [n for n in listed.split("\0") if n]
    else:
        repo = _repo()
        if repo is None:
            raise SystemExit("[X] make_release needs the git copy of Prometheus (no git, and dulwich "
                             "couldn't read it — pip install dulwich)")
        names = [p.decode("utf-8") for p in repo.open_index()]
    return [n for n in names if not any(n == x or n.startswith(x) for x in LEAVE_OUT)
            and (TOP / n).is_file()]


def make_app_zip(out: Path, info: dict, runtime: bool) -> Path:
    files = [(TOP / n, n) for n in tracked()]
    rt = APP / "runtime"
    if runtime and rt.is_dir():
        files += [(f, f.relative_to(TOP).as_posix()) for f in sorted(rt.rglob("*"))
                  if f.is_file() and "__pycache__" not in f.parts]
        print(f"  with the portable Python ({sum(f.stat().st_size for f, _ in files if 'runtime' in _) / 1e6:,.0f} MB)")
    elif runtime:
        print("  (no app/runtime here — Windows users then need Python; make_portable.py --only python makes it)")
    zip_path = out / f"Prometheus-{info['version']}.zip"
    tmp = zip_path.with_name(zip_path.name + ".part")
    total = sum(f.stat().st_size for f, _ in files) or 1
    done, shown = 0, -1
    with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
        z.writestr(f"{FOLDER}/app/release.json", json.dumps(info, indent=1))
        z.writestr(f"{FOLDER}/Start here.txt", START_HERE)
        for f, name in files:
            how = zipfile.ZIP_STORED if f.suffix.lower() in STORED else zipfile.ZIP_DEFLATED
            info_ = zipfile.ZipInfo.from_file(f, f"{FOLDER}/{name}")
            info_.compress_type = how
            with open(f, "rb") as src, z.open(info_, "w", force_zip64=True) as dst:
                while True:
                    piece = src.read(1 << 20)
                    if not piece:
                        break
                    dst.write(piece)
            done += f.stat().st_size
            pct = int(done * 100 / total)
            if pct != shown and pct % 10 == 0:
                shown = pct
                print(f"  app: {pct}%", flush=True)
    os.replace(tmp, zip_path)
    return zip_path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for piece in iter(lambda: f.read(1 << 20), b""):
            h.update(piece)
    return h.hexdigest()


def main(argv) -> int:
    from core.app import packs
    out = Path(argv[argv.index("--out") + 1]) if "--out" in argv else APP / "dist" / "release"
    out.mkdir(parents=True, exist_ok=True)
    info = version()
    print(f"Prometheus {info['version']} → {out}")
    made = [make_app_zip(out, info, runtime="--no-runtime" not in argv)]
    day = time.strftime("%Y-%m-%d")
    if "--library" in argv:
        lib = packs.make("library", out / f"Prometheus-Library-{day}.zip", APP, vectors="--vectors" in argv,
                         version=info["version"], say=lambda s: print("  " + s, flush=True))
        if lib:
            made.append(lib)
    if "--wikipedia" in argv:
        wiki = packs.make("wikipedia", out / f"Prometheus-Wikipedia-{day}.zip", APP, version=info["version"],
                          say=lambda s: print("  " + s, flush=True))
        if wiki:
            made.append(wiki)
    lines = [f"{sha256(p)}  {p.name}" for p in made]
    (out / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nMade:")
    for p in made:
        print(f"  {p.name}  {p.stat().st_size / 1e9:.2f} GB")
    print("  SHA256SUMS.txt")
    print("\nPut them side by side on the download page (GitHub Releases takes files up to 2 GB each;")
    print("a bigger library or Wikipedia zip needs somewhere else, e.g. Hugging Face or a torrent).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
