"""
Prometheus's own Ollama — the model lives in prometheus/models, not in the
user's home folder, so the whole app is one folder you can copy or back up.

How it works:
  - Ollama keeps models wherever OLLAMA_MODELS points. Prometheus starts its
    own `ollama serve` with OLLAMA_MODELS=<prometheus>/models on port 11435,
    so it never clashes with an Ollama app that's already running on 11434.
  - It's only used once prometheus/models has a model in it. Until then the
    app talks to the normal Ollama as before.
  - Moving: `python -m core.ai.ollama_local --move` copies the model from
    Ollama's usual folder into prometheus/models (checking every file), then
    removes it from the old folder. No download needed.
  - New models: `python -m core.ai.ollama_local --pull NAME` downloads straight
    into prometheus/models.

Standard library only — setup.bat runs this before the packages are installed.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Set

PROJECT_DIR = Path(__file__).resolve().parent.parent.parent
MODELS_DIR = PROJECT_DIR / "models"
HOST = "127.0.0.1:11435"
URL = f"http://{HOST}"
# If 11435 is taken by an Ollama that isn't serving THIS folder's models (one
# left running from before the folder moved, say), the next port is used
PORTS = (11435, 11436, 11437, 11438)
SERVE_LOG = PROJECT_DIR / "logs" / "ollama_serve.log"
DEFAULT_MODEL = "hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest"   # the librarian
SPEAKER_MODEL = "qwen3:1.7b"                                        # the speaker

_proc: Optional[subprocess.Popen] = None


# ── Where things are ────────────────────────────────────────────────────────

def default_store() -> Path:
    """Ollama's usual model folder (or wherever the user's OLLAMA_MODELS says)."""
    env = os.environ.get("OLLAMA_MODELS")
    if env and Path(env).resolve() != MODELS_DIR.resolve():
        return Path(env)
    return Path.home() / ".ollama" / "models"


def find_ollama() -> Optional[str]:
    """
    The ollama program: the copy inside the prometheus folder first
    (tools/make_portable.py puts it there), then PATH, then where the
    Windows/macOS installers put it.
    """
    for own in (PROJECT_DIR / "ollama" / "ollama.exe", PROJECT_DIR / "ollama" / "bin" / "ollama",
                PROJECT_DIR / "ollama" / "ollama"):                   # (macOS archive: at the top)
        if own.is_file() and (os.name == "nt" or os.access(own, os.X_OK)):
            return str(own)
    # ollama.exe by name on Windows: Python's which() looks in the current folder
    # first, and app\\ollama.bat (which calls back here) must never count
    found = shutil.which("ollama.exe" if os.name == "nt" else "ollama")
    if found and Path(found).suffix.lower() not in (".bat", ".cmd"):
        return found
    candidates = []
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates += [Path(local) / "Programs" / "Ollama" / "ollama.exe",
                       Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Ollama" / "ollama.exe"]
    else:
        candidates += [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama"),
                       Path("/Applications/Ollama.app/Contents/Resources/ollama")]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def _manifest_files(store: Path) -> List[Path]:
    root = store / "manifests"
    return [p for p in root.rglob("*") if p.is_file()] if root.is_dir() else []


def local_models() -> List[str]:
    """Model names in prometheus/models, as Ollama shows them."""
    out = []
    for p in _manifest_files(MODELS_DIR):
        parts = list(p.relative_to(MODELS_DIR / "manifests").parts)
        tag = parts.pop()
        if parts[0] == "registry.ollama.ai":
            parts = parts[2:] if parts[1] == "library" else parts[1:]
        out.append("/".join(parts) + ":" + tag)
    return sorted(out)


def has_local_models() -> bool:
    return bool(_manifest_files(MODELS_DIR))


def _manifest_rel(name: str) -> Path:
    """
    'hf.co/LiquidAI/X:latest' → manifests/hf.co/LiquidAI/X/latest
    'llama3.2:3b'             → manifests/registry.ollama.ai/library/llama3.2/3b
    """
    name, _, tag = name.partition(":")
    parts = name.split("/")
    # A host only when there's more after it ("hf.co/…"); "llama3.2" is a name
    if len(parts) == 1 or "." not in parts[0]:
        parts = ["registry.ollama.ai"] + (["library"] if len(parts) == 1 else []) + parts
    return Path("manifests", *parts, tag or "latest")


def _find_manifest(store: Path, name: str) -> Optional[Path]:
    """The model's manifest in a store (case doesn't matter — Ollama may lower-case)."""
    want = str(_manifest_rel(name)).replace("\\", "/").lower()
    for p in _manifest_files(store):
        if str(p.relative_to(store)).replace("\\", "/").lower() == want:
            return p
    return None


def _blob_path(store: Path, digest: str) -> Optional[Path]:
    """Ollama names blobs sha256-<hex> (older Linux/macOS builds: sha256:<hex>)."""
    for name in (digest.replace(":", "-"), digest):
        p = store / "blobs" / name
        if p.is_file():
            return p
    return None


def _digests(manifest: Path) -> List[str]:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    out = [data["config"]["digest"]] if data.get("config", {}).get("digest") else []
    out += [layer["digest"] for layer in data.get("layers", []) if layer.get("digest")]
    return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


# ── Moving a model into prometheus/models ───────────────────────────────────

def move_model(name: str, src: Optional[Path] = None, dst: Path = MODELS_DIR,
               remove_old: bool = True, say=print) -> bool:
    """
    Step 1: find the model's manifest in Ollama's usual folder
    Step 2: copy every file it lists into prometheus/models, checking each
            one's SHA-256 (an interrupted copy is never left looking complete)
    Step 3: copy the manifest last — only then does the model exist here
    Step 4: remove it from the old folder: its manifest, and the blobs no
            other model there still uses (what `ollama rm` does)
    """
    src = src or default_store()
    # Step 1
    manifest = _find_manifest(src, name)
    if manifest is None:
        if _find_manifest(dst, name):
            say(f"[OK] {name} is already in {dst}")
            return True
        say(f"[..] {name} isn't in {src}")
        return False
    if _find_manifest(dst, name):
        # Moved before, but the old copy couldn't be removed then
        say(f"[OK] {name} is already in {dst}")
        return _finish_removal(src, manifest, say) if remove_old else True
    # Step 2
    digests = _digests(manifest)
    (dst / "blobs").mkdir(parents=True, exist_ok=True)
    for d in digests:
        blob = _blob_path(src, d)
        if blob is None:
            say(f"[X] {name}: a file is missing from {src / 'blobs'} ({d[:19]}…) — not moved")
            return False
        target = dst / "blobs" / d.replace(":", "-")
        if target.is_file() and target.stat().st_size == blob.stat().st_size and _sha256(target) == d:
            continue
        size_mb = blob.stat().st_size / 1e6
        if size_mb > 50:
            say(f"[..] copying {size_mb:,.0f} MB")
        part = target.with_suffix(".partial")
        shutil.copyfile(blob, part)
        if _sha256(part) != d:
            part.unlink(missing_ok=True)
            say(f"[X] {name}: a copied file didn't match — not moved")
            return False
        os.replace(part, target)
    # Step 3
    rel = manifest.relative_to(src)
    (dst / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(manifest, dst / rel)
    say(f"[OK] {name} is now in {dst}")
    # Step 4
    return _finish_removal(src, manifest, say) if remove_old else True


def _finish_removal(src: Path, manifest: Path, say) -> bool:
    freed, ok = _remove_from(src, manifest)
    if freed:
        say(f"[OK] removed from {src} ({freed / 1e6:,.0f} MB freed)")
    if not ok:
        say("[!] The old copy is still in use. Quit Ollama (its tray icon → Quit) and run this "
            "again to free that space. Prometheus already uses the new copy.")
    return True


def _remove_from(store: Path, manifest: Path):
    """
    Delete the blobs only this model uses, then its manifest. If a blob
    can't be deleted (Ollama has it open), the manifest stays so running
    again finishes the job. Returns (bytes freed, finished).
    """
    try:
        mine = set(_digests(manifest))
    except (OSError, ValueError, KeyError):
        return 0, False
    still_used: Set[str] = set()
    for other in _manifest_files(store):
        if other == manifest:
            continue
        try:
            still_used.update(_digests(other))
        except (OSError, ValueError, KeyError):
            still_used.update(mine)        # can't read it — keep everything
    freed, finished = 0, True
    for d in mine - still_used:
        blob = _blob_path(store, d)
        if blob:
            try:
                size = blob.stat().st_size
                blob.unlink()
                freed += size
            except OSError:
                finished = False
    if finished:
        try:
            manifest.unlink()
        except OSError:
            finished = False
    return freed, finished


# ── Running it ──────────────────────────────────────────────────────────────

# Local requests never go through a proxy (a system proxy would swallow them)
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def answering(url: str = "", timeout: float = 1.5) -> bool:
    url = url or URL
    try:
        with _direct.open(f"{url}/api/tags", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def serves_ours(url: str) -> bool:
    """Is the Ollama at url the one for this folder (it lists our models)?"""
    try:
        with _direct.open(f"{url}/api/tags", timeout=1.5) as r:
            names = {m.get("name", "") for m in json.loads(r.read()).get("models", [])}
    except Exception:
        return False
    return bool(names & set(local_models()))


def _use(port: int):
    global HOST, URL
    HOST = f"127.0.0.1:{port}"
    URL = f"http://{HOST}"


def _listening_pid(port: int) -> Optional[int]:
    """The process listening on 127.0.0.1:port, if it can be told."""
    try:
        if os.name == "nt":
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                 timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[3].upper() == "LISTENING":
                    return int(parts[4])
        elif shutil.which("lsof"):
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                                 capture_output=True, text=True, timeout=10).stdout.split()
            return int(out[0]) if out else None
    except Exception:
        pass
    return None


def _process_name(pid: int) -> str:
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return out.split(",")[0].strip('" \r\n').lower() if out.strip().startswith('"') else ""
        return Path(f"/proc/{pid}/comm").read_text().strip().lower()
    except Exception:
        return ""


def clear_stale() -> List[str]:
    """
    An Ollama left on Prometheus's own ports that isn't serving this folder's
    models (one from before the folder moved) is stopped — it can hold memory
    on the graphics card. Only ollama processes, only on PORTS (the usual
    Ollama on 11434 is never touched). Returns what it did, for the log.
    """
    done = []
    for port in PORTS:
        url = f"http://127.0.0.1:{port}"
        if not answering(url, timeout=0.5) or serves_ours(url):
            continue
        pid = _listening_pid(port)
        name = _process_name(pid) if pid else ""
        if not pid or not name.startswith("ollama"):
            continue
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                os.kill(pid, 15)
            done.append(f"stopped an old Ollama on port {port} (pid {pid})")
        except Exception as e:
            done.append(f"couldn't stop the old Ollama on port {port}: {e}")
    return done


# ── Model runners left behind ───────────────────────────────────────────────
#
# Owner's log, 2026-12-03: three ollama.exe from the PC copy still held the
# graphics card while the USB copy ran, and its prompt was read at processor
# speed (6.3 s for 1,100 tokens; 0.19 s before). `ollama serve` starts one
# "runner" process per loaded model; stop() used to end only serve (on
# Windows terminate() is a hard kill, so serve never stopped its runners),
# and the runners lived on, each holding its model in video memory.

def _is_ours(exe: str) -> bool:
    """An Ollama from a Prometheus folder (…/app/ollama/…) — never the user's own install."""
    e = (exe or "").replace("\\", "/").lower()
    return "/app/ollama/" in e


def orphans(procs: List[Dict], alive_ids=None) -> List[Dict]:
    """
    Runners of a Prometheus copy whose serve is gone: procs are
    {pid, ppid, exe, cmd}; a runner is orphaned when its parent isn't an
    ollama process any more (a reused pid can't fool this).
    """
    ollama_ids = {p["pid"] for p in procs}
    return [p for p in procs if _is_ours(p.get("exe", "")) and " runner" in f" {p.get('cmd', '')} "
            and p.get("ppid") not in ollama_ids]


def _ollama_processes() -> List[Dict]:
    """Every ollama process: pid, parent, program path, command line."""
    out = []
    if os.name == "nt":
        script = ("Get-CimInstance Win32_Process -Filter \"Name='ollama.exe'\" | "
                  "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | "
                  "ConvertTo-Json -Compress")
        try:
            from core.app import quiet
            raw = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                                 text=True, timeout=30, **quiet.tool()).stdout.strip()
        except Exception:
            return []
        return parse_windows_processes(raw)
    for d in Path("/proc").glob("[0-9]*"):
        try:
            if not (d / "comm").read_text().strip().lower().startswith("ollama"):
                continue
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            stat = (d / "stat").read_text()
            ppid = int(stat[stat.rindex(")") + 2:].split()[1])
            out.append({"pid": int(d.name), "ppid": ppid, "exe": os.readlink(d / "exe"), "cmd": cmd})
        except (OSError, ValueError):
            continue
    return out


def parse_windows_processes(raw: str) -> List[Dict]:
    """PowerShell's JSON (one object, or a list) → {pid, ppid, exe, cmd}."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    return [{"pid": d.get("ProcessId"), "ppid": d.get("ParentProcessId"),
             "exe": d.get("ExecutablePath") or "", "cmd": d.get("CommandLine") or ""} for d in data]


def clear_orphans() -> List[str]:
    """Stop runners a Prometheus copy left behind (they hold the graphics card)."""
    done = []
    for p in orphans(_ollama_processes()):
        try:
            if os.name == "nt":
                from core.app import quiet
                subprocess.run(["taskkill", "/PID", str(p["pid"]), "/T", "/F"], capture_output=True,
                               timeout=15, **quiet.tool())
            else:
                os.kill(p["pid"], 9)
            done.append(f"stopped a model runner left behind by {p['exe']} (pid {p['pid']})")
        except Exception as e:
            done.append(f"couldn't stop the runner {p['pid']}: {e}")
    return done


_job = None          # Windows: the job that ties our Ollama to this program


def _bind_to_us(proc) -> bool:
    """
    Windows: put our serve in a job that closes with Prometheus, so serve and
    every runner it starts end with it — even if Prometheus crashes or is
    killed. (Untested on real Windows here; any failure just skips it.)
    """
    global _job
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class _Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class _Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("Read", "Write", "Other", "ReadBytes", "WriteBytes",
                                                       "OtherBytes")]

        class _Extended(ctypes.Structure):
            _fields_ = [("Basic", _Basic), ("Io", _Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return False
        info = _Extended()
        info.Basic.LimitFlags = 0x2000                    # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return False
        if not k32.AssignProcessToJobObject(job, int(proc._handle)):
            return False
        _job = job                                        # kept open until this program ends
        return True
    except Exception:
        return False


def gpu_report() -> List[str]:
    """For the debug log: graphics card memory, and what's using it (NVIDIA)."""
    if not shutil.which("nvidia-smi"):
        return []
    run = lambda *a: subprocess.run(["nvidia-smi", *a], capture_output=True, text=True, timeout=15,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    try:
        lines = []
        for row in run("--query-gpu=name,memory.used,memory.total", "--format=csv,noheader").splitlines():
            lines.append(f"Graphics card:      {row.strip()}")
        apps = [r.strip() for r in run("--query-compute-apps=process_name,used_memory",
                                       "--format=csv,noheader").splitlines() if r.strip()]
        if apps:
            lines.append("Using it:           " + "; ".join(apps[:8]))
        return lines
    except Exception:
        return []


def _pick_port() -> int:
    """
    Step 1: a port where our own Ollama already runs → reuse it
    Step 2: else the first free one. A port answered by an Ollama with other
            models (the old folder's, before the move) is skipped — it
            would say our models don't exist.
    """
    free = None
    for port in PORTS:
        url = f"http://127.0.0.1:{port}"
        if not answering(url, timeout=0.5):
            free = free or port
        elif serves_ours(url):
            return port
    return free or PORTS[-1]


# The conversation's memory (the K/V cache) at 8 bits instead of 16: half the
# video memory per token, so the speaker can hold twice the conversation
# (8,192 tokens) in what 4,096 took. Ollama turns flash attention on by itself
# where the card supports it, which this needs (docs.ollama.com/faq). It's a
# server-wide setting, so only on our own server — never the user's Ollama.
KV_CACHE_TYPE = "q8_0"


def _env() -> Dict[str, str]:
    env = dict(os.environ)
    env["OLLAMA_MODELS"] = str(MODELS_DIR)
    env["OLLAMA_HOST"] = HOST
    env.setdefault("OLLAMA_KV_CACHE_TYPE", KV_CACHE_TYPE)    # a user's own choice wins
    if _vulkan:
        env.setdefault("OLLAMA_VULKAN", "1")
    return env


# ── Which graphics card route works on this PC ──────────────────────────────
# Owner, 2026-12-04, the USB on a new PC: "it cant see my graphics card".
# Ollama only looks for NVIDIA (CUDA) and AMD (ROCm) by itself; Intel graphics
# and many AMD cards need Vulkan, which is off unless OLLAMA_VULKAN=1 — the
# log said "inference compute … library=cpu" and "Vulkan support disabled".
# So: the first time on a PC, start normally and read what Ollama found; only
# the processor → start again with Vulkan. The answer is remembered per PC
# (the USB moves between them) in memory/ollama_gpu.json; "cpu" (neither
# worked) is tried again after RECHECK_DAYS, in case a driver was installed.

GPU_STATE = PROJECT_DIR / "memory" / "ollama_gpu.json"
RECHECK_DAYS = 7
DISCOVERY_WAIT = 45          # seconds; from a slow USB stick it took 12 s
_vulkan = False
_FOUND = re.compile(r'msg="inference compute".*?\blibrary=("?)([^"\s]+)\1(?:.*?\bname=("?)([^"\s]*)\3)?'
                    r'(?:.*?\bdescription="([^"]*)")?')


def found_devices(log_text: str) -> List[Dict[str, str]]:
    """What Ollama's GPU discovery reported ("inference compute" lines):
    [{"library": "CUDA"|"ROCm"|"Vulkan"|"cpu", "name": …}]."""
    out = []
    for line in log_text.splitlines():
        m = _FOUND.search(line)
        if m:
            out.append({"library": m.group(2), "name": m.group(5) or m.group(4) or ""})
    return out


def uses_card(devices: List[Dict[str, str]]) -> bool:
    return any(d["library"].lower() != "cpu" for d in devices)


def _machine() -> str:
    import platform
    return platform.node() or "this computer"


def _gpu_state() -> Dict:
    try:
        return json.loads(GPU_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gpu_choice() -> Dict:
    """This PC's remembered result: {"how": "gpu"|"vulkan"|"cpu"|"unknown", "checked": date,
    "found": …} or {}. "unknown" = Ollama never said what it found (another log format?) —
    not waited for again until RECHECK_DAYS have passed."""
    return _gpu_state().get(_machine(), {})


def _remember_gpu(how: str, devices: List[Dict[str, str]], note: str = ""):
    state = _gpu_state()
    state[_machine()] = {"how": how, "checked": time.strftime("%Y-%m-%d"),
                         "found": note or ", ".join(f'{d["library"]} {d["name"]}'.strip() for d in devices
                                                    if d["library"].lower() != "cpu") or "processor only"}
    try:
        GPU_STATE.parent.mkdir(exist_ok=True)
        GPU_STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    except OSError:
        pass


def has_nvidia() -> bool:
    """
    An NVIDIA card with its driver (nvidia-smi comes with it). Ollama drives
    those through CUDA by itself; Vulkan on top can load the same card twice
    (owner, 2026-12-08: "running it on home laptop it crashed my laptops
    graphics card" — RTX 5070 Laptop). So Vulkan is only ever for AMD / Intel.
    """
    if shutil.which("nvidia-smi"):
        return True
    if os.name == "nt":
        root = os.environ.get("SystemRoot", r"C:\Windows")
        return os.path.isfile(os.path.join(root, "System32", "nvidia-smi.exe"))
    return os.path.isdir("/proc/driver/nvidia")


def needs_check(choice: Dict, today: Optional[str] = None) -> bool:
    """True when this PC's card route isn't known yet (or "cpu" is getting old)."""
    how = choice.get("how")
    if how in ("gpu", "vulkan"):
        return False
    if how in ("cpu", "unknown"):
        import datetime as _dt
        try:
            then = _dt.date.fromisoformat(choice.get("checked", ""))
            now = _dt.date.fromisoformat(today) if today else _dt.date.today()
            return (now - then).days >= RECHECK_DAYS
        except ValueError:
            return True
    return True


def _wait_for_discovery(seconds: float) -> Optional[List[Dict[str, str]]]:
    """Read our serve log until Ollama reports its devices (None = it never did)."""
    end = time.time() + seconds
    while time.time() < end:
        if _proc is not None and _proc.poll() is not None:
            return None
        try:
            found = found_devices(SERVE_LOG.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            found = []
        if found:
            return found
        time.sleep(0.5)
    return None


def compact_cache(url: str) -> bool:
    """Is this address our own server (started with the 8-bit conversation cache)?"""
    return bool(url) and url.rstrip("/") == URL and has_local_models()


def start(wait: float = 0) -> bool:
    """
    Start Prometheus's own Ollama if there's a model in prometheus/models.
    True if it's answering (or starting). Already running with our models →
    reused; one serving other models is left alone and another port is used.
    """
    global _proc, _vulkan
    if not has_local_models():
        return False
    if _proc is not None and _proc.poll() is None:
        return True
    clear_stale()
    clear_orphans()                # runners an earlier session left on the graphics card
    _use(_pick_port())
    if answering():
        return True               # ours, already running
    exe = find_ollama()
    if not exe:
        return False
    # Step 1: this PC's card route — remembered, or found out below
    choice = gpu_choice()
    nvidia = has_nvidia()
    _vulkan = choice.get("how") == "vulkan" and not nvidia     # never Vulkan on an NVIDIA card
    if not _launch(exe):
        return False
    # Step 2: first time on this PC (or "processor only" a while ago): what did
    # Ollama find? Only the processor → once more with Vulkan switched on
    if needs_check(choice) and "OLLAMA_VULKAN" not in os.environ:
        found = _wait_for_discovery(DISCOVERY_WAIT)
        if found is not None:
            if uses_card(found):
                _remember_gpu("gpu", found)
            elif nvidia:
                # An NVIDIA card Ollama couldn't use (driver too old, or busy):
                # stay on the processor — Vulkan there can crash the card
                _remember_gpu("cpu", found, "NVIDIA card, but Ollama didn't find CUDA (update the driver?)")
            elif not _vulkan:
                stop()
                _vulkan = True
                if not _launch(exe):
                    return False
                again = _wait_for_discovery(DISCOVERY_WAIT)
                # Vulkan found nothing either → "cpu": the plain start next time
                _remember_gpu("vulkan" if again and uses_card(again) else "cpu", again or found)
            else:
                _remember_gpu("cpu", found)
        else:
            _remember_gpu("unknown", [])
    end = time.time() + wait
    while time.time() < end and not answering():
        time.sleep(0.25)
    return True


def _launch(exe: str) -> bool:
    """Start `ollama serve` (output → logs/ollama_serve.log). False if it couldn't."""
    global _proc
    from core.app import quiet
    # What Ollama says goes to logs/ollama_serve.log — if it won't start or
    # can't read the models, the reason is there (shown by --status)
    try:
        SERVE_LOG.parent.mkdir(exist_ok=True)
        out = open(SERVE_LOG, "w", encoding="utf-8", errors="replace")
    except OSError:
        out = subprocess.DEVNULL
    try:
        # A hidden console of its own: the runners it starts for each model
        # share it instead of each flashing up a window (core/app/quiet.py)
        _proc = subprocess.Popen([exe, "serve"], env=_env(), stdout=out,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 start_new_session=os.name != "nt",      # (stop() ends the whole group)
                                 **quiet.server())
        _bind_to_us(_proc)
    except OSError as e:
        _proc = None
        if out is not subprocess.DEVNULL:
            out.write(f"Couldn't start {exe}: {e}\n")
            out.close()
        return False
    return True


def own_running() -> bool:
    """Is the `ollama serve` we started still running (answering or not)?"""
    return _proc is not None and _proc.poll() is None


def own_problem() -> str:
    """
    Why our own Ollama isn't answering, in plain words: still busy (a model
    loading from a slow USB stick with little free memory left answers late),
    or stopped — with the last error line from logs/ollama_serve.log.
    """
    if own_running():
        return "busy — usually a model still loading from app\\models"
    if _proc is None:
        return "not started"
    why = f"stopped (exit code {_proc.poll()})"
    try:
        lines = SERVE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        errors = [ln for ln in lines if "error" in ln.lower() or "panic" in ln.lower()]
        if errors:
            why += ": " + errors[-1].strip()[:200]
    except OSError:
        pass
    return why


def active_url() -> str:
    """Our own server's address if it's in use, else ''."""
    if not has_local_models():
        return ""
    if (_proc is not None and _proc.poll() is None) or answering(timeout=0.5):
        return URL
    return ""


def stop():
    """
    Stop the server we started (never someone else's) AND the model runners
    it started — they hold the graphics card.
    Windows: taskkill /T ends the whole tree (terminate() ended serve only).
    Elsewhere: serve stops its runners on SIGTERM; anything left in its
    process group after 5 s is killed.
    """
    global _proc
    if _proc is not None and _proc.poll() is None:
        if os.name == "nt":
            from core.app import quiet
            try:
                subprocess.run(["taskkill", "/PID", str(_proc.pid), "/T", "/F"], capture_output=True,
                               timeout=15, **quiet.tool())
            except Exception:
                _proc.kill()
        else:
            _proc.terminate()
            try:
                _proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            try:
                os.killpg(_proc.pid, 9)
            except (OSError, AttributeError):
                pass
        try:
            _proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    _proc = None


def pull(name: str) -> int:
    """Download a model straight into prometheus/models."""
    return run_cli(["pull", name])


# Commands that don't talk to a server (anything else needs one answering)
_NO_SERVER = {"serve", "--version", "-v", "help", "--help", "-h"}


def run_cli(args: List[str]) -> int:
    """
    The ollama command, run on Prometheus's own copy and models (app\\ollama.bat:
    owner, 2026-12-04 — typing `ollama` said "not recognised", the USB copy isn't
    on PATH). Step 1: find the program. Step 2: our port and models folder.
    Step 3: a command that needs a server gets one for its length (ours if it's
    already running). Step 4: run it with the same arguments.
    """
    exe = find_ollama()
    if not exe:
        print("[X] Ollama isn't installed — https://ollama.com/download")
        return 1
    MODELS_DIR.mkdir(exist_ok=True)
    started = None
    if args and args[0] not in _NO_SERVER:
        _use(_pick_port())
        if not answering():
            from core.app import quiet
            started = subprocess.Popen([exe, "serve"], env=_env(), stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, **quiet.server())
            for _ in range(60):
                if answering():
                    break
                time.sleep(0.5)
    try:
        return subprocess.call([exe, *args], env=_env())
    except KeyboardInterrupt:
        return 130
    finally:
        if started is not None:
            started.terminate()


def find_program() -> int:
    """
    setup.bat/setup.sh ask here instead of `where ollama` (owner, 2026-12-04:
    "it fails on ollama even though ollama is on the usb") — PATH never has the
    copy inside the folder, and a console opened before installing Ollama
    doesn't have the new PATH either.
    """
    exe = find_ollama()
    if exe:
        print(f"[OK] Ollama: {exe}")
        return 0
    print("[X] Ollama was not found (not in this folder's ollama\\, not on PATH,\n"
          "    not where its installer puts it).")
    return 1


def get_missing() -> int:
    """Step 1: the models Settings uses. Step 2: download the ones not in
    prometheus/models (a USB copy that already has them downloads nothing)."""
    failed = 0
    for name in _configured_models():
        if _find_manifest(MODELS_DIR, name):
            print(f"[OK] {name} is here")
            continue
        print(f"[..] Downloading {name} into {MODELS_DIR} - first time only")
        if pull(name) != 0:
            failed += 1
    return 1 if failed else 0


def _configured_models() -> List[str]:
    """The models Settings uses (memory/config.json), else the default."""
    try:
        from core.app.config import CONFIG_PATH
        data = json.loads(Path(CONFIG_PATH).read_text(encoding="utf-8"))
        names = {data.get("speaker_model") or SPEAKER_MODEL,
                 data.get("librarian_model") or DEFAULT_MODEL,
                 data.get("app_model") or ""}
        return sorted(n for n in names if n)
    except Exception:
        return [SPEAKER_MODEL, DEFAULT_MODEL]


def remove(name: str, force: bool = False) -> int:
    """
    Delete a model from prometheus/models (owner, 2026-12-03: "download the
    better model and delete the old one"). Blobs another model also uses are
    kept. A model Settings still uses isn't deleted unless forced — pick its
    replacement in Settings → Model first.
    """
    manifest = _find_manifest(MODELS_DIR, name)
    if manifest is None:
        print(f"[X] {name} isn't in {MODELS_DIR}.\n"
              f"    In there: {', '.join(local_models()) or 'nothing'}\n"
              f"    If it's in Ollama's own folder instead: ollama rm {name}")
        return 1
    in_use = [m for m in _configured_models() if m.lower() == name.lower()]
    if in_use and not force:
        print(f"[!] Settings still uses {name}. Choose the new model in Settings → Model, save,\n"
              f"    then run this again (or add --force to delete it anyway).")
        return 1
    freed, finished = _remove_from(MODELS_DIR, manifest)
    if not finished:
        print(f"[!] Part of {name} is still in use — close Prometheus (and Ollama), then run this again.")
        return 1
    print(f"[OK] {name} deleted ({freed / 1e6:,.0f} MB freed)")
    return 0


def status() -> int:
    """For the debug log: everything that decides whether the models load."""
    exe = find_ollama()
    print(f"Ollama program:     {exe or 'NOT FOUND'}")
    print(f"Models folder:      {MODELS_DIR}")
    names = local_models()
    print(f"Models in it:       {', '.join(names) or 'none'}")
    for name in names:
        m = _find_manifest(MODELS_DIR, name)
        missing = [d for d in _digests(m) if not _blob_path(MODELS_DIR, d)] if m else []
        if missing:
            print(f"  [X] {name}: {len(missing)} file(s) missing from models\\blobs")
    wanted = _configured_models()
    gone = [n for n in wanted if n not in names]
    if gone:
        print(f"  [!] Settings use {', '.join(gone)} — not in the models folder")
    for port in PORTS:
        url = f"http://127.0.0.1:{port}"
        if answering(url, timeout=0.5):
            print(f"Port {port}:         an Ollama is running — "
                  + ("ours (has these models)" if serves_ours(url) else "NOT ours (other models; skipped)"))
    for line in gpu_report():
        print(line)
    choice = gpu_choice()
    if choice:
        route = {"gpu": "graphics card found by Ollama itself", "vulkan": "graphics card through Vulkan",
                 "cpu": "processor only (no card route worked)"}.get(choice.get("how"), choice.get("how"))
        print(f"This PC ({_machine()}): {route} — {choice.get('found', '')}, checked {choice.get('checked', '')}")
    try:
        libs = sorted(p.name for p in (PROJECT_DIR / "ollama" / "lib" / "ollama").iterdir() if p.is_dir())
        if libs:
            print(f"Card support in app\\ollama: {', '.join(libs)}")
    except OSError:
        pass
    left = orphans(_ollama_processes())
    if left:
        print(f"Left behind:        {len(left)} model runner(s) from a closed Prometheus, holding memory "
              "(cleared when Prometheus next starts): " + ", ".join(str(p["pid"]) for p in left[:8]))
    try:
        tail = SERVE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
        if tail:
            print("Last lines of logs\\ollama_serve.log (our Ollama's own output, last start):")
            for line in tail:
                print("  " + line[:200])
    except OSError:
        pass
    return 0


# ── Fetching Ollama itself (a new computer's first-launch setup) ─────────────────────
#
# Ollama's own builds from its GitHub releases, unpacked into app/ollama — the same place
# tools/make_portable.py copies an installed one to, and where find_ollama() looks first.
# Every graphics card's libraries come with it (CUDA and Vulkan), like make_portable keeps.

RELEASES = "https://github.com/ollama/ollama/releases/latest/download/"
ARCHIVES = {("nt", "amd64"): "ollama-windows-amd64.zip", ("nt", "arm64"): "ollama-windows-arm64.zip",
            ("linux", "amd64"): "ollama-linux-amd64.tar.zst", ("linux", "arm64"): "ollama-linux-arm64.tar.zst",
            ("darwin", "amd64"): "ollama-darwin.tgz", ("darwin", "arm64"): "ollama-darwin.tgz"}
SIZES = {"ollama-windows-amd64.zip": "about 1.8 GB", "ollama-windows-arm64.zip": "about 1.8 GB",
         "ollama-linux-amd64.tar.zst": "about 1.7 GB", "ollama-linux-arm64.tar.zst": "about 1.7 GB",
         "ollama-darwin.tgz": "about 0.2 GB"}


def archive_name() -> str:
    """Ollama's download for this computer ("" if there isn't one)."""
    import platform
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "amd64" if machine in ("amd64", "x86_64") else ""
    system = "nt" if os.name == "nt" else sys.platform if sys.platform in ("darwin",) else \
        "linux" if sys.platform.startswith("linux") else ""
    return ARCHIVES.get((system, arch), "")


def unpack(archive: Path, into: Path) -> None:
    """
    zip (Windows), tgz (macOS) or tar.zst (Linux: Python can't read zstd before 3.14,
    so tar --zstd, or the zstandard package when it's there).
    """
    import tarfile
    import zipfile
    into.mkdir(parents=True, exist_ok=True)
    name = archive.name
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(into)
    elif name.endswith((".tgz", ".tar.gz")):
        with tarfile.open(archive, "r:gz") as t:
            t.extractall(into, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(into)
    elif name.endswith(".tar.zst"):
        try:
            import zstandard
            with open(archive, "rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as plain, \
                    tarfile.open(fileobj=plain, mode="r|") as t:
                t.extractall(into, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(into)
        except ImportError:
            from core.app import quiet
            done = subprocess.run(["tar", "--zstd", "-xf", str(archive), "-C", str(into)],
                                  capture_output=True, text=True, **quiet.tool())
            if done.returncode:
                raise RuntimeError("couldn't unpack it — install zstd (e.g. sudo apt install zstd) "
                                   f"and try again ({done.stderr.strip()[:120]})")
    else:
        raise RuntimeError(f"don't know how to unpack {name}")


def download_ollama() -> int:
    """
    Step 1: which file (this computer's system and processor)
    Step 2: download it beside the app (resumes if cut off — core/app/fetch.py)
    Step 3: unpack into ollama.new/, check the program is in it, then swap it in as
            ollama/ (an older copy is moved aside first and removed after)
    Step 4: delete the download
    """
    from core.app import fetch
    name = archive_name()
    if not name:
        print("[X] Ollama has no download for this computer — get it from ollama.com/download")
        return 1
    have = find_ollama()
    if have and str(PROJECT_DIR / "ollama") in have:
        print(f"[OK] Ollama is already here: {have}")
        return 0
    folder = PROJECT_DIR / "downloads"
    archive = folder / name
    print(f"Downloading Ollama ({SIZES.get(name, '')}) — it carries on if the connection drops")
    try:
        fetch.download(RELEASES + name, archive, what="Ollama")
    except fetch.FetchError as e:
        print(f"[X] {e}")
        return 1
    print("Unpacking Ollama…")
    fresh, old, target = PROJECT_DIR / "ollama.new", PROJECT_DIR / "ollama.old", PROJECT_DIR / "ollama"
    shutil.rmtree(fresh, ignore_errors=True)
    try:
        unpack(archive, fresh)
    except (RuntimeError, OSError, Exception) as e:
        shutil.rmtree(fresh, ignore_errors=True)
        print(f"[X] {e}")
        return 1
    exe = next((p for p in (fresh / "ollama.exe", fresh / "bin" / "ollama", fresh / "ollama") if p.is_file()), None)
    if exe is None:
        shutil.rmtree(fresh, ignore_errors=True)
        print("[X] the download didn't have the ollama program in it")
        return 1
    if os.name != "nt":
        exe.chmod(exe.stat().st_mode | 0o111)
    if target.exists():
        shutil.rmtree(old, ignore_errors=True)
        target.rename(old)
    fresh.rename(target)
    shutil.rmtree(old, ignore_errors=True)
    archive.unlink(missing_ok=True)
    try:
        folder.rmdir()
    except OSError:
        pass
    print(f"[OK] Ollama is ready: {target}")
    return 0


def main(argv: List[str]) -> int:
    """
    python -m core.ai.ollama_local --move [NAME…]   move models into prometheus/models
    python -m core.ai.ollama_local --pull NAME      download one there
    python -m core.ai.ollama_local --remove NAME    delete one from there (not one Settings uses)
    python -m core.ai.ollama_local --has NAME       exit code 0 if it's there
    python -m core.ai.ollama_local --find           which ollama program (exit 1 if none)
    python -m core.ai.ollama_local --download       fetch Ollama itself into app/ollama (new computers)
    python -m core.ai.ollama_local --get-missing    download the models Settings uses that aren't here
    python -m core.ai.ollama_local --cli ARGS…      the ollama command on Prometheus's copy + models
    python -m core.ai.ollama_local --list           what's there
    python -m core.ai.ollama_local --status         which Ollama, which models, what's running
    """
    if not argv or argv[0] in ("-h", "--help"):
        print(main.__doc__)
        return 0
    if argv[0] == "--move":
        names = argv[1:] or _configured_models()
        ok = all([move_model(n) for n in names])
        return 0 if ok else 1
    if argv[0] == "--has" and len(argv) > 1:
        return 0 if _find_manifest(MODELS_DIR, argv[1]) else 1
    if argv[0] == "--pull" and len(argv) > 1:
        return pull(argv[1])
    if argv[0] == "--cli":
        return run_cli(argv[1:])
    if argv[0] == "--find":
        return find_program()
    if argv[0] == "--download":
        return download_ollama()
    if argv[0] == "--get-missing":
        return get_missing()
    if argv[0] == "--remove" and len(argv) > 1:
        return remove(argv[1], force="--force" in argv[2:])
    if argv[0] == "--list":
        for name in local_models():
            print(name)
        return 0
    if argv[0] == "--status":
        return status()
    print(main.__doc__)
    return 1


if __name__ == "__main__":
    os.chdir(PROJECT_DIR)
    sys.exit(main(sys.argv[1:]))
