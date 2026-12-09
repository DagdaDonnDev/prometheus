"""
The Obsidian vault in the Library mind map (owner, 2026-12-09: "a mindmap of the
obsidian md files as well, not just the stored pdf's"): folders → notes → headings,
links both ways, big folders split, Read it opens the note.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from core.library import library_map


def _vault():
    d = Path(tempfile.mkdtemp())
    (d / "Garden").mkdir()
    (d / "Survival" / "Water").mkdir(parents=True)
    (d / "Garden" / "Seed plan.md").write_text(
        "# Seed plan\n## Peas\nSee [[Soil]] and [[Garden/Watering|water]].\n## Potatoes\n### Chitting\n"
        "```\n## not a heading\n```\n", encoding="utf-8")
    (d / "Garden" / "Soil.md").write_text("## Compost\nBack to [[Seed plan#Peas|the plan]], [[Nowhere]].\n",
                                          encoding="utf-8")
    (d / "Garden" / "Watering.md").write_text("Rain from [[Collecting rain]].\n", encoding="utf-8")
    (d / "Survival" / "Water" / "Collecting rain.md").write_text("## Barrels\n", encoding="utf-8")
    (d / "Ideas.md").write_text("thoughts\n", encoding="utf-8")
    return d


def _notes(d):
    out = {}
    for p in d.rglob("*.md"):
        out[str(p)] = (p.stat().st_mtime, p.stem, p.read_text(encoding="utf-8"))
    return out


class TestNotesTree(unittest.TestCase):
    def setUp(self):
        self.d = _vault()
        self.root = library_map.notes_tree(_notes(self.d), self.d)
        self.by = {n.label: n for n in self.root.walk()}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_folders_notes_headings(self):
        self.assertEqual(self.root.count, 5)
        self.assertEqual([c.label for c in self.root.children], ["Garden", "Survival", "Ideas"])
        self.assertEqual(self.by["Garden"].count, 3)
        self.assertEqual(self.by["Survival"].count, 1)
        self.assertEqual(self.by["Water"].children[0].label, "Collecting rain")
        seed = self.by["Seed plan"]
        # "# Seed plan" repeats the name; ### nests under ##; code blocks skipped
        self.assertEqual([h.label for h in seed.children], ["Peas", "Potatoes"])
        self.assertEqual([h.label for h in self.by["Potatoes"].children], ["Chitting"])
        self.assertNotIn("not a heading", self.by)

    def test_links_both_ways(self):
        seed, soil, water = self.by["Seed plan"], self.by["Soil"], self.by["Watering"]
        self.assertEqual(seed.data["links"], [soil.id, water.id])      # path-style and alias links too
        self.assertEqual(soil.data["links"], [seed.id])                  # a missing note isn't a link
        self.assertIn(soil.id, seed.data["linked_from"])
        self.assertEqual(self.by["Collecting rain"].data["linked_from"], [water.id])

    def test_big_folder_split_by_letter(self):
        big = Path(self.d) / "Big"
        big.mkdir()
        for i in range(library_map.MAX_IN_FOLDER + 5):
            (big / f"{chr(65 + i % 26)}note {i}.md").write_text("x", encoding="utf-8")
        root = library_map.notes_tree(_notes(self.d), self.d)
        folder = next(n for n in root.walk() if n.label == "Big")
        self.assertTrue(all(c.kind == "folder" for c in folder.children))
        self.assertEqual(sum(c.count for c in folder.children), library_map.MAX_IN_FOLDER + 5)
        self.assertLessEqual(max(c.count for c in folder.children), library_map.MAX_IN_FOLDER // 2)

    def test_in_the_whole_map(self):
        class T:
            id, name, domains = "survival", "Survival", ["survival"]
        whole = library_map.build([T()], {("survival", "fm21"): 10}, None, self.root)
        self.assertIn("notes", [c.id for c in whole.children])
        self.assertTrue(all(n.branch == whole.children[-1].branch for n in self.root.walk()))


class TestNotesOnScreen(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.d = _vault()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_links_drawn_once_and_jump(self):
        from PySide6.QtWidgets import QGraphicsPathItem
        from ui.panels.library_map import LibraryMapPanel
        root = library_map.notes_tree(_notes(self.d), self.d)
        p = LibraryMapPanel(loader=lambda: root)
        p.resize(1200, 700)
        p.set_tree(root, ("root", "notes", "nf:Garden"))
        dashed = [i for i in p.map.scene().items()
                  if isinstance(i, QGraphicsPathItem) and i.zValue() == 0.5]
        self.assertEqual(len(dashed), 2)          # Seed plan–Soil (both ways = one), Seed plan–Watering
        rain = next(n for n in root.walk() if n.label == "Collecting rain")
        p.show_on_map(rain.id)
        self.assertIn(rain.id, p.map._cards)      # its branch was opened
        self.assertEqual(p.map.selected_id, rain.id)

    def test_read_it_opens_the_note_at_the_heading(self):
        from ui.panels.library_panel import LibraryPanel
        root = library_map.notes_tree(_notes(self.d), self.d)
        panel = LibraryPanel(None, map_loader=lambda: root)
        chitting = next(n for n in root.walk() if n.label == "Chitting")
        panel._read(chitting.id, chitting.label)
        self.assertIsNotNone(panel.reader)                     # opened here, not a search for it
        self.assertTrue(str(panel.reader.path).endswith("Seed plan.md"))
        self.assertTrue(panel.reader.mark_passage("Chitting", None))   # the heading is found in it
        panel.close_book()


if __name__ == "__main__":
    unittest.main()
