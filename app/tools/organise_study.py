"""
One-time move (owner, 2026-12-10): study notes into one folder per subject.

Before, every note sat in knowledge_base/study/pages/ with each subject's
index beside it; now each subject has its own folder:

    knowledge_base/study/<Subject>/<Subject> (index).md
    knowledge_base/study/<Subject>/<Page>.md

Run by "Move study notes.bat" in the top folder (or: python tools/organise_study.py).

Step 1: move the notes and indexes; the study list follows (core/library/study.organise)
Step 2: the Obsidian copy the same way (if a vault is set in Settings)
Step 3: tell the library where the notes are now (tools/ingest.py --source study),
        so searches and answers find them in their new folders
Safe to run again: it only moves what isn't where it belongs.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))


def main() -> int:
    from core.library import study
    from core.app.config import Config

    # Step 1 + 2
    vault = None
    try:
        cfg = Config.load()
        path = (getattr(cfg, "obsidian_vault", "") or "").strip()
        vault = Path(path) if path and Path(path).is_dir() else None
    except Exception:
        pass
    if not study.STATE.exists():
        print("Nothing to move: no study notes yet (Library > Study a topic makes them).")
        return 0
    print("Moving study notes into one folder per subject…")
    done = study.organise(study.KB_SHELF, study.STATE, vault)
    print(f"  {done['moved']} note(s) moved, {done['indexes']} subject index(es) moved")
    if vault:
        print(f"  Obsidian: {done['copied']} file(s) copied to {vault / 'Prometheus' / 'Study'}")
    else:
        print("  (no Obsidian vault set — nothing to copy there)")
    for subject in study.topics():
        folder = study.topic_dir(study.KB_SHELF, subject["topic"])
        print(f"  {subject['topic']}: {folder}")

    # Step 3
    if not done["moved"] and not done["indexes"]:
        print("Everything was already in place.")
        return 0
    print("\nTelling the library where they are now…")
    code = subprocess.call([sys.executable, "-u", "tools/ingest.py", "--source", "study"])
    if code != 0:
        print("The library update didn't finish — run it again, or Settings > This copy > Import them.")
        return code
    print("\nDone. This file and \"Move study notes.bat\" can be deleted now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
