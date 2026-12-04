"""
Putting a freshly built file in place of the old one — on Windows too.

Windows won't replace a file another program has open (owner, 2026-12-04:
"PermissionError: [WinError 5] Access is denied: 'memory\\library_search.building'
-> 'memory\\library_search.sqlite'" — the import ran while Prometheus had the
library index open). Linux and macOS don't mind.

    swap_in(tmp, target)       Step 1: replace, trying a few times (antivirus and
                               search indexers hold files for a moment).
                               Step 2: still blocked → the new file waits beside
                               the old one as "<name>.next"; returns False.
    finish_pending(folders)    Step 3: at start, before anything opens them, each
                               waiting ".next" file takes its place.
    pending(target)            where a waiting file for `target` would be
"""

import os
import time
from pathlib import Path
from typing import Iterable, List

NEXT = ".next"


def pending(target: Path) -> Path:
    target = Path(target)
    return target.with_name(target.name + NEXT)


def swap_in(tmp: Path, target: Path, tries: int = 8, wait: float = 0.25) -> bool:
    """True = in place now; False = waiting as <target>.next until the next start."""
    tmp, target = Path(tmp), Path(target)
    for i in range(tries):
        try:
            os.replace(tmp, target)
            stale = pending(target)
            if stale.exists():
                try:
                    stale.unlink()            # an older waiting copy is out of date now
                except OSError:
                    pass
            return True
        except PermissionError:
            if i < tries - 1:
                time.sleep(wait)
    nxt = pending(target)
    os.replace(tmp, nxt)                       # nobody has this one open
    return False


def finish_pending(folders: Iterable[Path]) -> List[Path]:
    """Every waiting ".next" file in these folders (not below) takes its place. Returns
    the files now in place; one still blocked stays waiting for the next start."""
    done = []
    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        for nxt in folder.glob("*" + NEXT):
            target = nxt.with_name(nxt.name[:-len(NEXT)])
            try:
                os.replace(nxt, target)
                done.append(target)
            except OSError:
                pass
    return done


WAITING_NOTE = ("Built — but Prometheus has the old copy open right now, so the new one waits beside it "
                "and takes over the next time Prometheus starts.")
