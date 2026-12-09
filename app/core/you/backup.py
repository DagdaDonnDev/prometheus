"""
Automatic Backup System
========================
Backs up memory and chats when the app closes — at most ONE a day — and
before any reset. Each backup is one zip (memory/backups/backup_<time>.zip).
Auto-restores if primary files are corrupted.

How many (owner, 2026-12-09: "too aggressive with making backups" — every
close made one, 30 kept, so a few restarts pushed out last week's):
    - nothing changed since the last backup → none is made
    - closing again the same day → that day's backup is replaced
    - kept: the last 7 days, then one a week for 4 more weeks,
      plus the last 5 taken before a reset ("pre_…")

Why zips (2026-12-03): processed_sources.json lists every imported file — with
the Simple English Wikipedia that's 100,000+ entries — and 30 plain copies of
it came to ~1 GB on the owner's card. JSON compresses about tenfold. Older
backup folders are still read, and turned into zips when the next backup runs.
"""

import hashlib
import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional


MEMORY_DIR   = Path("memory")
BACKUP_DIR   = Path("memory/backups")
KEEP_DAYS    = 7          # newest days with a backup, one each
KEEP_WEEKS   = 4          # then the newest of each earlier week
KEEP_RESETS  = 5          # backups taken before a reset
CHATS_DIR    = Path("memory/chats")     # old chats, one file each (core/you/tabs.py)

# Files to back up
BACKUP_TARGETS = [
    "memory/user_memory.json",
    "memory/tabs.json",
    "memory/config.json",
    "memory/processed_sources.json",
    "memory/training/graph.json",      # Training Path learning (v22)
]


class BackupManager:

    def __init__(self):
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _files() -> list:
        """(file on disk, name in the zip): the memory files, then every old chat."""
        out = [(Path(t), Path(t).name) for t in BACKUP_TARGETS if Path(t).exists()]
        if CHATS_DIR.is_dir():
            for f in sorted(CHATS_DIR.rglob("*.json")):
                out.append((f, "chats/" + f.relative_to(CHATS_DIR).as_posix()))
        return out

    @staticmethod
    def _digest(files) -> str:
        """One fingerprint of everything backed up — the same when nothing changed."""
        h = hashlib.sha1()
        for path, name in files:
            h.update(name.encode("utf-8"))
            try:
                h.update(path.read_bytes())
            except OSError:
                pass
        return h.hexdigest()

    def backup(self, label: Optional[str] = None) -> bool:
        """
        Back up all memory files into one zip.
        Called on app close and before any reset ("pre_…" labels).
        Step 1: what's there now, and its fingerprint
        Step 2: a closing backup is skipped when nothing changed since the last
                one; a reset's backup is always made
        Step 3: write the zip; a closing backup replaces one already made today
        Step 4: tidy up (old folders → zips, keep the ones the rules above say)
        Returns True if a backup was made (or wasn't needed).
        """
        now = datetime.now()
        timestamp = now.strftime("%Y-%m-%d_%H-%M-%S")
        safety = bool(label and label.startswith("pre_"))
        tag = f"_{label}" if label else ""
        dest = BACKUP_DIR / f"backup_{timestamp}{tag}.zip"
        try:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            # Step 1
            files = self._files()
            if not files:
                return False
            digest = self._digest(files)
            # Step 2
            routine = [b for b in self._list_backups() if not self._is_safety(b)]
            if not safety and routine and self._manifest(routine[-1]).get("digest") == digest:
                return True
            # Step 3
            part = dest.with_suffix(".zip.saving")
            with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for src, name in files:
                    z.write(src, name)
                z.writestr("manifest.json", json.dumps({
                    "timestamp": timestamp, "label": label, "files": len(files),
                    "day": self._get_current_day(), "digest": digest,
                }, indent=2))
            part.replace(dest)
            if not safety:
                for old in routine:
                    if self._date_of(old) == now.date():
                        self._delete(old)
            # Step 4
            self._compact_old_folders()
            self._prune()
            return True
        except Exception:
            return False

    # ── Reading a backup (a zip, or an older folder) ───────────────────────

    @staticmethod
    def _read(backup: Path, name: str) -> Optional[bytes]:
        try:
            if backup.suffix == ".zip":
                with zipfile.ZipFile(backup) as z:
                    return z.read(name) if name in z.namelist() else None
            f = backup / name
            return f.read_bytes() if f.exists() else None
        except Exception:
            return None

    def _restore(self, backup: Path) -> bool:
        try:
            for target in BACKUP_TARGETS:
                data = self._read(backup, Path(target).name)
                if data is not None:
                    Path(target).parent.mkdir(parents=True, exist_ok=True)
                    Path(target).write_bytes(data)
            # The old chats (zips from 2026-12-09 on carry them as chats/…)
            if backup.suffix == ".zip":
                with zipfile.ZipFile(backup) as z:
                    for name in z.namelist():
                        if name.startswith("chats/") and name.endswith(".json") and ".." not in name:
                            out = CHATS_DIR / name[len("chats/"):]
                            out.parent.mkdir(parents=True, exist_ok=True)
                            out.write_bytes(z.read(name))
            return True
        except Exception:
            return False

    def _manifest(self, backup: Path) -> dict:
        raw = self._read(backup, "manifest.json")
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return {}

    @staticmethod
    def _is_safety(backup: Path) -> bool:
        """Taken before a reset (its name ends _pre_…)."""
        return "_pre_" in backup.name

    @staticmethod
    def _date_of(backup: Path):
        """The day in its name: backup_2026-12-09_10-00-00… → 2026-12-09 (None if odd)."""
        try:
            return datetime.strptime(backup.name[len("backup_"):len("backup_") + 10], "%Y-%m-%d").date()
        except ValueError:
            return None

    @staticmethod
    def _delete(backup: Path):
        try:
            if backup.is_dir():
                shutil.rmtree(backup)
            else:
                backup.unlink()
        except Exception:
            pass

    def restore_latest(self) -> bool:
        """
        Restore from most recent backup.
        Called automatically if primary files fail to load.
        """
        backups = self._list_backups()
        return self._restore(backups[-1]) if backups else False

    def list_backups(self) -> list:
        """Return list of backup info dicts for display."""
        result = []
        for backup in reversed(self._list_backups()):  # newest first
            raw = self._read(backup, "manifest.json")
            if raw is None:
                continue
            try:
                manifest = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            result.append({
                "folder": str(backup),
                "timestamp": manifest.get("timestamp", "unknown"),
                "day": manifest.get("day", "?"),
                "label": manifest.get("label", ""),
                "files": manifest.get("files", 0),
            })
        return result

    def restore_from(self, folder_path: str) -> bool:
        """Restore from a specific backup (zip or folder)."""
        backup = Path(folder_path)
        return self._restore(backup) if backup.exists() else False

    def verify_primary_files(self) -> tuple:
        """
        Check if primary files are valid JSON.
        Returns (all_ok: bool, broken_files: list)
        """
        broken = []
        for target in BACKUP_TARGETS:
            path = Path(target)
            if not path.exists():
                continue
            try:
                # As UTF-8 always: Windows' default (cp1252) can't read every
                # character in a chat, and a good file must never look broken —
                # that would restore an older backup over it
                json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                broken.append(target)
        return len(broken) == 0, broken

    def _list_backups(self) -> list:
        """Backups (zips and older folders), oldest first."""
        if not BACKUP_DIR.exists():
            return []
        found = [d for d in BACKUP_DIR.iterdir()
                 if d.name.startswith("backup_") and (d.is_dir() or d.suffix == ".zip")]
        return sorted(found, key=lambda d: d.name.replace(".zip", ""))

    def _compact_old_folders(self):
        """Older backups were folders of plain copies: zip them (same name + .zip)."""
        for folder in [d for d in BACKUP_DIR.iterdir() if d.is_dir() and d.name.startswith("backup_")]:
            dest = folder.with_name(folder.name + ".zip")
            try:
                part = dest.with_suffix(".zip.saving")
                with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                    for f in folder.iterdir():
                        if f.is_file():
                            z.write(f, f.name)
                part.replace(dest)
                shutil.rmtree(folder)
            except Exception:
                pass

    def _prune(self):
        """
        Keep:  the newest backup of each of the last KEEP_DAYS days that have one,
               then the newest of each week for KEEP_WEEKS weeks before those,
               and the newest KEEP_RESETS taken before a reset.
        Everything else goes (oldest first, so a crash mid-way loses nothing new).
        """
        backups = self._list_backups()                       # oldest first
        keep = set()
        resets = [b for b in backups if self._is_safety(b)]
        keep.update(b.name for b in resets[-KEEP_RESETS:])
        days, weeks = [], []
        for b in reversed([b for b in backups if not self._is_safety(b)]):   # newest first
            day = self._date_of(b)
            if day is None:
                keep.add(b.name)                            # can't tell its age — leave it
                continue
            if day in days:
                continue
            if len(days) < KEEP_DAYS:
                days.append(day)
                keep.add(b.name)
                continue
            week = day.isocalendar()[:2]
            if week in weeks or len(weeks) >= KEEP_WEEKS:
                continue
            if days and week == days[-1].isocalendar()[:2]:
                continue                                    # that week already has a kept day
            weeks.append(week)
            keep.add(b.name)
        for b in backups:
            if b.name not in keep:
                self._delete(b)

    def _get_current_day(self) -> int:
        """Read current day from memory file."""
        try:
            memory_path = Path("memory/user_memory.json")
            if memory_path.exists():
                data = json.loads(memory_path.read_text(encoding="utf-8"))
                return data.get("user", {}).get("day_count", 1)
        except Exception:
            pass
        return 1

    def get_backup_size_mb(self) -> float:
        """Total size of all backups in MB."""
        if not BACKUP_DIR.exists():
            return 0.0
        total = sum(f.stat().st_size for f in BACKUP_DIR.rglob("*") if f.is_file())
        return total / 1024 / 1024
