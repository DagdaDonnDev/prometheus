"""Duplicate copies of books: found by content, the importer's choice kept, only extras deleted."""
import shutil
import tempfile
import unittest
from pathlib import Path

from core.library import copies


class TestCopies(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.kb = self.d / "prometheus" / "app" / "knowledge_base"
        self.setup = self.d / "prometheus_setup" / "knowledge_base"
        (self.kb / "survival").mkdir(parents=True)
        (self.kb / "medical").mkdir(parents=True)
        (self.setup / "survival").mkdir(parents=True)
        book = b"%PDF fm 21-76 survival manual" * 1000
        (self.kb / "survival" / "FM21-76.pdf").write_bytes(book)
        (self.kb / "medical" / "fm21-76 copy.pdf").write_bytes(book)          # same book, other shelf
        (self.setup / "survival" / "FM21-76.pdf").write_bytes(book)            # the gathering copy
        (self.kb / "survival" / "other.pdf").write_bytes(b"%PDF different" * 1000)
        (self.kb / "survival" / "same size.pdf").write_bytes(b"x" * len(book))  # same size, other book
        (self.kb / "wikipedia").mkdir()
        (self.kb / "wikipedia" / "a.txt").write_bytes(book)                    # never counted

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_find_and_delete(self):
        found = copies.find(self.kb, self.setup)
        extras = sorted(str(c.extra.relative_to(self.d)) for c in found)
        self.assertEqual(extras, ["prometheus/app/knowledge_base/survival/FM21-76.pdf",
                                  "prometheus_setup/knowledge_base/survival/FM21-76.pdf"])
        self.assertTrue(all(c.keep.name == "fm21-76 copy.pdf" for c in found))   # first A to Z inside the app
        files, size = copies.delete(found)
        self.assertEqual(files, 2)
        self.assertTrue((self.kb / "medical" / "fm21-76 copy.pdf").exists())      # one copy always kept
        self.assertTrue((self.kb / "survival" / "same size.pdf").exists())
        self.assertEqual(copies.find(self.kb, self.setup), [])

    def test_listed_in_this_copy(self):
        from core.app import inventory, paths
        root = self.d / "prometheus" / "app"
        self.assertEqual(paths.setup_dir(root), self.d / "prometheus_setup")
        items = [i for i in inventory.library_items(root) if i.name.startswith("Duplicate copies")]
        self.assertEqual(len(items), 1)
        self.assertIn("2 extra copies", items[0].detail)
        self.assertIn("One copy of each book is kept", items[0].job.confirm)
        self.assertEqual(items[0].job.args, ["-m", "core.library.copies", "--delete"])


if __name__ == "__main__":
    unittest.main()
