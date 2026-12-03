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

    def test_old_folders_become_zips_and_only_thirty_are_kept(self):
        from core.you import backup as bk
        for i in range(3):
            folder = bk.BACKUP_DIR / f"backup_2026-11-0{i + 1}_10-00-00"
            folder.mkdir(parents=True)
            shutil.copy("memory/tabs.json", folder / "tabs.json")
            (folder / "manifest.json").write_text(json.dumps({"timestamp": "x", "day": 1}))
        b = bk.BackupManager()
        self.assertEqual(len(b.list_backups()), 3)                        # older folders still listed
        with unittest.mock.patch.object(bk, "MAX_BACKUPS", 3):
            b.backup()
        names = sorted(p.name for p in bk.BACKUP_DIR.iterdir())
        self.assertTrue(all(n.endswith(".zip") for n in names), names)   # folders converted
        self.assertEqual(len(names), 3)                                   # the oldest went
        self.assertNotIn("backup_2026-11-01_10-00-00.zip", names)
        with zipfile.ZipFile(bk.BACKUP_DIR / "backup_2026-11-02_10-00-00.zip") as z:
            self.assertIn("tabs.json", z.namelist())

    def test_good_files_with_any_letters_are_never_called_broken(self):
        from core.you.backup import BackupManager
        ok, broken = BackupManager().verify_primary_files()
        self.assertTrue(ok, broken)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
