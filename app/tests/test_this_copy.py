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


class TestScannedAndOptional(unittest.TestCase):
    """Owner, 2026-12-04: "2 not imported yet … these continuously fail"; "close-up paths is optional"."""

    def test_a_book_with_no_text_is_recorded_once_not_retried(self):
        import importlib, sys
        root = Path(tempfile.mkdtemp())
        old = os.getcwd()
        os.chdir(root)
        try:
            kb = Path("knowledge_base") / "medical"
            kb.mkdir(parents=True)
            (kb / "scanned.txt").write_text("   \n")                       # nothing to index
            (kb / "real.md").write_text("# Wounds\n" + "Clean the wound with boiled water. " * 10)
            Path("memory").mkdir()
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            ingest = importlib.import_module("tools.ingest")
            os.chdir(root)                                              # importing it moved to app/
            ingest.KNOWLEDGE_PATH = Path("knowledge_base")             # relative, as when run
            ing = ingest.Ingester.__new__(ingest.Ingester)
            ing.rebuild, ing.processed, ing.all_chunks = False, {}, []
            ing.extractor, ing.chunker = ingest.TextExtractor(), ingest.Chunker()
            ing._embed_and_store = lambda: None
            ing._save_processed = lambda: None
            ing.ingest_all()
            entries = {Path(e["file"]).name: e for e in ing.processed.values()}
            self.assertEqual(entries["scanned.txt"]["chunks"], 0)
            self.assertIn("no text", entries["scanned.txt"]["unreadable"])
            self.assertGreater(entries["real.md"]["chunks"], 0)
            (root / "memory" / "processed_sources.json").write_text(json.dumps(ing.processed))
            self.assertEqual(inventory.new_books(root), [])           # not "not imported" any more
            lib = {i.name: i for i in inventory.library_items(root)}
            self.assertIn("scanned.txt", lib["Scanned books (no text to search)"].detail)
            self.assertEqual(lib["Scanned books (no text to search)"].state, inventory.OPTIONAL)
        finally:
            ingest.KNOWLEDGE_PATH = Path("knowledge_base")
            os.chdir(old)
            shutil.rmtree(root, ignore_errors=True)

    def test_optional_parts_dont_count_as_missing(self):
        r = inventory.Report(items=[inventory.Item("Map", "Close-up", inventory.OPTIONAL),
                                    inventory.Item("Map", "Heights", inventory.MISSING)])
        self.assertEqual([i.name for i in r.missing()], ["Heights"])
        close_up = {i.name: i for i in inventory.map_items(Path(tempfile.mkdtemp()))}
        self.assertEqual(close_up["Close-up paths and streams (your area)"].state, inventory.OPTIONAL)
