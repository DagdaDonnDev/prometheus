"""The Library mind map: dragging cards (remembered) and the Trash (hide, restore, empty)."""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.library import trash as trash_mod
from core.library.library_map import Node


def _book(folder, source, label=None):
    return Node(f"b:{folder}/{source}", label or source, "book", "book-open", 10,
                data={"folder": folder, "source": source})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.kb = self.root / "kb"
        self.vault = self.root / "vault"
        (self.kb / "survival" / "_images").mkdir(parents=True)
        (self.kb / "survival" / "fieldguide.pdf").write_bytes(b"%PDF fake")
        (self.kb / "survival" / "_images" / "fieldguide_p001.jpg").write_bytes(b"jpg")
        (self.kb / "survival" / "knots.md").write_text("# Knots", encoding="utf-8")
        (self.vault / "Garden").mkdir(parents=True)
        (self.vault / "Garden" / "Seed plan.md").write_text("peas", encoding="utf-8")
        (self.vault / "Garden" / "Compost.md").write_text("heap", encoding="utf-8")
        self.path = self.root / "library_trash.json"
        self.patch = mock.patch.object(trash_mod, "TRASH_PATH", self.path)
        self.patch.start()
        self.trash = trash_mod.Trash(self.path, self.kb)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()


class TestTrash(Base):
    def test_book_hidden_then_restored(self):
        results = [{"domain": "survival", "source": "fieldguide", "content": "boil water"},
                   {"domain": "survival", "source": "knots", "content": "bowline"}]
        item = self.trash.put(_book("survival", "fieldguide"))
        self.assertEqual([r["source"] for r in trash_mod.drop_hidden(results)], ["knots"])
        self.assertTrue((self.kb / "survival" / "fieldguide.pdf").exists())   # not deleted yet
        self.assertEqual(self.trash.restore(item["id"]), "fieldguide")
        self.assertEqual(len(trash_mod.drop_hidden(results)), 2)
        self.assertEqual(self.trash.count(), 0)

    def test_folder_takes_every_book(self):
        folder = Node("f:survival", "Survival", "folder", data={"folder": "survival"},
                      children=[_book("survival", "fieldguide"), _book("survival", "knots")])
        item = self.trash.put(folder)
        self.assertEqual(item["kind"], "folder")
        self.assertEqual(trash_mod.hidden_books(),
                         {("survival", "fieldguide"), ("survival", "knots")})

    def test_note_goes_to_the_vaults_trash_and_back(self):
        note_path = self.vault / "Garden" / "Seed plan.md"
        note = Node(f"n:{note_path}", "Seed plan", "note", data={"path": str(note_path)})
        item = self.trash.put(note, self.vault)
        self.assertFalse(note_path.exists())
        self.assertTrue((self.vault / ".trash" / "Garden" / "Seed plan.md").exists())
        # A new note with the same name made meanwhile keeps its name
        note_path.write_text("new", encoding="utf-8")
        self.assertIn("Seed plan (2).md", self.trash.restore(item["id"]))
        self.assertEqual(note_path.read_text(encoding="utf-8"), "new")
        self.assertEqual((self.vault / "Garden" / "Seed plan (2).md").read_text(encoding="utf-8"), "peas")

    def test_notes_folder(self):
        folder = Node("nf:Garden", "Garden", "folder")
        self.trash.put(folder, self.vault)
        self.assertFalse((self.vault / "Garden").exists())
        self.assertTrue((self.vault / ".trash" / "Garden" / "Compost.md").exists())

    def test_what_cant_go_in(self):
        for node in (Node("root", "Your library", "root"),
                     Node("s:survival", "Survival", "section"),
                     Node("c:b:x/y/Fire", "Fire", "chapter"),
                     Node("h:/v/a.md#0", "Peas", "heading"),
                     Node("d:Passport", "Passport", "note"),
                     Node("wiki", "Wikipedia", "wiki"),
                     Node("notes/0", "A–F", "folder")):
            with self.subTest(node.id):
                with self.assertRaises(ValueError) as e:
                    self.trash.put(node, self.vault)
                self.assertTrue(str(e.exception))
        note = Node("n:/x.md", "x", "note", data={"path": "/x.md"})
        self.assertIn("vault", trash_mod.can_trash(note, None))
        self.assertEqual(self.trash.count(), 0)

    def test_empty_deletes_for_good(self):
        self.trash.put(_book("survival", "fieldguide"))
        note_path = self.vault / "Garden" / "Compost.md"
        self.trash.put(Node(f"n:{note_path}", "Compost", "note", data={"path": str(note_path)}), self.vault)
        (self.vault / ".trash" / "theirs.md").write_text("not ours", encoding="utf-8")
        with mock.patch("core.library.search_all.KB", self.kb):
            books, notes = self.trash.empty()
        self.assertEqual((books, notes), (1, 1))
        self.assertFalse((self.kb / "survival" / "fieldguide.pdf").exists())
        self.assertFalse((self.kb / "survival" / "_images" / "fieldguide_p001.jpg").exists())
        self.assertTrue((self.kb / "survival" / "knots.md").exists())
        self.assertTrue((self.vault / ".trash" / "theirs.md").exists())       # only what we put there
        # Still hidden until ingest --tidy has taken its passages out
        self.assertIn(("survival", "fieldguide"), trash_mod.hidden_books())
        self.trash.tidied(set())
        self.assertEqual(trash_mod.hidden_books(), frozenset())

    def test_searches_leave_trashed_books_out(self):
        from core.library.rag import KnowledgeBase
        kb = KnowledgeBase.__new__(KnowledgeBase)
        kb.index = SimpleNamespace(ready=lambda: False)
        kb._fallback_chunks = [
            {"domain": "survival", "source": "fieldguide", "content": "boil water for a minute"},
            {"domain": "survival", "source": "knots", "content": "water knot for tape"}]
        kb._resolve_image = lambda chunk: None
        self.trash.put(_book("survival", "fieldguide"))
        found = kb._keyword_search("water", None, 5)
        self.assertEqual([r["source"] for r in found], ["knots"])
        self.assertEqual([c["source"] for c in kb.chunks_in_domain("survival")], ["knots"])


class TestDragging(Base):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _map(self):
        from ui.panels.library_map import MindMap
        m = MindMap.__new__(MindMap)
        with mock.patch("ui.panels.library_map.LAYOUT_PATH", self.root / "layout.json"):
            MindMap.__init__(m)
        root = Node("root", "Your library", "root", "book-open")
        sec = Node("s:survival", "Survival", "section", "flame",
                   children=[_book("survival", "fieldguide", "Field guide"), _book("survival", "knots")])
        root.children = [sec]
        m.resize(900, 600)
        m.set_tree(root, opened={"root", "s:survival"})
        return m

    def test_drag_moves_the_branch_and_is_remembered(self):
        from PySide6.QtCore import QPointF
        m = self._map()
        sec, book = m._cards["s:survival"], m._cards["b:survival/fieldguide"]
        before_sec, before_book = QPointF(sec.pos()), QPointF(book.pos())
        m._place_trash()
        far = m.mapToGlobal(m.rect().center())
        m.drag_started(sec)
        m.drag_to(sec, QPointF(40, 120), far)
        m.drag_ended(sec, QPointF(40, 120), far)
        self.assertEqual(book.pos() - before_book, QPointF(40, 120))       # what's under it came too
        # Drawn again (a branch opened, a restart…): still where it was put
        m.redraw()
        self.assertEqual(m._cards["s:survival"].pos() - before_sec, QPointF(40, 120))
        self.assertEqual(m._cards["b:survival/fieldguide"].pos() - before_book, QPointF(40, 120))
        self.assertTrue((self.root / "layout.json").exists())
        m.reset_layout()
        self.assertEqual(m._cards["s:survival"].pos(), before_sec)

    def test_drop_on_the_trash(self):
        from PySide6.QtCore import QPointF
        m = self._map()
        m.show()
        m._place_trash()
        got = []
        m.trash_dropped.connect(got.append)
        card = m._cards["b:survival/fieldguide"]
        over = m.mapToGlobal(m.trash_btn.geometry().center())
        m.drag_started(card)
        m.drag_to(card, QPointF(300, 300), over)
        self.assertTrue(m.trash_btn.property("hot"))
        m.drag_ended(card, QPointF(300, 300), over)
        self.assertFalse(m.trash_btn.property("hot"))
        self.app.processEvents()
        self.assertEqual([n.id for n in got], ["b:survival/fieldguide"])
        self.assertNotIn("b:survival/fieldguide", m.offsets)                 # not remembered there

    def test_real_mouse_drag(self):
        """A real press-move-release on a card drags it (the background still pans)."""
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtTest import QTest
        m = self._map()
        m.show()
        QTest.qWaitForWindowExposed(m)
        card = m._cards["b:survival/knots"]
        before = QPointF(card.pos())
        start = m.mapFromScene(card.sceneBoundingRect().center())
        vp = m.viewport()
        QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, start)
        for step in range(1, 6):
            QTest.mouseMove(vp, start + QPoint(10 * step, 8 * step))
        QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, start + QPoint(50, 40))
        moved = m._cards["b:survival/knots"].pos() - before
        self.assertGreater(moved.x(), 20)
        self.assertIn("b:survival/knots", m.offsets)


if __name__ == "__main__":
    unittest.main()
