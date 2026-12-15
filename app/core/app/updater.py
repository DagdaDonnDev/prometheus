"""
Updating Prometheus from GitHub, when there's an internet connection
(owner, 2026-12-04: "check for updates and it will update itself, i.e.
auto close, pull and then reopen"). No Qt here.

Only the code changes: chats, memory, models, the map, downloaded books and
Wikipedia are all git-ignored, so an update never touches them.

    check()          → what's new (online only when asked)
    start(sha, pid)  → a helper process waits for Prometheus to close,
                       brings the code to that version, installs any new
                       packages, opens Prometheus again
    undo             → the same, back to the version before the last update

Works without git installed: dulwich (a small pure-Python git, in
requirements.txt) is used first; the git program if dulwich isn't there.

The helper:  python -m core.app.updater --apply SHA [--wait PID] [--restart]
             python -m core.app.updater --undo [--wait PID] [--restart]
             python -m core.app.updater --check
"""

import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from core.app.paths import PROJECT_DIR

REPO_URL = "https://github.com/DagdaDonnDev/prometheus"
BRANCH = "main"
STATE = PROJECT_DIR / "memory" / "update_state.json"
LOG = PROJECT_DIR / "logs" / "update.log"


def top_dir() -> Optional[Path]:
    """The folder holding .git (the prometheus folder, above app/), or None."""
    for d in (PROJECT_DIR.parent, PROJECT_DIR):
        if (d / ".git").exists():
            return d
    return None


def repo_url(top: Path = None) -> str:
    """Where updates come from: the clone's own "origin", else the project's address."""
    top = top or top_dir()
    try:
        lines = (top / ".git" / "config").read_text(encoding="utf-8").splitlines()
        inside = False
        for line in lines:
            s = line.strip()
            if s.startswith("["):
                inside = s.replace(" ", "") in ('[remote"origin"]',)
            elif inside and s.startswith("url"):
                url = s.split("=", 1)[1].strip()
                if url.startswith("http"):
                    return url
    except (OSError, AttributeError, IndexError):
        pass
    return REPO_URL


def repo_url_for_adopt() -> str:
    """The clone's own origin when there is one, else the project's address."""
    return repo_url() if top_dir() is not None else REPO_URL


def online(url: str = "https://github.com", timeout: float = 5) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Prometheus-update"})
        urllib.request.urlopen(req, timeout=timeout).close()
        return True
    except Exception as e:
        return getattr(e, "code", None) is not None          # an HTTP answer is still a connection


# ── Two ways to talk to git ─────────────────────────────────────────────────

class _Dulwich:
    name = "dulwich"

    def __init__(self, top: Path):
        from dulwich.repo import Repo
        self.top = top
        self.repo = Repo(str(top))

    def fetch(self, url: str, branch: str) -> str:
        from dulwich import porcelain
        result = porcelain.fetch(self.repo, url, quiet=True, errstream=io.BytesIO(), outstream=io.StringIO())
        sha = result.refs.get(f"refs/heads/{branch}".encode())
        if not sha:
            raise RuntimeError(f"no branch '{branch}' at {url}")
        return sha.decode()

    def head(self) -> str:
        return self.repo.head().decode()

    def log(self, new: str, old: str) -> List[str]:
        out = []
        for entry in self.repo.get_walker(include=[new.encode()], exclude=[old.encode()]):
            msg = entry.commit.message.decode("utf-8", "replace").strip().splitlines()
            out.append(msg[0] if msg else "")
        return out

    def changed(self) -> List[str]:
        from dulwich import porcelain
        st = porcelain.status(self.repo, untracked_files="no")
        paths = set(st.unstaged)
        for kind in ("add", "delete", "modify"):
            paths.update(st.staged.get(kind, []))
        return sorted(p.decode() if isinstance(p, bytes) else p for p in paths)

    def reset(self, sha: str):
        from dulwich import porcelain
        porcelain.reset(self.repo, "hard", sha.encode())

    def file_at(self, sha: str, path: str) -> Optional[bytes]:
        from dulwich.object_store import tree_lookup_path
        try:
            _, blob = tree_lookup_path(self.repo.__getitem__, self.repo[sha.encode()].tree, path.encode())
            return self.repo[blob].data
        except KeyError:
            return None


class _GitProgram:
    name = "git"

    def __init__(self, top: Path):
        if not shutil.which("git"):
            raise RuntimeError("git isn't installed")
        self.top = top

    def _run(self, *args, binary=False) -> str:
        from core.app import quiet
        out = subprocess.run(["git", "-C", str(self.top), *args], capture_output=True, timeout=600,
                             **quiet.tool())
        if out.returncode:
            raise RuntimeError(out.stderr.decode("utf-8", "replace").strip()[-300:])
        return out.stdout if binary else out.stdout.decode("utf-8", "replace")

    def fetch(self, url, branch):
        self._run("fetch", "--quiet", url, branch)
        return self._run("rev-parse", "FETCH_HEAD").strip()

    def head(self):
        return self._run("rev-parse", "HEAD").strip()

    def log(self, new, old):
        return [s for s in self._run("log", "--format=%s", f"{old}..{new}").splitlines() if s.strip()]

    def changed(self):
        return sorted(line[3:].strip() for line in self._run("status", "--porcelain", "--untracked-files=no")
                      .splitlines() if line.strip())

    def reset(self, sha):
        self._run("reset", "--hard", sha)

    def file_at(self, sha, path):
        try:
            return self._run("show", f"{sha}:{path}", binary=True)
        except RuntimeError:
            return None


def _backend(top: Path):
    try:
        return _Dulwich(top)
    except ImportError:
        return _GitProgram(top)


# ── Checking ────────────────────────────────────────────────────────────────

@dataclass
class Check:
    ok: bool = False
    current: str = ""
    latest: str = ""
    changes: List[str] = field(default_factory=list)     # commit messages, newest first (--check only)
    commits: int = 0                                      # commits behind (what decides "available")
    edited: List[str] = field(default_factory=list)      # code files changed on this copy
    error: str = ""
    how: str = ""

    @property
    def available(self) -> bool:
        return self.ok and self.latest != self.current and self.commits > 0


def check(top: Path = None, url: str = None, branch: str = BRANCH) -> Check:
    """
    Step 1: is this copy a git folder, and is there a connection?
    Step 2: fetch the latest version (code only, a few MB)
    Step 3: what's new since this copy's version, and which code files were edited here
    """
    top = top or top_dir()
    if top is None or not (Path(top) / ".git").exists():
        return Check(error="This copy has no .git folder, so it can't update itself.")
    url = url or repo_url(top)
    if url.startswith("http") and not online(url):
        return Check(error="No internet connection.")
    try:
        g = _backend(top)
        latest = g.fetch(url, branch)
        current = g.head()
        commits = g.log(latest, current) if latest != current else []
        # The window shows only how many (owner, 2026-12-04: "just show the amount of
        # updates" — the commit messages say little); the messages are kept for --check
        return Check(ok=True, current=current, latest=latest, changes=commits, edited=g.changed(), how=g.name,
                     commits=len(commits))
    except Exception as e:
        return Check(error=f"Couldn't check for updates: {e}")


# ── Applying ────────────────────────────────────────────────────────────────

def _log(text: str):
    try:
        LOG.parent.mkdir(exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")
    except OSError:
        pass


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(data: dict):
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def _backup_edited(top: Path, paths: List[str]) -> str:
    """Code files edited on this copy → one zip in memory/backups before they're replaced."""
    if not paths:
        return ""
    dest = PROJECT_DIR / "memory" / "backups" / f"code_before_update_{datetime.now():%Y-%m-%d_%H-%M-%S}.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths:
            f = top / p
            if f.is_file():
                z.write(f, p)
    return str(dest)


def apply(sha: str, top: Path = None, url: str = None, undo: bool = False) -> dict:
    """
    Bring the code to `sha` (fetched by check(); fetched again if needed).
    Step 1: edited code files → backup zip
    Step 2: the code becomes that version exactly (your own files are untouched)
    Step 3: new or changed packages (requirements.txt) → installed
    The result goes in memory/update_state.json: the window shows it once,
    and `undo_to` is the version to go back to (none after an undo).
    """
    top = top or top_dir()
    state = read_state()
    result = dict(state, time=f"{datetime.now():%Y-%m-%d %H:%M}", shown=False, undo=undo)
    try:
        if top is None:
            raise RuntimeError("no .git folder")
        g = _backend(top)
        current = g.head()
        try:
            changes = g.log(sha, current)
        except Exception:                                     # not fetched yet
            g.fetch(url or repo_url(top), BRANCH)
            changes = g.log(sha, current)
        # A copy that came as a release zip and was just made updatable (adopt): its files
        # are the release's own, so nothing of the owner's to keep — no backup that once
        backup = "" if state.get("adopted") and not state.get("now") else _backup_edited(top, g.changed())
        old_reqs = g.file_at(current, "app/requirements.txt")
        new_reqs = g.file_at(sha, "app/requirements.txt")
        _log(f"{'undo' if undo else 'update'} {current[:8]} → {sha[:8]} ({len(changes)} changes, by {g.name})"
             + (f"; edited files saved to {backup}" if backup else ""))
        g.reset(sha)
        _bat_line_ends(top)
        result.update(ok=True, error="", came_from=current, now=sha, changes=len(changes), backup=backup,
                      undo_to="" if undo else current,
                      packages=bool(new_reqs is not None and old_reqs != new_reqs))
        if result["packages"]:
            result["packages_ok"] = install_packages()
    except Exception as e:
        _log(f"failed: {e}")
        result.update(ok=False, error=str(e))                 # undo_to stays as it was
    _write_state(result)
    return result


def _bat_line_ends(top: Path):
    """Batch files need Windows line endings (cmd misreads labels and goto with bare LF);
    .gitattributes says so, but dulwich may write them as stored (LF)."""
    for f in list(Path(top).glob("*.bat")) + list((Path(top) / "app").glob("*.bat")):
        try:
            data = f.read_bytes()
            if b"\n" in data.replace(b"\r\n", b""):
                f.write_bytes(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        except OSError:
            pass


# ── A release copy made updatable ───────────────────────────────────────────

def adopt(top: Path = None, url: str = REPO_URL, branch: str = BRANCH, say=print) -> dict:
    """
    A copy unzipped from a release (tools/make_release.py) has no .git, so the daily
    check can't update it. This makes it a git copy without git installed (dulwich):
      Step 1: .git made in the Prometheus folder, the project fetched into it (code
              and its history, a few MB)
      Step 2: this copy is marked as the version the zip was made from (app/release.json),
              its index built from the files as they are — nothing on disk is touched,
              so it's safe while Prometheus runs
      Step 3: how many updates there are since; they go in when Prometheus restarts
              (start(sha): a helper waits for the window to close, applies, reopens)
    A copy that already has .git only does step 3.
    """
    top = Path(top or PROJECT_DIR.parent)
    made = False
    if not (top / ".git").exists():
        from dulwich import porcelain
        from dulwich.index import Index, index_entry_from_stat
        from dulwich.object_store import iter_tree_contents
        from dulwich.repo import Repo
        say("Making this copy updatable — fetching the project from GitHub…")
        repo = Repo.init(str(top))
        made = True
        try:
            got = porcelain.fetch(repo, url, quiet=True, errstream=io.BytesIO(), outstream=io.StringIO())
            latest = got.refs.get(f"refs/heads/{branch}".encode())
            if not latest:
                raise RuntimeError(f"no branch '{branch}' at {url}")
            try:
                release = json.loads((top / "app" / "release.json").read_text(encoding="utf-8")).get("commit", "")
            except (OSError, ValueError):
                release = ""
            base = release.encode() if release and release.encode() in repo.object_store else latest
            repo.refs[f"refs/heads/{branch}".encode()] = base
            repo.refs.set_symbolic_ref(b"HEAD", f"refs/heads/{branch}".encode())
            repo.refs[f"refs/remotes/origin/{branch}".encode()] = latest
            config = repo.get_config()
            config.set((b"remote", b"origin"), b"url", url.encode())
            config.set((b"remote", b"origin"), b"fetch", b"+refs/heads/*:refs/remotes/origin/*")
            config.write_to_path()
            index = Index(repo.index_path(), read=False)
            for entry in iter_tree_contents(repo.object_store, repo[base].tree):
                f = top / entry.path.decode("utf-8")
                if f.is_file():
                    index[entry.path] = index_entry_from_stat(os.lstat(f), entry.sha, entry.mode)
            index.write()
            say(f"This copy is version {base.decode()[:7]}" + (" (from the release it came in)" if release else ""))
        except Exception as e:
            shutil.rmtree(top / ".git", ignore_errors=True)        # all or nothing
            return {"ok": False, "error": f"Couldn't make this copy updatable: {e}"}
    c = check(top, url)
    if not c.ok:
        return {"ok": False, "error": c.error}
    state = read_state()
    if made:
        state.update(adopted=True)
        state.pop("now", None)
    state.update(waiting=c.commits, latest=c.latest)
    _write_state(state)
    say(f"{c.commits} update{'s' if c.commits != 1 else ''} since this copy was made — "
        "put in when Prometheus restarts" if c.available else "Prometheus is up to date.")
    return {"ok": True, "commits": c.commits, "latest": c.latest, "current": c.current}


def undo_target() -> str:
    """The version the last update came from ('' when there's nothing to undo)."""
    return read_state().get("undo_to", "")


# ── Once a day ──────────────────────────────────────────────────────────────

def due_today() -> bool:
    """Not checked yet today (owner: "check when the app has an internet
    connection for the first time each day")."""
    return read_state().get("checked_on") != datetime.now().strftime("%Y-%m-%d")


def remember_check(c: Check):
    """Today's check is done (only when it actually reached GitHub), and what it found."""
    if not c.ok:
        return
    state = read_state()
    state.update(checked_on=datetime.now().strftime("%Y-%m-%d"), latest=c.latest,
                 waiting=c.commits if c.available else 0)
    _write_state(state)


def install_packages() -> bool:
    """New packages for the new version: into the portable Python (on a stick) or this one."""
    portable = Path(sys.prefix).resolve().as_posix().lower().startswith(
        (PROJECT_DIR / "runtime").resolve().as_posix().lower())
    try:
        if portable:
            from tools import make_portable
            exe = Path(sys.prefix) / "python.exe"
            return make_portable._install_packages(exe if exe.exists() else Path(sys.executable))
        from core.app import quiet
        code = subprocess.call([sys.executable, "-m", "pip", "install", "--prefer-binary", "-r",
                                str(PROJECT_DIR / "requirements.txt")], **quiet.tool())
        return code == 0
    except Exception as e:
        _log(f"packages: {e}")
        return False


# ── The helper process: wait, apply, reopen ───────────────────────────────

def _wait_for(pid: int, timeout: float = 120):
    """Until that process has ended (Prometheus closing and saving)."""
    end = time.time() + timeout
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, pid)              # SYNCHRONIZE
        if h:
            k32.WaitForSingleObject(h, int(timeout * 1000))
            k32.CloseHandle(h)
        return
    while time.time() < end:
        try:
            os.kill(pid, 0)
            stat = Path(f"/proc/{pid}/stat")
            if stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                return                                        # ended; only its exit code is left
        except OSError:
            return
        time.sleep(0.3)


def relaunch():
    """Open Prometheus again: Prometheus.exe on Windows, else main.py."""
    from core.app import quiet
    exe = PROJECT_DIR.parent / "Prometheus.exe"
    if os.name == "nt" and exe.exists():
        subprocess.Popen([str(exe)], cwd=str(exe.parent), close_fds=True, **quiet.tool())
        return
    python = Path(sys.executable)
    windowed = python.with_name("pythonw.exe")
    subprocess.Popen([str(windowed if windowed.exists() else python), "main.py"], cwd=str(PROJECT_DIR),
                     close_fds=True, start_new_session=os.name != "nt", **quiet.tool())


def start(sha: str = "", pid: int = None, undo: bool = False, restart_only: bool = False) -> bool:
    """
    From the window: the helper takes over; the window closes itself next.
    restart_only: no update, just open Prometheus again once this one has
    closed (its own Ollama stopped, everything saved).
    """
    from core.app import quiet
    args = [sys.executable, "-m", "core.app.updater"]
    if not restart_only:
        args += ["--undo"] if undo else ["--apply", sha]
    args += ["--wait", str(pid or os.getpid()), "--restart"]
    # Windows: no window, and on its own (it outlives the window that started it)
    flags = (quiet.tool().get("creationflags", 0) | 0x00000008 | 0x00000200) if os.name == "nt" else 0
    try:
        subprocess.Popen(args, cwd=str(PROJECT_DIR), close_fds=True, start_new_session=os.name != "nt",
                         creationflags=flags)
        return True
    except OSError as e:
        _log(f"couldn't start the helper: {e}")
        return False


def main(argv: List[str]) -> int:
    if "--adopt" in argv:                     # the first-launch setup's "Prometheus itself" row
        result = adopt(url=argv[argv.index("--url") + 1] if "--url" in argv else repo_url_for_adopt())
        if not result["ok"]:
            print(f"[X] {result['error']}")
        return 0 if result["ok"] else 1
    if "--check" in argv:
        c = check()
        if c.error:
            print(c.error)
            return 1
        print("Up to date." if not c.available else f"{len(c.changes)} change(s):\n  " + "\n  ".join(c.changes))
        return 0
    if "--wait" in argv:
        _wait_for(int(argv[argv.index("--wait") + 1]))
    if "--apply" not in argv and "--undo" not in argv:
        # Just open it again once this one has closed (Settings › This copy,
        # after a download the running app can't pick up by itself)
        if "--restart" in argv:
            relaunch()
        return 0
    if "--undo" in argv:
        target = undo_target()
        result = apply(target, undo=True) if target else {"ok": False, "error": "nothing to undo"}
    else:
        result = apply(argv[argv.index("--apply") + 1])
    print(json.dumps(result, indent=2))
    if "--restart" in argv:
        relaunch()
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    os.chdir(PROJECT_DIR)
    if str(PROJECT_DIR) not in sys.path:
        sys.path.insert(0, str(PROJECT_DIR))
    sys.exit(main(sys.argv[1:]))
