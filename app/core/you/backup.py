"""
Automatic Backup System
========================
Silently backs up memory and tab history on every close.
Keeps the last 30 backups, each as ONE zip (memory/backups/backup_<time>.zip).
Auto-restores if primary files are corrupted.

Why zips (2026-12-03): processed_sources.json lists every imported file — with
the Simple English Wikipedia that's 100,000+ entries — and 30 plain copies of
it came to ~1 GB on the owner's card. JSON compresses about tenfold. Older
backup folders are still read, and turned into zips when the next backup runs.
"""

import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional


MEMORY_DIR   = Path("memory")
BACKUP_DIR   = Path("memory/backups")
MAX_BACKUPS  = 30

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

    def backup(self, label: Optional[str] = None) -> bool:
        """
        Back up all memory files into one zip.
        Called automatically on app close (and before any reset).
        Returns True if backup succeeded.
        """
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        tag = f"_{label}" if label else ""
        dest = BACKUP_DIR / f"backup_{timestamp}{tag}.zip"
        try:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            files = [Path(t) for t in BACKUP_TARGETS if Path(t).exists()]
            if not files:
                return False
            part = dest.with_suffix(".zip.saving")
            with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for src in files:
                    z.write(src, src.name)
                z.writestr("manifest.json", json.dumps({
                    "timestamp": timestamp, "label": label, "files": len(files),
                    "day": self._get_current_day(),
                }, indent=2))
            part.replace(dest)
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
            return True
        except Exception:
            return False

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
        """Remove oldest backups beyond MAX_BACKUPS."""
        backups = self._list_backups()
        while len(backups) > MAX_BACKUPS:
            oldest = backups.pop(0)
            try:
                if oldest.is_dir():
                    shutil.rmtree(oldest)
                else:
                    oldest.unlink()
            except Exception:
                pass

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
