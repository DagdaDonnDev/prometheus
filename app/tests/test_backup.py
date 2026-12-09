"""
core/you/backup.py — backups as zips (owner's card, 2026-12-03: memory/backups was 1.0 GB of
30 plain copies), old folders converted, and a good file never mistaken for a broken one.
"""

import json
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path


class TestBackups(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        Path("memory").mkdir()
        big = {f"hash{i}": {"file": f"knowledge_base/wikipedia/article_{i}.txt", "source": f"article_{i}",
                            "domain": "wikipedia", "chunks": 3} for i in range(20000)}
        Path("memory/processed_sources.json").write_text(json.dumps(big), encoding="utf-8")
        Path("memory/tabs.json").write_text(json.dumps({"tabs": [{"history": [
            {"role": "assistant", "content": "Boil it — 1 minute; Árainn, 東京"}]}]}, ensure_ascii=False),
            encoding="utf-8")
        Path("memory/user_memory.json").write_text(json.dumps({"user": {"day_count": 4}}), encoding="utf-8")

    def tearDown(self):
        os.chdir(self.old)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_backup_is_one_small_zip_and_restores(self):
        from core.you.backup import BackupManager, BACKUP_DIR
        b = BackupManager()
        self.assertTrue(b.backup("test"))
        zips = list(BACKUP_DIR.glob("backup_*.zip"))
        self.assertEqual(len(zips), 1)
        plain = sum(Path(f).stat().st_size for f in ("memory/processed_sources.json", "memory/tabs.json"))
        self.assertLess(zips[0].stat().st_size, plain / 5)                # JSON squeezes well
        info = b.list_backups()[0]
        self.assertEqual((info["label"], info["day"]), ("test", 4))
        Path("memory/tabs.json").write_text("broken {", encoding="utf-8")
        self.assertFalse(b.verify_primary_files()[0])
        self.assertTrue(b.restore_latest())
        self.assertIn("Árainn", Path("memory/tabs.json").read_text(encoding="utf-8"))

    def test_old_folders_become_zips(self):
        from core.you import backup as bk
        for i in range(3):
            folder = bk.BACKUP_DIR / f"backup_2026-11-0{i + 1}_10-00-00"
            folder.mkdir(parents=True)
            shutil.copy("memory/tabs.json", folder / "tabs.json")
            (folder / "manifest.json").write_text(json.dumps({"timestamp": "x", "day": 1}))
        b = bk.BackupManager()
        self.assertEqual(len(b.list_backups()), 3)                        # older folders still listed
        b.backup()
        names = sorted(p.name for p in bk.BACKUP_DIR.iterdir())
        self.assertTrue(all(n.endswith(".zip") for n in names), names)   # folders converted
        with zipfile.ZipFile(bk.BACKUP_DIR / "backup_2026-11-02_10-00-00.zip") as z:
            self.assertIn("tabs.json", z.namelist())

    def test_one_a_day_and_none_when_nothing_changed(self):
        """Owner, 2026-12-09: "too aggressive with making backups"."""
        from core.you import backup as bk
        b = bk.BackupManager()
        b.backup("day4")
        b.backup("day4")                                                  # closed again, nothing changed
        self.assertEqual(len(list(bk.BACKUP_DIR.glob("*.zip"))), 1)
        Path("memory/user_memory.json").write_text(json.dumps({"user": {"day_count": 5}}))
        import time
        time.sleep(1.1)                                                   # a new name (seconds)
        b.backup("day5")                                                  # changed, same day → replaces
        zips = list(bk.BACKUP_DIR.glob("*.zip"))
        self.assertEqual(len(zips), 1)
        self.assertIn("day5", zips[0].name)
        b.backup("pre_tab_reset")                                         # a reset's backup is always made
        self.assertEqual(len(list(bk.BACKUP_DIR.glob("*.zip"))), 2)

    def test_kept_last_week_daily_then_weekly(self):
        from datetime import date, timedelta
        from core.you import backup as bk
        bk.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        today = date(2026, 12, 9)
        for d in range(60):                                               # two a day for 60 days
            day = today - timedelta(days=d)
            for hour in ("09", "21"):
                (bk.BACKUP_DIR / f"backup_{day:%Y-%m-%d}_{hour}-00-00_day1.zip").write_bytes(b"")
        for i in range(8):
            (bk.BACKUP_DIR / f"backup_2026-10-0{i + 1}_08-00-00_pre_tab_reset.zip").write_bytes(b"")
        bk.BackupManager()._prune()
        left = sorted(p.name for p in bk.BACKUP_DIR.iterdir())
        daily = [n for n in left if "pre_" not in n]
        self.assertEqual(len(daily), bk.KEEP_DAYS + bk.KEEP_WEEKS)
        self.assertIn("backup_2026-12-09_21-00-00_day1.zip", daily)      # the newest of a day
        self.assertNotIn("backup_2026-12-09_09-00-00_day1.zip", daily)
        self.assertEqual(len([n for n in left if "pre_" in n]), bk.KEEP_RESETS)

    def test_old_chats_go_in_and_come_back(self):
        from core.you import backup as bk
        chat = bk.CHATS_DIR / "survival" / "c1.json"
        chat.parent.mkdir(parents=True)
        chat.write_text('{"id": "c1", "history": []}', encoding="utf-8")
        b = bk.BackupManager()
        b.backup()
        chat.unlink()
        self.assertTrue(b.restore_latest())
        self.assertTrue(chat.exists())

    def test_good_files_with_any_letters_are_never_called_broken(self):
        from core.you.backup import BackupManager
        ok, broken = BackupManager().verify_primary_files()
        self.assertTrue(ok, broken)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
