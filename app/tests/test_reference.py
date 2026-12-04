"""You › Print › Emergency reference (owner, 2026-12-04: "no module named generate_reference")."""

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class TestEmergencyReference(unittest.TestCase):
    def test_six_pages_one_part_each_nothing_cut_off(self):
        cwd = os.getcwd()
        try:
            from tools import generate_reference as g          # the way the window imports it
        finally:
            os.chdir(cwd)
        out = Path(tempfile.mkdtemp()) / "ref.pdf"
        self.assertEqual(g.generate_pdf(str(out)), str(out))
        try:
            import pymupdf
        except ImportError:
            import fitz as pymupdf
        doc = pymupdf.open(str(out))
        parts = list(g.REFERENCE_CONTENT.values())
        self.assertEqual(doc.page_count, len(parts))
        for page, part in zip(doc, parts):
            text = page.get_text()
            self.assertTrue(text.strip().startswith(g._title(part["title"])))
            for sec in part["sections"]:
                last = [line for line in sec["content"] if line.strip()][-1]
                self.assertIn(last.split()[0], text)               # every section's last line made it
            words = page.get_text("words")
            self.assertTrue(all(w[0] >= 0 and w[2] <= page.rect.width for w in words))   # nothing off the edge

    def test_titles(self):
        from tools.generate_reference import _title
        self.assertEqual(_title("FOOD AND PLANTS"), "Food and Plants")
        self.assertEqual(_title("FIRE, TOOLS AND MATERIALS"), "Fire, Tools and Materials")
        self.assertEqual(_title("Already Fine"), "Already Fine")


if __name__ == "__main__":
    unittest.main()
