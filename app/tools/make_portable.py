"""
Make the prometheus folder self-contained — copy it to another computer
(same kind: Windows → Windows) and it runs, with nothing to install.

    python tools/make_portable.py            gather everything into the folder
    python tools/make_portable.py --check    only list what's still outside (changes nothing)
    python tools/make_portable.py --card 32  the size check is for a 32 GB card (default 64)
    python tools/make_portable.py --only ollama   just one step (models, ollama, voice, python, launchers)

Step 1  AI models      both models (speaker + librarian) → prometheus/models
                       (moved from Ollama's usual folder; nothing re-downloaded)
Step 2  Ollama         the Ollama program → prometheus/ollama
                       (Prometheus uses this copy first; your installed one is untouched).
                       Ollama ships GPU libraries for NVIDIA and AMD cards. All are kept by
                       default, so the folder works on whatever card the next PC has; the
                       sizes are listed. --gpu <maker> keeps only one maker's (Vulkan, which
                       works on any card, and the CPU files always stay).
Step 3  Voice          Piper → prometheus/piper; the Whisper model → prometheus/models/whisper
Step 4  Python         Windows: Python's official portable build → prometheus/runtime/python,
                       with every package Prometheus needs installed into it (needs
                       internet this once). Other systems: the packages are saved to
                       prometheus/wheels so a new machine can install them offline.
Step 5  Launchers      Prometheus.exe / prometheus.sh (next to app/) start it with the copies above
Step 6  Report         folder size, and anything still outside (an Obsidian vault, say)

Your chats, memory, settings, library and its search index are already inside
(memory/ and knowledge_base/) and use paths relative to the folder.
"""

import io
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # tools/ → the prometheus folder
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

RUNTIME = ROOT / "runtime" / "python"
OLLAMA_DIR = ROOT / "ollama"
PIPER_DIR = ROOT / "piper"
WHEELS = ROOT / "wheels"
# Python's last 3.12 release with a portable (embeddable) build — used if this
# computer's exact version has none
FALLBACK_PYTHON = "3.12.10"


def ok(m):   print(f"[OK] {m}")
def info(m): print(f"[..] {m}")
def warn(m): print(f"[!]  {m}")
def bad(m):  print(f"[X]  {m}")


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.exists() else 0


CARD_GB = 64        # --card 16 / 32 / 128: the size printed on the card or stick (owner: 64 since
                    # 2026-12-03 — the top-1M Wikipedia alone is ~25 GB)


def card_limit_gib(card_gb: int) -> int:
    """What a card of that size holds, as Windows counts it (16 GB → 14, 32 → 28, 64 → 56)."""
    return int(card_gb * 1e9 / 2**30 * 0.94)


def _gib(n: int) -> str:
    """Size as Windows Explorer shows it (1 GB = 1024³ bytes)."""
    return f"{n / 2**30:.1f} GB"


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def _inside(path) -> bool:
    try:
        Path(path).resolve().relative_to(ROOT)
        return True
    except ValueError:
        return False


# ── Step 1 ──────────────────────────────────────────────────────────────────

def step_models(check: bool) -> bool:
    from core.ai import ollama_local as ol
    names = ol._configured_models()
    all_ok = True
    for name in names:
        if ol._find_manifest(ol.MODELS_DIR, name):
            ok(f"model {name} is in prometheus/models")
            continue
        if check:
            where = ol._find_manifest(ol.default_store(), name)
            (warn if where else bad)(f"model {name} is " + (f"outside: {ol.default_store()}" if where
                                                          else "not downloaded"))
            all_ok = False
            continue
        if not ol.move_model(name, dst=ol.MODELS_DIR):
            bad(f"{name} isn't downloaded yet — get it with:  python -m core.ai.ollama_local --pull {name}")
            all_ok = False
    return all_ok


# ── Step 2 ──────────────────────────────────────────────────────────────────

def _ollama_install(exe: Path):
    """(folder to copy, where it goes) for an installed Ollama."""
    if os.name == "nt":
        return exe.parent, OLLAMA_DIR                    # …\\Programs\\Ollama → ollama\\
    if sys.platform == "darwin":
        return exe.parent, OLLAMA_DIR / "bin"            # app Resources → ollama/bin
    return None, None                                    # Linux: binary + ../lib/ollama, handled below


def detect_gpu() -> str:
    """'nvidia', 'amd', 'intel' or 'none' — the graphics card Ollama will use here."""
    if shutil.which("nvidia-smi"):
        return "nvidia"
    names = ""
    try:
        if os.name == "nt":
            names = subprocess.run(["powershell", "-NoProfile", "-Command",
                                    "(Get-CimInstance Win32_VideoController).Name"],
                                   capture_output=True, text=True, timeout=20).stdout
        elif shutil.which("lspci"):
            names = subprocess.run(["lspci"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        pass
    low = names.lower()
    for key, vendor in (("nvidia", "nvidia"), ("radeon", "amd"), ("amd", "amd"), ("intel", "intel")):
        if key in low:
            return vendor
    return "none"


# GPU library folders Ollama ships, by maker. Vulkan works on any card and is
# always kept as the fallback; the CPU files are always kept.
_GPU_LIBS = {"nvidia": ("cuda",), "amd": ("rocm", "hip")}


def trim_ollama(gpu: str) -> int:
    """
    Remove the GPU libraries this computer's card can't use (e.g. AMD's on an
    NVIDIA PC). Returns bytes freed. gpu='all' keeps everything.
    """
    if gpu == "all" or not OLLAMA_DIR.is_dir():
        return 0
    drop = [prefix for maker, prefixes in _GPU_LIBS.items() if maker != gpu for prefix in prefixes]
    freed = 0
    for d in sorted(OLLAMA_DIR.rglob("*")):
        if d.is_dir() and d.exists() and any(d.name.lower().startswith(x) for x in drop):
            size = _size(d)
            shutil.rmtree(d, ignore_errors=True)
            freed += size
            info(f"removed {d.relative_to(ROOT)} ({_gb(size)}) — not used with this card")
    return freed


def show_gpu_libs():
    """The size of each graphics-card library Ollama has (where its gigabytes go)."""
    rows = []
    for d in OLLAMA_DIR.rglob("*"):
        if d.is_dir() and any(d.name.lower().startswith(x) for x in ("cuda", "rocm", "hip", "vulkan")):
            rows.append((_size(d), d))
    for size, d in sorted(rows, reverse=True):
        kind = ("NVIDIA" if d.name.lower().startswith("cuda") else
                "AMD" if d.name.lower().startswith(("rocm", "hip")) else "any card")
        print(f"     {_gb(size):>8}  {d.relative_to(ROOT)}  ({kind})")
    if rows:
        print(f"     This PC's card: {detect_gpu()}. To keep only one kind:  "
              "python tools/make_portable.py --gpu nvidia   (or amd / intel)")


def step_ollama(check: bool, gpu: str = "all") -> bool:
    from core.ai import ollama_local as ol
    gpu = detect_gpu() if gpu == "auto" else gpu
    exe = ol.find_ollama()
    if exe and _inside(exe):
        freed = 0 if check else trim_ollama(gpu)
        ok(f"Ollama is in the folder ({_gb(_size(OLLAMA_DIR))})"
           + (f" — {_gb(freed)} freed" if freed else ""))
        show_gpu_libs()
        return True
    if not exe:
        bad("Ollama isn't installed here — install it (ollama.com/download), then run this again")
        return False
    if check:
        warn(f"Ollama is outside: {exe}")
        return False
    exe = Path(exe).resolve()
    src, dst = _ollama_install(exe)
    info(f"Copying Ollama from {exe.parent} (its GPU libraries make this a GB or two)…")
    if src is not None:
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        # Linux: /usr/local/bin/ollama with its libraries in /usr/local/lib/ollama
        (OLLAMA_DIR / "bin").mkdir(parents=True, exist_ok=True)
        shutil.copy2(exe, OLLAMA_DIR / "bin" / "ollama")
        libs = exe.parent.parent / "lib" / "ollama"
        if libs.is_dir():
            shutil.copytree(libs, OLLAMA_DIR / "lib" / "ollama", dirs_exist_ok=True)
    trim_ollama(gpu)
    copied = ol.find_ollama()
    if not copied or not _inside(copied):
        bad("Copied, but Prometheus can't find Ollama in the folder")
        return False
    try:
        version = subprocess.run([copied, "--version"], capture_output=True, text=True,
                                 timeout=20).stdout.strip().splitlines()[-1:]
    except Exception:
        version = []
    ok(f"Ollama copied ({_gb(_size(OLLAMA_DIR))}){' — ' + version[0] if version else ''}")
    show_gpu_libs()
    return True


# ── Step 3 ──────────────────────────────────────────────────────────────────

def step_voice(check: bool) -> bool:
    from core.voice.voice_manager import VoiceManager
    from core.app.config import Config
    good = True
    vm = VoiceManager()
    piper = vm.find_piper()
    if piper and _inside(piper):
        ok("Piper is in the folder")
    elif piper:
        if check:
            warn(f"Piper is outside: {piper}")
            good = False
        else:
            src = Path(piper).resolve().parent          # keep espeak-ng-data with it
            shutil.copytree(src, PIPER_DIR, dirs_exist_ok=True)
            ok(f"Piper copied into the folder ({_gb(_size(PIPER_DIR))})")
    else:
        warn("No Piper — voice output off. Set it up with:  python tools/setup_voice.py")

    size = Config.load().stt_model or "tiny"
    target = ROOT / "models" / "whisper" / size
    if (target / "model.bin").is_file():
        ok(f"Whisper '{size}' is in the folder")
        return good
    # Downloaded by an older version into a Hugging Face cache? Bring it in.
    caches = [ROOT / "memory" / "model_cache", ROOT / "models" / "whisper_cache",
              Path.home() / ".cache" / "huggingface" / "hub"]
    for cache in caches:
        for snap in cache.glob(f"models--Systran--faster-whisper-{size}/snapshots/*"):
            if (snap / "model.bin").exists():
                if check:
                    warn(f"Whisper '{size}' is in {cache}" + ("" if _inside(cache) else " (outside)"))
                    return False
                shutil.copytree(snap, target, dirs_exist_ok=True)
                ok(f"Whisper '{size}' copied into the folder")
                return good
    warn("No Whisper model yet — voice input off. Set it up with:  python tools/setup_voice.py")
    return good


# ── Step 4 ──────────────────────────────────────────────────────────────────

def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Prometheus-portable/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


# The app folder, as the ._pth file sees it (paths there are relative to the
# file itself: app\runtime\python → ..\..)
APP_ON_PATH = "..\\.."


def enable_site_packages(python_dir: Path) -> bool:
    """
    The portable build ignores installed packages until its ._pth file says
    otherwise: switch on `import site` and add Lib\\site-packages.
    It also ignores the folder it's run from, so `python -m core.…` found no
    `core` (owner, 2026-12-04 setup on a new PC: "No module named 'core'") —
    the app folder goes in too. True if the file changed.
    """
    changed = False
    for pth in python_dir.glob("python*._pth"):
        before = pth.read_text(encoding="utf-8")
        lines = before.splitlines()
        lines = ["import site" if ln.strip() == "#import site" else ln for ln in lines]
        if "import site" not in lines:
            lines.append("import site")
        if not any(ln.strip().lower() == r"lib\site-packages" for ln in lines):
            lines.insert(0, r"Lib\site-packages")
        if not any(ln.strip().replace("/", "\\") == APP_ON_PATH for ln in lines):
            lines.insert(1, APP_ON_PATH)
        after = "\n".join(lines) + "\n"
        if after != before:
            pth.write_text(after, encoding="utf-8")
            changed = True
    return changed


def step_python(check: bool) -> bool:
    exe = RUNTIME / "python.exe"
    if os.name != "nt":
        # A portable Python isn't standard outside Windows; keep the packages instead
        if WHEELS.is_dir() and any(WHEELS.iterdir()):
            ok(f"Packages saved in prometheus/wheels ({_gb(_size(WHEELS))})")
            return True
        if check:
            warn("Python packages aren't saved in the folder")
            return False
        info("Saving every package Prometheus needs into prometheus/wheels…")
        code = subprocess.call([sys.executable, "-m", "pip", "download", "-r", "requirements.txt",
                                "-d", str(WHEELS)])
        if code:
            bad("pip couldn't save the packages")
            return False
        ok("Packages saved. On the new machine:  python3 -m pip install --no-index "
           "--find-links wheels -r requirements.txt")
        return True

    if exe.exists() and _has_packages():
        missing = missing_packages(exe, [_name(s) for s in requirements()])
        if not missing:
            ok(f"Portable Python is in the folder with its packages ({_gb(_size(RUNTIME))})")
            return True
        if check:
            ok("Portable Python is in the folder and Prometheus can start from it")
            for name in missing:
                warn(f"{name} isn't installed in it — without it: {WHAT_FOR.get(name, 'one extra')}")
            return True
        info("Portable Python is there; installing what's missing: " + ", ".join(missing))
        return _install_packages(exe)
    if check:
        warn("Portable Python is only half set up (no packages yet) — run this without --check"
             if exe.exists() else "Python and its packages are outside the folder")
        return False
    if exe.exists():
        info("Portable Python is there but its packages aren't — finishing the setup")
        return _install_packages(exe)

    # Step 4a: Python's portable build, the same version as this one if it has one
    arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "amd64"
    data = None
    for version in (platform.python_version(), FALLBACK_PYTHON):
        url = f"https://www.python.org/ftp/python/{version}/python-{version}-embed-{arch}.zip"
        try:
            info(f"Downloading portable Python {version}…")
            data = _download(url)
            break
        except Exception as e:
            warn(f"Not available ({e})")
    if data is None:
        bad("Couldn't download portable Python — check the internet connection and run this again")
        return False
    RUNTIME.mkdir(parents=True, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(data)).extractall(RUNTIME)
    enable_site_packages(RUNTIME)

    return _install_packages(exe)


def _has_packages() -> bool:
    """The portable Python has what Prometheus needs to start."""
    return (RUNTIME / "Lib" / "site-packages" / "PySide6").is_dir()


# What Prometheus can't start without — installed first, on their own, so one
# troublesome extra can't stop the window from opening (owner, 2026-12-04:
# "Portable Python is only half set up (no packages yet)" — one pip run for
# everything had installed nothing)
CORE_PACKAGES = ("PySide6-Essentials", "requests", "numpy")
# What each extra gives, for the report when one won't install
WHAT_FOR = {
    "chromadb": "search by meaning (word search still works)",
    "sentence-transformers": "search by meaning (word search still works)",
    "faster-whisper": "voice input",
    "sounddevice": "voice input",
    "PyMuPDF": "showing PDF pages in the reader, importing PDFs",
    "python-docx": "importing Word documents",
    "beautifulsoup4": "importing web pages",
    "lxml": "importing web pages",
    "dulwich": "updating itself (unless git is installed)",
    "fastapi": "Phone and Hub (a phone on the WiFi using this computer)",
    "uvicorn": "Phone and Hub (a phone on the WiFi using this computer)",
    "rapidocr_onnxruntime": "reading scanned books (text recognition)",
}


def requirements(path: Path = None) -> list:
    """requirements.txt as a list of package specs (comments and blanks dropped)."""
    path = path or ROOT / "requirements.txt"
    specs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        spec = line.split("#", 1)[0].strip()
        if spec:
            specs.append(spec)
    return specs


def _name(spec: str) -> str:
    import re
    return re.split(r"[<>=!~\[; ]", spec, 1)[0]


def _own_env() -> dict:
    """
    For running the portable Python: only its own packages, never this PC's.
    Owner, 2026-12-04: run from the Microsoft Store Python, the portable one
    read the Store's per-user package folder (Windows redirects a Store app's
    folders for everything it starts), so pip said "already satisfied" for
    every package, installed nothing, and the check passed anyway.
    """
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PIP_USER", "PIP_TARGET", "PIP_PREFIX"):
        env.pop(key, None)
    env["PYTHONNOUSERSITE"] = "1"
    return env


def missing_packages(exe: Path, names, inside: Path = None) -> list:
    """
    Which of these packages the given Python doesn't have IN ITS OWN FOLDER
    (asked of that Python itself; one it can see elsewhere on the PC counts
    as missing — it won't be there on the next computer).
    """
    inside = Path(inside or RUNTIME).resolve()
    code = ("import importlib.metadata as m, os, sys\n"
            "home = os.path.normcase(sys.argv[1])\n"
            "for n in sys.argv[2:]:\n"
            "    try:\n"
            "        where = os.path.normcase(os.path.abspath(str(m.distribution(n).locate_file(''))))\n"
            "        if not where.startswith(home): print(n)\n"
            "    except m.PackageNotFoundError:\n"
            "        print(n)\n")
    try:
        out = subprocess.run([str(exe), "-s", "-c", code, str(inside), *names], capture_output=True, text=True,
                             timeout=60, env=_own_env()).stdout
    except (OSError, subprocess.TimeoutExpired):
        return list(names)
    return [line.strip() for line in out.splitlines() if line.strip()]


def loads_own_pyside(exe: Path) -> bool:
    """The portable Python loads PySide6 — from its OWN folder (not a PC's)."""
    probe = subprocess.run([str(exe), "-s", "-c",
                            "import sys; print(sys.path)\nimport PySide6, requests, numpy; print(PySide6.__file__)"],
                           capture_output=True, text=True, env=_own_env())
    lines = probe.stdout.strip().splitlines()
    where = lines[-1] if len(lines) > 1 else ""
    if not where:
        bad("The portable Python can't load PySide6:\n" + probe.stderr[-400:])
        return False
    if not os.path.normcase(os.path.abspath(where)).startswith(os.path.normcase(str(RUNTIME.resolve()))):
        bad(f"The portable Python loads PySide6 from outside its folder ({where}). "
            f"Where it looks: {lines[0] if lines else '?'} — send me this line")
        return False
    return True


def _pip(exe: Path, specs) -> int:
    # --prefer-binary: an older version with a ready-made build beats a newer
    # one that has to be compiled (the portable Python can't compile anything).
    # --ignore-installed: put it in the portable folder even if pip can see a
    # copy somewhere else on this PC (only ever used for what's missing there)
    return subprocess.call([str(exe), "-s", "-m", "pip", "install", "--no-warn-script-location",
                            "--prefer-binary", "--ignore-installed", *specs], env=_own_env())


def _install_packages(exe: Path) -> bool:
    """
    Step 4b (safe to run again):
      1. pip itself
      2. what Prometheus needs to start (CORE_PACKAGES), together
      3. every other package on its own; one that fails is named with what
         it's for, and the rest still go in
    """
    enable_site_packages(RUNTIME)
    has_pip = (RUNTIME / "Lib" / "site-packages" / "pip").is_dir()
    try:
        if not has_pip:
            (RUNTIME / "get-pip.py").write_bytes(_download("https://bootstrap.pypa.io/get-pip.py"))
    except Exception as e:
        bad(f"Couldn't download pip ({e})")
        return False
    if not has_pip and subprocess.call([str(exe), "-s", str(RUNTIME / "get-pip.py"),
                                        "--no-warn-script-location"], env=_own_env()):
        bad("pip didn't install into the portable Python — run this again; if it keeps "
            "failing, send the lines above")
        return False
    specs = requirements()
    core = [s for s in specs if _name(s) in CORE_PACKAGES]
    extras = [s for s in specs if _name(s) not in CORE_PACKAGES]
    missing_core = set(missing_packages(exe, [_name(s) for s in core]))
    if missing_core:
        info("Installing what Prometheus needs to start…")
        if _pip(exe, [s for s in core if _name(s) in missing_core]):
            bad("The window's packages didn't install: " + ", ".join(core) + " — scroll up for why")
            return False
    if not loads_own_pyside(exe):
        return False
    ok("Prometheus can start from the portable Python")
    gone = set(missing_packages(exe, [_name(s) for s in extras]))
    if gone:
        info(f"Installing the other {len(gone)} packages, one at a time (a few GB, several minutes)…")
    failed = [s for s in extras if _name(s) in gone and _pip(exe, [s])]
    ok(f"Portable Python ready ({_gb(_size(RUNTIME))})")
    if failed:
        for s in failed:
            warn(f"{_name(s)} didn't install — without it: {WHAT_FOR.get(_name(s), 'one extra')}")
        warn("Run this again to retry those (send the lines above if they keep failing)")
    return True


# ── Step 5 ──────────────────────────────────────────────────────────────────

LAUNCH_SH = """#!/usr/bin/env bash
# Start Prometheus (Linux, macOS, Raspberry Pi). Everything it needs is in app/.
# On Windows, double-click Prometheus.exe instead.
cd "$(dirname "$0")/app"
if [ -d wheels ] && ! python3 -c "import PySide6" 2>/dev/null; then
    echo "First run on this machine: installing packages from app/wheels (offline)"
    python3 -m pip install --no-index --find-links wheels -r requirements.txt
fi
exec python3 main.py "$@"
"""


def step_launchers(check: bool):
    """
    Next to the app folder: Prometheus.exe (committed — tools/build_exe.py
    makes it) for Windows, prometheus.sh for Linux/macOS.
    """
    top = ROOT.parent
    exe = top / "Prometheus.exe"
    if check:
        (ok if exe.exists() else bad)(f"Prometheus.exe {'is' if exe.exists() else 'is missing'} next to the app folder")
        return
    sh = top / "prometheus.sh"
    sh.write_text(LAUNCH_SH, encoding="utf-8", newline="\n")
    sh.chmod(0o755)
    if exe.exists():
        ok("Launchers: Prometheus.exe (Windows), prometheus.sh (Linux/macOS)")
    else:
        bad("Prometheus.exe is missing next to the app folder — python tools/build_exe.py makes it")


# ── Step 6 ──────────────────────────────────────────────────────────────────

def show_storage(top: int = 10):
    """The biggest folders, biggest first, and inside the ones that usually
    dominate (knowledge_base, models, map, memory, prometheus_setup, ollama) —
    "where is the space going?"."""
    rows = sorted(((_size(d), d.name) for d in ROOT.iterdir()), reverse=True)
    for size, name in rows[:top]:
        if size < 1e6:
            break
        print(f"     {_gib(size):>8}  {name}")
        if name in ("knowledge_base", "models", "map", "memory", "prometheus_setup", "ollama") and (ROOT / name).is_dir():
            inner = sorted(((_size(d), d.name) for d in (ROOT / name).iterdir()), reverse=True)[:6]
            for isize, iname in inner:
                if isize >= 50e6:
                    print(f"     {_gib(isize):>8}    {name}/{iname}")


def step_report(card_gb: int = CARD_GB):
    from core.app.config import Config
    from core.app.paths import setup_dir
    cfg = Config.load()
    print()
    if cfg.obsidian_vault and not _inside(cfg.obsidian_vault):
        warn(f"Your Obsidian vault is outside: {cfg.obsidian_vault} — copy it too, then set it "
             "again in Settings → Obsidian on the new machine")
    if setup_dir().is_dir() and not _inside(setup_dir()):
        info(f"{setup_dir()} (downloads, sources) isn't needed to run — leave it or copy it, either way")
    # Step 6b: does it fit the card / USB stick? A card holds about 94% of the
    # size printed on it as Windows counts it (64 GB → 56; --card for others)
    limit = card_limit_gib(card_gb)
    total = _size(ROOT)
    print(f"\nThe prometheus folder is {_gib(total)}. Where it goes:")
    show_storage()
    if total > limit * 2**30:
        warn(f"That's over {limit} GB — it won't fit a {card_gb} GB SD card or USB stick.")
        bigger = next((c for c in (32, 64, 128, 256) if total <= card_limit_gib(c) * 2**30), None)
        print("     Ways to shrink it: --gpu nvidia (or amd) keeps one graphics card's libraries;\n"
              "     fewer voices in voices\\; delete knowledge_base\\wikipedia_full.sqlite if present."
              + (f"\n     Or use a {bigger} GB card: run again with --card {bigger}" if bigger else ""))
    else:
        ok(f"Fits a {card_gb} GB SD card or USB stick ({_gib(limit * 2**30 - total)} to spare under {limit} GB)")


def main() -> int:
    # --fix-runtime: just make the folder's Python see Prometheus's own code
    # (setup.bat and the other .bat files run this first)
    if "--fix-runtime" in sys.argv:
        if not RUNTIME.is_dir():
            return 0
        if enable_site_packages(RUNTIME):
            ok("Portable Python now finds Prometheus's code")
        return 0
    check = "--check" in sys.argv
    gpu = "all"                          # portable: every graphics card keeps working
    if "--gpu" in sys.argv:              # --gpu nvidia|amd|intel|none|auto|all
        i = sys.argv.index("--gpu")
        gpu = sys.argv[i + 1].lower() if i + 1 < len(sys.argv) else "all"
    card = CARD_GB                       # --card 32: a bigger SD card / USB stick
    if "--card" in sys.argv:
        i = sys.argv.index("--card")
        try:
            card = int(sys.argv[i + 1])
        except (IndexError, ValueError):
            print("--card needs the card's size in GB, e.g. --card 32")
            return 2
    # --only models,ollama,voice,python,launchers: just those steps (Settings ›
    # This copy runs one at a time)
    only = None
    if "--only" in sys.argv:
        i = sys.argv.index("--only")
        only = set(sys.argv[i + 1].split(",")) if i + 1 < len(sys.argv) else set()
    want = lambda step: only is None or step in only
    print(f"{'Checking' if check else 'Gathering everything into'} {ROOT}\n")
    results = [step(check) for name, step in (("models", step_models),
                                              ("ollama", lambda c: step_ollama(c, gpu)),
                                              ("voice", step_voice), ("python", step_python)) if want(name)]
    if want("launchers"):
        step_launchers(check)
    if only is not None:
        return 0 if all(results) else 1
    step_report(card)
    if all(results):
        print("\nReady to move: copy the whole prometheus folder (Prometheus.exe + app) and "
              "double-click Prometheus.exe" if os.name == "nt" else
              "\nReady to move: copy the whole prometheus folder and run ./prometheus.sh")
        return 0
    print("\nNot everything is inside yet — see the lines above." +
          ("" if check else " Fix those and run this again."))
    return 1


if __name__ == "__main__":
    sys.exit(main())
