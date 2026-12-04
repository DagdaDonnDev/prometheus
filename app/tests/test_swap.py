"""Putting rebuilt files in place on Windows, where an open file can't be replaced
(owner, 2026-12-04: WinError 5 on memory\\library_search.building → library_search.sqlite)."""

import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.app import swap

_real_replace = os.replace


def _locked(*targets):
    """os.replace as Windows does it while these files are open elsewhere."""
    names = {str(Path(t)) for t in targets}

    def fake(src, dst):
        if str(Path(dst)) in names:
            raise PermissionError(13, "Access is denied", str(dst))
        return _real_replace(src, dst)
    return mock.patch("os.replace", side_effect=fake)


class TestSwap(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_in_place_when_free(self):
        target, tmp = self.dir / "a.sqlite", self.dir / "a.building"
        target.write_text("old")
        tmp.write_text("new")
        swap.pending(target).write_text("older waiting copy")
        self.assertTrue(swap.swap_in(tmp, target, wait=0))
        self.assertEqual(target.read_text(), "new")
        self.assertFalse(swap.pending(target).exists())       # out of date: gone

    def test_waits_beside_it_when_open_then_takes_over_at_start(self):
        target, tmp = self.dir / "a.sqlite", self.dir / "a.building"
        target.write_text("old")
        tmp.write_text("new")
        with _locked(target):
            self.assertFalse(swap.swap_in(tmp, target, tries=3, wait=0))
            self.assertEqual(swap.finish_pending([self.dir]), [])   # still open: still waiting
        self.assertEqual((target.read_text(), swap.pending(target).read_text()), ("old", "new"))
        self.assertEqual(swap.finish_pending([self.dir]), [target])
        self.assertEqual(target.read_text(), "new")
        self.assertFalse(swap.pending(target).exists())

    def test_library_index_reads_the_waiting_copy(self):
        from core.library.library_index import LibraryIndex
        old = os.getcwd()
        os.chdir(self.dir)
        try:
            chunks = Path("chunks.json")
            chunks.write_text(json.dumps([{"content": "boil water for a minute", "domain": "survival",
                                           "source": "water", "page_num": 3}]))
            first = LibraryIndex(Path("search.sqlite"))
            first.build_from_file(chunks)
            reader = LibraryIndex(Path("search.sqlite"))
            self.assertTrue(reader.search("boil water"))            # the window has it open
            chunks.write_text(json.dumps([{"content": "lye from wood ash", "domain": "chemistry",
                                           "source": "soap", "page_num": 1}]))
            builder = LibraryIndex(Path("search.sqlite"))
            with _locked(Path("search.sqlite")):
                builder.build_from_file(chunks)                     # the import, in another program
                self.assertFalse(builder.in_place)
                fresh = LibraryIndex(Path("search.sqlite"))         # opened while still blocked
                self.assertTrue(fresh.search("wood ash"))
                fresh.close()
            reader.close()
            later = LibraryIndex(Path("search.sqlite"))             # free now: it takes its place
            self.assertTrue(later.search("wood ash"))
            self.assertFalse(swap.pending(Path("search.sqlite")).exists())
            later.close()
        finally:
            os.chdir(old)


if __name__ == "__main__":
    unittest.main()
