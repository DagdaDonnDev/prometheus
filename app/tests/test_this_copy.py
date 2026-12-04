"""Settings › This copy: what's here, what's missing, and the button that gets it."""

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.app import inventory


class TestInventory(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_requirements_are_read_plainly(self):
        (self.root / "requirements.txt").write_text(
            "# UI\nPySide6-Essentials>=6.6.0   # Qt\nrequests>=2.31\n\nnumpy\nlxml[html]>=4\n", encoding="utf-8")
        self.assertEqual(inventory.requirement_names(self.root / "requirements.txt"),
                         ["PySide6-Essentials", "requests", "numpy", "lxml"])
        self.assertTrue(inventory.installed("numpy"))
        self.assertFalse(inventory.installed("no-such-package-here"))

    def test_an_empty_map_folder_offers_every_part(self):
        items = {i.name: i for i in inventory.map_items(self.root)}
        self.assertEqual(items["Towns and places"].job.args, ["tools/bootstrap_map.py", "--only", "places"])
        self.assertEqual(items["Hills and mountains (heights)"].state, inventory.MISSING)
        self.assertIsNone(items["Close-up paths and streams (your area)"].job)        # no location yet
        with_point = {i.name: i for i in inventory.map_items(self.root, point=(53.07, -4.08))}
        self.assertEqual(with_point["Close-up paths and streams (your area)"].job.args[-2:],
                         ["--area", "53.0700,-4.0800"])
        self.assertTrue(all(i.job.online for i in items.values() if i.job))

    def test_landmarks_are_counted(self):
        (self.root / "map").mkdir()
        db = sqlite3.connect(self.root / "map" / "locations.db")
        db.execute("CREATE TABLE locations (id INTEGER PRIMARY KEY, name TEXT, lat REAL, lon REAL, feature TEXT, "
                   "country TEXT, population INTEGER, elevation INTEGER, timezone TEXT)")
        db.executemany("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)",
                       [(1, "Cork", 51.9, -8.5, "PPLA2", "IE", 190000, 0, ""),
                        (2, "Spring", 52, -9, "SPNG", "IE", 0, 0, ""),
                        (3, "Carrauntoohil", 52, -9.7, "PK", "IE", 0, 1038, "")])
        db.commit()
        db.close()
        items = {i.name: i for i in inventory.map_items(self.root)}
        self.assertEqual(items["Towns and places"].detail, "1 towns")
        self.assertEqual(items["Natural landmarks"].state, inventory.OK)
        self.assertTrue(items["Natural landmarks"].detail.startswith("2 springs"))

    def test_books_not_imported_yet(self):
        kb = self.root / "knowledge_base" / "survival"
        kb.mkdir(parents=True)
        (kb / "fire.md").write_text("# Fire", encoding="utf-8")
        (kb / "README.md").write_text("placeholder", encoding="utf-8")
        (kb / "water.pdf").write_bytes(b"%PDF")
        old = os.getcwd()
        os.chdir(self.root)                    # the importer runs from the app folder
        try:
            (self.root / "memory").mkdir()
            rel = Path("knowledge_base/survival/fire.md")
            key = hashlib.md5(f"{rel}{(self.root / rel).stat().st_mtime}".encode()).hexdigest()
            (self.root / "memory" / "processed_sources.json").write_text(json.dumps({key: {}}))
            self.assertEqual([f.name for f in inventory.new_books(self.root)], ["water.pdf"])
            books = {i.name: i for i in inventory.library_items(self.root)}["Books and guides"]
            self.assertEqual(books.state, inventory.PARTIAL)
            self.assertEqual(books.job.args, ["tools/ingest.py"])
        finally:
            os.chdir(old)

    def test_whole_scan_and_storage(self):
        (self.root / "map").mkdir()
        (self.root / "map" / "big.bin").write_bytes(b"0" * 3 * 2 ** 20)
        report = inventory.scan(self.root)
        groups = {i.group for i in report.items}
        self.assertTrue({"The AI", "Voice", "Python packages", "Map", "Library", "Check"} <= groups, groups)
        self.assertEqual(report.folders[0][1], "map")
        self.assertEqual((report.card_gb, report.limit_gib), (64, 56))
        bench = next(i for i in report.items if i.group == "Check")
        self.assertEqual(bench.job.args, ["tools/bench.py", "--quick"])


class TestThisCopyPage(unittest.TestCase):
    def test_a_job_runs_and_says_how_it_went(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui.panels.this_copy import ThisCopyPanel
        panel = ThisCopyPanel()
        job = inventory.Item("Map", "Test", inventory.MISSING, "", inventory.Job(
            "Download", ["-c", "print('half 50%', flush=True); print('saved logs/bench_x.md')"]))
        panel.run(job)
        self.assertTrue(panel.busy())
        end = time.time() + 20
        while panel.busy() and time.time() < end:
            app.processEvents()
            time.sleep(0.02)
        self.assertFalse(panel.busy())
        self.assertIn("Done", panel._last.text())
        self.assertIn("half 50%", panel._log.toPlainText())
        self.assertTrue(panel._report_path.endswith("bench_x.md"))
        self.assertTrue(panel._needs_restart)
        panel.run(inventory.Item("Map", "Bad", inventory.MISSING, "", inventory.Job(
            "Download", ["-c", "import sys; sys.exit(4)"], restart=False)))
        end = time.time() + 20
        while panel.busy() and time.time() < end:
            app.processEvents()
            time.sleep(0.02)
        self.assertIn("exit 4", panel._last.text())
        if panel._scan is not None:
            panel._scan.wait(30000)              # the check it starts afterwards


if __name__ == "__main__":
    unittest.main()
