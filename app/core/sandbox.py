"""
The sandboxed code interpreter (owner's spec, 2026-12-04: "Prometheus is not a
sysadmin; Prometheus is an analyst"). No Qt — ui/workers.SandboxWorker runs it
on a thread; the chat shows the code first (ask before running).

Only by request: the window uses it when Code mode (the </> button) is on, or
when a message plainly asks for a calculation / script / data parse AND the
setting "Allow Prometheus to write and test code" is ticked. Normal chat never
touches it, so answers stay as fast as before.

How a run is contained
  Every run      a separate Python process (-I: no user packages, no environment
                 variables), working folder memory/sandbox/ (emptied before and
                 after), stdin closed, 5 s (10 s when it uses numpy/pandas/sympy),
                 output capped.
  Inside it      (sandbox_runner, written next to the code):
                 - the code's own imports go through an allow-list (math,
                   statistics, datetime, json, csv, re … numpy, pandas, sympy);
                   os, sys, subprocess, socket, shutil, pathlib … are refused
                 - an audit hook (it can't be removed once set) refuses, for the
                   code AND the libraries it calls: starting programs, network
                   connections, ctypes, deleting/renaming outside the folder,
                   opening files outside the folder or Python itself, and writing
                   anything but output.* files in the folder
  The OS         Linux/macOS: memory capped (RLIMIT_AS 512 MB), no core files,
                 files ≤ 20 MB; Linux with `unshare` also takes the network away.
                 Windows: a job object — 512 MB, one process only, killed with us.
                 Docker (an image already on this machine — it can't be
                 downloaded offline) or firejail, when there, wrap all of it:
                 --network none, --memory 512m, --pids-limit 64.

A Python-level guard alone can be got round by someone determined; the audit
hook and the OS limits are what make it safe for what a small model writes.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from core.app import quiet

PROJECT_DIR = Path(__file__).resolve().parent.parent
SANDBOX_DIR = PROJECT_DIR / "memory" / "sandbox"
RESULTS_DIR = PROJECT_DIR / "memory" / "sandbox_results"
TIME_LIMIT = 5.0                 # seconds (the spec)
HEAVY_TIME = 10.0                # numpy / pandas / sympy take a while to load on a Pi
MEMORY_MB = 512
MAX_OUTPUT = 12000               # characters of printed output kept
HEAVY = ("numpy", "pandas", "sympy")
DOCKER_IMAGE = "python:3.12-alpine"

# What the code itself may import (top-level names)
ALLOWED = sorted({
    "math", "cmath", "statistics", "datetime", "time", "calendar", "json", "csv", "re",
    "random", "fractions", "decimal", "itertools", "functools", "collections", "string",
    "textwrap", "operator", "heapq", "bisect", "dataclasses", "typing", "enum", "copy",
    "pprint", "numbers", "array", "struct", "hashlib", "base64", "uuid", "io", "zoneinfo",
    "numpy", "pandas", "sympy",
})
NETWORK = {"socket", "_socket", "ssl", "http", "urllib", "urllib3", "requests", "ftplib", "smtplib",
           "poplib", "imaplib", "telnetlib", "xmlrpc", "asyncio", "selectors", "select", "webbrowser"}

# The spec's tool definition, for when the speaker is given the app's tools
# (roadmap item 6). Today the code is asked for in plain text (CODE_SYSTEM) —
# that works with every model, small ones included.
EXECUTE_PYTHON_TOOL = {
    "type": "function",
    "function": {
        "name": "execute_python",
        "description": "Execute Python code to perform calculations, parse local data (CSV/JSON), or "
                       "test logic. Do not attempt to read files outside the sandbox.",
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "The Python code to run."},
                "reasoning": {"type": "string", "description": "A brief explanation of what this code "
                                                               "does, shown to the user before execution."},
            },
            "required": ["code"],
        },
    },
}

# Plain words for each way a run can end (the spec's "Failure Modes & Visibility")
SAYS = {
    "timeout": "The code took too long and was stopped.",
    "memory": "The code used too much memory and was stopped.",
    "network": "Network access is disabled in the sandbox.",
    "blocked": "The sandbox stopped something the code isn't allowed to do.",
    "error": "The code stopped with an error.",
}


@dataclass
class Result:
    ok: bool
    output: str = ""                       # what it printed
    error: str = ""                        # the error (last lines of the traceback)
    kind: str = "ok"                       # ok | error | timeout | memory | network | blocked
    seconds: float = 0.0
    how: str = "process"                   # docker | firejail | process, no network | process
    files: Dict[str, str] = field(default_factory=dict)    # output files kept: name → path

    def says(self) -> str:
        """One plain line for the chat."""
        if self.ok:
            where = {"docker": " in Docker", "firejail": " in firejail",
                     "process, no network": ", no network"}.get(self.how, "")
            return f"Ran in the sandbox{where} — {self.seconds:.1f} s."
        return SAYS.get(self.kind, SAYS["error"]) + (f" {self.error}" if self.kind in ("error", "blocked") else "")

    def for_model(self) -> str:
        """What the speaker is told about the run."""
        if self.ok:
            out = self.output.strip() or "(it printed nothing)"
            extra = "".join(f"\nIt wrote {n}." for n in self.files)
            return f"The code ran. It printed:\n{out}{extra}"
        return f"The code failed: {SAYS.get(self.kind, '')} {self.error}".strip()


# ── Asking the model for code ────────────────────────────────────────────────

CODE_SYSTEM = (
    "You write a short Python 3 program that answers the person's question, and nothing else.\n"
    "Reply in exactly this form:\n"
    "REASONING: <one plain sentence: what the code works out>\n"
    "```python\n<the code>\n```\n"
    "Rules: print() the answer with its units. Use only these modules: "
    + ", ".join(m for m in ALLOWED if m not in ("io", "uuid", "hashlib", "base64")) +
    ". No os, sys, subprocess, files or network. If the question gives a file, it is input.csv "
    "(or input.json) in the current folder; to hand a table back, write output.csv. "
    "Put the numbers from their question in variables at the top. Keep it under 40 lines."
)

def code_system(style: str = "procedural") -> str:
    """CODE_SYSTEM plus how the code should look: the style's rules and a small example
    (core/code_styles.py — Settings › Model › Code it writes, or asked for in the message)."""
    from core import code_styles
    return CODE_SYSTEM + "\n" + code_styles.instructions(style)


FIX_NOTE = ("Your code failed with this error:\n{error}\n"
            "Write the corrected program, in the same form (REASONING line, then the ```python block).")


def code_note(record: Dict, code_chars: int = 1500, output_chars: int = 500) -> str:
    """
    An answer worked out with code, as the model sees it in later turns (owner,
    2026-12-08: "retrace its steps easier"): the program and what it printed go
    with the reply, so "now do it for 20 m" or "why 0.88?" starts from them.
    """
    if not record or not record.get("code"):
        return ""
    code = record["code"].strip()
    if len(code) > code_chars:
        code = code[:code_chars] + "\n# … (cut)"
    out = (record.get("output") or "").strip() or "(nothing)"
    if len(out) > output_chars:
        out = out[:output_chars] + " …"
    return f"\n\n[Worked out by running this program:\n```python\n{code}\n```\nIt printed: {out}]"


def last_program(history: List[Dict], within: int = 8) -> Dict:
    """The newest answer worked out with code in the last few messages ({} if none)."""
    for m in reversed(history[-within:]):
        if m.get("role") == "assistant" and m.get("code"):
            return m["code"]
    return {}


def parse_reply(text: str):
    """(reasoning, code) from the model's reply; code "" when there's no program in it."""
    text = text or ""
    reasoning = ""
    m = re.search(r"REASONING\s*:\s*(.+)", text, re.I)
    if m:
        reasoning = m.group(1).strip().strip("`")
    block = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S | re.I)
    if block:
        code = block.group(1)
    else:
        # A reply that's only code (some small models drop the fence)
        lines = [ln for ln in text.splitlines() if not re.match(r"\s*REASONING\s*:", ln, re.I)]
        code = "\n".join(lines) if any(re.search(r"\bprint\s*\(", ln) for ln in lines) else ""
    return reasoning, code.strip("\n")


# ── When to use it (only when asked) ─────────────────────────────────────────

_ASKS = re.compile(
    r"\b(calculate|calculation|compute|simulate|simulation|cross[- ]?reference|"
    r"write (?:a |me a )?(?:python )?(?:script|program|code)|run (?:some |this |the )?code|"
    r"use (?:the )?sandbox|in python|parse (?:this|the|my)|work it out exactly|"
    r"voltage drop|wire gauge|dead reckoning)\b", re.I)
_FILES = re.compile(r"\b[\w-]+\.(csv|json|tsv)\b", re.I)


def wants_code(text: str) -> bool:
    """
    The fast path: does the message plainly ask for something computed? (Words
    like "calculate", "simulate", "write a script", or a .csv/.json file.)
    Maths symbols alone don't count — "2-3 people" isn't a calculation.
    """
    return bool(_ASKS.search(text or "") or _FILES.search(text or ""))


def find_input(text: str, roots: List[Path] = None):
    """
    A .csv / .json / .tsv file named in the message ("analyse
    personal_docs/water_log.csv") → (path, its first lines) or (None, "").
    Looked for as written (a full path, or from the app folder), then by name in
    memory/personal_docs/ and memory/. Only that one file is copied in.
    """
    m = re.search(r"[\w./\\:-]*?([\w-]+\.(csv|json|tsv))\b", text or "", re.I)
    if not m:
        return None, ""
    written, name = m.group(0), m.group(1)
    roots = roots or [PROJECT_DIR / "memory" / "personal_docs", PROJECT_DIR / "memory"]
    tries = [Path(written), PROJECT_DIR / written]
    for root in roots:
        if root.is_dir():
            tries += sorted(root.rglob(name))
    for p in tries:
        try:
            if p.is_file():
                with open(p, encoding="utf-8", errors="replace") as f:
                    head = "".join(f.readline() for _ in range(4))
                return p, head.strip()
        except OSError:
            continue
    return None, ""


# ── The runner (written into the sandbox, runs inside the child process) ─────

RUNNER = r'''
import builtins, os, sys, io

HERE = os.path.realpath(os.getcwd())
WRITE_ANY = %(write_any)r          # an app (core/apps.py): any file in its own folder
# Helper modules the allowed ones load for themselves (datetime.strptime imports _strptime
# through the code's own __import__ — refused, every date parse failed). Not importable by
# name from an app: the static check (core/apps.check_code) only knows the public list.
ALLOWED = set(%(allowed)r) | {"_strptime", "_datetime", "_pydatetime", "_decimal", "_pydecimal", "_json",
                             "_csv", "_heapq", "_bisect", "_random", "_statistics", "_collections_abc",
                             "_sqlite3", "_locale", "locale", "encodings", "unicodedata", "_string"}
NETWORK = set(%(network)r)
HEAVY = %(heavy)r
CODE = open("code.py", encoding="utf-8").read()

# Step 1: the big libraries the code names are loaded first (their own imports
# are free; only the code's imports go through the allow-list)
for name in HEAVY:
    if name in CODE:
        try:
            __import__(name)
            if name == "pandas":
                import pandas.io.common, pandas.io.parsers  # noqa: F401 (read_csv's parts)
        except Exception:
            pass

READ_ROOTS = {os.path.realpath(p) for p in [sys.prefix, sys.base_prefix, sys.exec_prefix,
                                            os.path.dirname(os.__file__)] + [p for p in sys.path if p]}
READ_ROOTS.discard(HERE)


def _inside(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _where(p):
    if isinstance(p, bytes):
        p = p.decode(errors="replace")
    return os.path.realpath(os.path.join(HERE, str(p)))


# Step 2: the audit hook — for everything that runs from here on, libraries too
STOP = ("os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.kill",
        "os.killpg", "subprocess.Popen", "pty.spawn", "os.startfile", "webbrowser.open",
        "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
        "socket.gethostbyaddr", "socket.sendto", "socket.sendmsg", "urllib.Request",
        "ctypes.dlopen", "ctypes.dlsym", "ctypes.call_function", "ctypes.cdata",
        "os.chmod", "os.chown", "os.link", "os.symlink", "os.truncate", "winreg.",
        "sys.setrecursionlimit", "os.putenv", "os.unsetenv", "os.chdir", "shutil.")
MOVES = ("os.remove", "os.rmdir", "os.rename", "os.mkdir")


def _guard(event, args):
    if event.startswith(STOP):
        if event.startswith(("socket.", "urllib.")):
            raise PermissionError("Network access is disabled in the sandbox.")
        raise PermissionError(f"blocked by the sandbox: {event}")
    if event == "open":
        path, mode, flags = (list(args) + [None, None, 0])[:3]
        if isinstance(path, int) or path is None:
            return
        where = _where(path)
        writing = (mode and any(c in mode for c in "wax+")) or (flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)
        if _inside(where, HERE):
            name = os.path.basename(where)
            if writing and not (WRITE_ANY or name.startswith("output")):
                raise PermissionError("Only output files (output.csv, output.json, output.txt) can be written.")
            if name in ("code.py", "sandbox_runner.py", "tool.py", "meta.json"):
                raise PermissionError("That file isn't for the code to open.")
            return
        if writing or not any(_inside(where, r) for r in READ_ROOTS):
            raise PermissionError("Only files in the sandbox folder can be opened (input.csv, output.csv …).")
    elif event.startswith(MOVES) or event in ("os.listdir", "os.scandir"):
        target = args[0] if args else "."
        if target is None:
            target = "."
        if isinstance(target, int):
            return
        if not _inside(_where(target), HERE) and event not in ("os.listdir", "os.scandir"):
            raise PermissionError(f"blocked by the sandbox: {event} outside its folder")
        if event in ("os.listdir", "os.scandir"):
            where = _where(target)
            if not (_inside(where, HERE) or any(_inside(where, r) for r in READ_ROOTS)):
                raise PermissionError("Only the sandbox folder can be listed.")
    elif event == "sqlite3.connect":
        db = args[0] if args else ""
        if str(db) not in (":memory:", "") and not _inside(_where(db), HERE):
            raise PermissionError("Only a database in the sandbox folder can be opened.")


sys.addaudithook(_guard)


# Step 3: the code's own imports — the allow-list
_real_import = builtins.__import__


def _import(name, globals=None, locals=None, fromlist=(), level=0):
    top = name.split(".")[0]
    if level:
        raise ImportError("Relative imports aren't available in the sandbox.")
    if top in NETWORK:
        raise ImportError("Network access is disabled in the sandbox.")
    if top not in ALLOWED:
        raise ImportError(f"'{top}' isn't available in the sandbox. Allowed: " + ", ".join(sorted(ALLOWED)))
    return _real_import(name, globals, locals, fromlist, level)


safe = dict(vars(builtins))
for name in ("exec", "eval", "compile", "breakpoint", "input", "exit", "quit", "help", "__loader__"):
    safe.pop(name, None)
safe["__import__"] = _import

# Step 4: run it
%(tail)s'''


# Step 4 for a one-off run: the code, once
CODE_TAIL = r'''try:
    exec(compile(CODE, "your code", "exec"), {"__name__": "__sandbox__", "__builtins__": safe})
except SystemExit:
    pass
except MemoryError:
    sys.stderr.write("MemoryError: the code used too much memory\n")
    sys.exit(3)
except BaseException:
    import traceback
    lines = traceback.format_exc().splitlines()
    keep = [lines[0]] + [ln for ln in lines[1:] if "sandbox_runner.py" not in ln] if lines else []
    sys.stderr.write("\n".join(keep) + "\n")
    sys.exit(1)
'''


def runner_source(allowed=None, tail: str = None, write_any: bool = False) -> str:
    """The runner: the guards, then `tail` (a one-off run, or an app's loop — core/apps.py)."""
    return RUNNER % {"allowed": sorted(allowed or ALLOWED), "network": sorted(NETWORK), "heavy": HEAVY,
                     "write_any": bool(write_any), "tail": tail if tail is not None else CODE_TAIL}


# ── Running it ───────────────────────────────────────────────────────────────

def python_program() -> str:
    """The Python that runs the code: this one (the portable one when there is one)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        return str(exe.parent / "python.exe")
    return str(exe)


def _clean(folder: Path):
    """Empty the sandbox folder (and make it)."""
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)


_unshare_ok: Optional[bool] = None


def _can_unshare() -> bool:
    """Linux: can we start a process with no network (a user namespace of its own)?"""
    global _unshare_ok
    if _unshare_ok is None:
        _unshare_ok = False
        if sys.platform.startswith("linux") and shutil.which("unshare"):
            try:
                r = subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5, **quiet.tool())
                _unshare_ok = r.returncode == 0
            except Exception:
                pass
    return _unshare_ok


def _docker_ready(image: str) -> bool:
    """Docker with the image already here (offline: it can't be downloaded)."""
    if not shutil.which("docker"):
        return False
    try:
        r = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=8,
                           **quiet.tool())
        return r.returncode == 0
    except Exception:
        return False


def command(folder: Path, how: str, image: str = DOCKER_IMAGE) -> List[str]:
    """The command line for each way of running it (tested separately)."""
    inner = ["-I", "-B", "sandbox_runner.py"]
    if how == "docker":
        return ["docker", "run", "--rm", "-i", "--network", "none", f"--memory={MEMORY_MB}m",
                "--pids-limit", "64", "--read-only", "--tmpfs", "/tmp", "-v", f"{folder}:/work",
                "-w", "/work", image, "python"] + inner
    if how == "firejail":
        return ["firejail", "--quiet", "--noprofile", "--net=none", f"--rlimit-as={MEMORY_MB * 2 ** 20}",
                f"--whitelist={folder}", python_program()] + inner
    if how == "process, no network":
        return ["unshare", "-rn", python_program()] + inner
    return [python_program()] + inner


def choose_how(use_docker: bool = True) -> str:
    if use_docker and _docker_ready(DOCKER_IMAGE):
        return "docker"
    if sys.platform.startswith("linux") and shutil.which("firejail"):
        return "firejail"
    if _can_unshare():
        return "process, no network"
    return "process"


def _limits():
    """POSIX: memory, core files and file size, set in the child before it starts."""
    import resource
    mb = MEMORY_MB * 2 ** 20
    for limit, value in ((resource.RLIMIT_AS, mb), (resource.RLIMIT_CORE, 0),
                         (resource.RLIMIT_FSIZE, 20 * 2 ** 20)):
        try:
            resource.setrlimit(limit, (value, value))
        except (ValueError, OSError):
            pass


def _windows_job(proc) -> object:
    """Windows: 512 MB, one process only, killed when we close it. None if it can't."""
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
            return None
        info = _Extended()
        # KILL_ON_JOB_CLOSE | PROCESS_MEMORY | ACTIVE_PROCESS | DIE_ON_UNHANDLED_EXCEPTION
        info.Basic.LimitFlags = 0x2000 | 0x100 | 0x8 | 0x400
        info.Basic.ActiveProcessLimit = 1
        info.ProcessMemoryLimit = MEMORY_MB * 2 ** 20
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        if not k32.AssignProcessToJobObject(job, int(proc._handle)):
            return None
        return job
    except Exception:
        return None


def _kind(code: int, err: str) -> str:
    if "Network access is disabled" in err:
        return "network"
    if "MemoryError" in err or code in (3, -9, 137):
        return "memory"
    if "blocked by the sandbox" in err or "isn't available in the sandbox" in err or \
            "can be opened" in err or "can be written" in err or "can be listed" in err:
        return "blocked"
    return "error"


def _short(err: str, lines: int = 6) -> str:
    """The end of a traceback: where it failed and why."""
    rows = [r for r in err.strip().splitlines() if r.strip()]
    return "\n".join(rows[-lines:])


def run(code: str, inputs: Dict[str, str] = None, time_limit: float = None, how: str = None,
        folder: Path = None, keep_dir: Path = None) -> Result:
    """
    Run code in the sandbox.

    Step 1: empty the folder; write the runner, the code and copies of any
            input files (inputs = {"input.csv": "<path on this computer>"})
    Step 2: start it the safest way this machine has (choose_how)
    Step 3: wait — past the time limit the whole thing is killed
    Step 4: read what it printed; output.* files are copied to
            memory/sandbox_results/<time>/ and the folder is emptied again
    """
    folder = Path(folder) if folder else SANDBOX_DIR
    keep_dir = Path(keep_dir) if keep_dir else RESULTS_DIR
    how = how or choose_how()
    if time_limit is None:
        time_limit = HEAVY_TIME if any(h in code for h in HEAVY) else TIME_LIMIT

    # Step 1
    _clean(folder)
    (folder / "sandbox_runner.py").write_text(runner_source(), encoding="utf-8")
    (folder / "code.py").write_text(code, encoding="utf-8")
    for name, src in (inputs or {}).items():
        safe_name = re.sub(r"[^\w.-]", "_", Path(name).name) or "input.csv"
        shutil.copy2(src, folder / safe_name)

    # Step 2
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "OPENBLAS_NUM_THREADS": "1",
           "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "PYTHONHASHSEED": "0"}
    for keep in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "LANG"):        # Windows needs SYSTEMROOT to start
        if os.environ.get(keep):
            env[keep] = os.environ[keep]
    kwargs = dict(cwd=str(folder), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                  stderr=subprocess.PIPE, env=env)
    if os.name != "nt" and how in ("process", "process, no network"):
        kwargs["preexec_fn"] = _limits
        kwargs["start_new_session"] = True
    started = time.monotonic()
    try:
        proc = subprocess.Popen(command(folder, how), **kwargs, **quiet.tool())   # no window on Windows
    except OSError as e:
        _clean(folder)
        return Result(False, error=f"couldn't start Python: {e}", kind="error", how=how)
    job = _windows_job(proc) if os.name == "nt" else None

    # Step 3
    try:
        out, err = proc.communicate(timeout=time_limit)
        timed_out = False
    except subprocess.TimeoutExpired:
        _kill(proc)
        out, err = proc.communicate()
        timed_out = True
    seconds = time.monotonic() - started
    if job is not None:
        try:
            import ctypes
            ctypes.WinDLL("kernel32").CloseHandle(job)
        except Exception:
            pass
    out = (out or b"").decode("utf-8", "replace")
    err = (err or b"").decode("utf-8", "replace")
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT] + f"\n… (cut: it printed {len(out):,} characters)"

    # Step 4
    files = {}
    for f in sorted(folder.glob("output*")):
        if f.is_file():
            dest = keep_dir / time.strftime("%Y-%m-%d_%H-%M-%S")
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest / f.name)
            files[f.name] = str(dest / f.name)
    _clean(folder)

    if timed_out:
        return Result(False, out, "", "timeout", seconds, how, files)
    if proc.returncode == 0:
        return Result(True, out, "", "ok", seconds, how, files)
    kind = _kind(proc.returncode, err)
    if kind == "memory" and not err.strip():
        err = "MemoryError"
    return Result(False, out, _short(err), kind, seconds, how, files)


def _kill(proc):
    """The process and anything it managed to start."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
        else:
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


_how_words: Optional[str] = None


def what_it_runs_in() -> str:
    """For Settings: how runs are contained on this computer (asked once —
    Docker can take seconds to answer)."""
    global _how_words
    if _how_words is not None:
        return _how_words
    how = choose_how()
    words = {
        "docker": "Docker, no network, 512 MB",
        "firejail": "firejail, no network, 512 MB",
        "process, no network": "its own Python process, no network, 512 MB",
        "process": ("its own Python process, 512 MB, one process only" if os.name == "nt"
                    else "its own Python process, 512 MB"),
    }[how]
    _how_words = words
    return words
