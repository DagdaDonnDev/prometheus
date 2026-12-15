"""
Downloading one big file, resumably — the first-launch setup's Ollama download and
anything else that can be cut off half way. Standard library only.

Step 1: what's already there (<name>.part) is kept; the server is asked for the rest
        (an HTTP Range). A server that ignores the range sends it all again → start over.
Step 2: written in 1 MB pieces, a percent line printed every percent (the setup screen
        and Settings › This copy read those lines for their progress bars).
Step 3: a lost connection is tried again (TRIES times, waiting longer each time),
        carrying on from where it got to.
Step 4: finished → <name>.part becomes <name>.
"""

import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

PIECE = 1 << 20
TRIES = 6
USER_AGENT = "Prometheus-setup/1.0"


class FetchError(Exception):
    pass


def _say(line: str):
    print(line, flush=True)


def size_of(url: str, timeout: float = 30) -> int:
    """The file's size from the server (0 if it won't say)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            whole = r.headers.get("Content-Range", "").rsplit("/", 1)
            if len(whole) == 2 and whole[1].isdigit():
                return int(whole[1])
            return int(r.headers.get("Content-Length") or 0)
    except (urllib.error.URLError, OSError, ValueError):
        return 0


def download(url: str, dest: Path, what: str = "", say: Callable[[str], None] = _say,
             stop: Optional[Callable[[], bool]] = None, timeout: float = 60) -> Path:
    """Fetch url into dest (resuming dest.part). Returns dest; raises FetchError."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    what = what or dest.name
    total = 0
    for attempt in range(TRIES):
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                if have and r.status != 206:                # the server sent the whole file again
                    have = 0
                length = int(r.headers.get("Content-Length") or 0)
                total = have + length if length else total
                if have and total:
                    say(f"Carrying on from {have / 1e6:,.0f} MB of {total / 1e6:,.0f} MB")
                shown = -1
                with open(part, "ab" if have else "wb") as out:
                    while True:
                        if stop is not None and stop():
                            raise FetchError("stopped")
                        piece = r.read(PIECE)
                        if not piece:
                            break
                        out.write(piece)
                        have += len(piece)
                        if total:
                            pct = int(have * 100 / total)
                            if pct != shown:
                                shown = pct
                                say(f"{what}: {have / 1e6:,.0f} of {total / 1e6:,.0f} MB — {pct}%")
            if total and have < total:
                raise OSError(f"the connection ended at {have:,} of {total:,} bytes")
            os.replace(part, dest)
            return dest
        except urllib.error.HTTPError as e:
            if e.code == 416 and part.exists():             # already have it all
                os.replace(part, dest)
                return dest
            if e.code in (404, 403, 410):
                raise FetchError(f"{what}: the server said {e.code} ({url})")
            problem = f"the server said {e.code}"
        except FetchError:
            raise
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            problem = str(getattr(e, "reason", e))
        wait = min(60, 5 * 2 ** attempt)
        say(f"{what}: {problem} — trying again in {wait} s")
        for _ in range(wait):
            if stop is not None and stop():
                raise FetchError("stopped")
            time.sleep(1)
    raise FetchError(f"{what}: gave up after {TRIES} tries (the part fetched so far is kept)")


if __name__ == "__main__":                                   # python -m core.app.fetch URL FILE
    try:
        download(sys.argv[1], Path(sys.argv[2]))
    except FetchError as e:
        _say(f"[X] {e}")
        sys.exit(1)
