"""
Add books from the Library page (roadmap item 10): what counts as a book, which
shelves there are, and copying without doubling up.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from ui.panels.import_bar import books_in, copy_in, shelf_name, shelves


class TestImport(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.src = self.d / "drop"
        (self.src / "sub").mkdir(parents=True)
        for name in ("Bushcraft.pdf", "notes.txt", "photo.jpg", ".hidden.pdf", "sub/Herbs.md"):
            (self.src / name).write_text("x" * 10)
        self.kb = self.d / "knowledge_base"
        for shelf in ("survival", "plants_temperate", "wikipedia", "_images", ".cache"):
            (self.kb / shelf).mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_books_in_a_drop(self):
        got = [p.name for p in books_in([str(self.src), str(self.src / "notes.txt")])]
        self.assertEqual(got, ["Bushcraft.pdf", "notes.txt", "Herbs.md"])     # folders searched, each once

    def test_shelves(self):
        self.assertEqual(shelves(self.kb), ["plants_temperate", "survival"])
        self.assertEqual(shelf_name("plants_temperate"), "Plants temperate")

    def test_copy_skips_the_same_book_and_keeps_a_different_one(self):
        books = books_in([str(self.src)])
        self.assertEqual(len(copy_in(books, "survival", self.kb)), 3)
        self.assertEqual(copy_in(books, "survival", self.kb), [])             # already there
        (self.src / "Bushcraft.pdf").write_text("a different book, same name")
        again = copy_in(books_in([str(self.src / "Bushcraft.pdf")]), "survival", self.kb)
        self.assertEqual([p.name for p in again], ["Bushcraft (2).pdf"])


if __name__ == "__main__":
    unittest.main()
