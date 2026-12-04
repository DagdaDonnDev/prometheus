"""Source to page (owner, 2026-12-04): a source under an answer opens the book at
that page with the passage marked; saved with the chat, so it still works later."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


LYE = ("Pour rainwater slowly through hardwood ash in a barrel with straw at the bottom; collect "
       "the brown liquid that drips out. That is lye water, strong enough when a fresh egg floats.")


class TestPhrases(unittest.TestCase):
    def test_runs_spread_through_the_passage(self):
        from core.library.book_pages import passage_phrases
        got = passage_phrases(LYE)
        self.assertGreaterEqual(len(got), 4)
        self.assertEqual(got[0], "Pour rainwater slowly through")
        self.assertTrue(all(len(p.split()) == 4 for p in got))
        self.assertEqual(passage_phrases(""), [])
        self.assertEqual(passage_phrases("12 34 5 6"), [])          # numbers alone match everywhere


class TestReaderMarksThePassage(unittest.TestCase):
    def test_pdf_page_marked(self):
        import pymupdf as fitz
        _app()
        from core.library import book_pages
        from ui.panels.book_reader import BookReader
        tmp = Path(tempfile.mkdtemp())
        try:
            pdf = tmp / "soap.pdf"
            doc = fitz.open()
            for text in ("Chapter one: fats and oils.", "Making lye.\n" + LYE.replace("; ", ";\n"),
                         "Chapter three: soap."):
                page = doc.new_page()
                page.insert_textbox(fitz.Rect(50, 50, 500, 700), text, fontsize=11)
            doc.save(pdf)
            doc.close()
            pages = book_pages.open_book(str(pdf), "chemistry", "soap")
            r = BookReader(pages, "Soap", str(pdf), "chemistry", start=0, key=str(tmp / "k"))
            self.assertTrue(r.mark_passage(LYE, 1))                   # page 2 (0-based 1)
            self.assertEqual((r.page, list(r.hits)), (1, [1]))
            self.assertIn("marked", r._found_lbl.text())
            self.assertTrue(r.mark_passage(LYE, None))                # no page: looks through the book
            self.assertFalse(r.mark_passage("words that are nowhere in this book at all", 0))
            r.close_reader()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestUnderTheAnswer(unittest.TestCase):
    LINKS = [{"label": "Soap Making, p. 2", "kind": "book", "domain": "chemistry", "source": "soap",
              "page": 2, "passage": LYE, "title": "Soap Making"},
             {"label": "Wikipedia — Lye", "kind": "wiki", "title": "Lye"},
             {"label": "A label only", "kind": "text"}]

    def test_buttons_click_and_survive_a_reload(self):
        _app()
        from PySide6.QtWidgets import QPushButton
        from core.you.tabs import Tab
        from ui.chat.chat_view import ChatView, ImagePanel
        view = ChatView()
        clicked = []
        view.source_clicked.connect(clicked.append)
        tab = Tab(id="chemistry", name="Chemistry", icon="flask-conical", domains=["chemistry"], system_prompt="")
        tab.history = [{"role": "user", "content": "how is lye made"},
                       {"role": "assistant", "content": "Leach ash with water.", "source_links": self.LINKS}]
        view.load_tab(tab)
        panels = view.findChildren(ImagePanel)
        self.assertEqual(len(panels), 1)
        buttons = [b for b in panels[0].findChildren(QPushButton)]
        self.assertEqual([b.text() for b in buttons], ["Soap Making, p. 2", "Wikipedia — Lye"])
        buttons[0].click()
        self.assertEqual(clicked[0]["page"], 2)
        # and straight after an answer
        view.finish_assistant_message(links=self.LINKS[:1])
        self.assertEqual(len(view.findChildren(ImagePanel)), 2)

    def test_old_answers_keep_their_plain_line(self):
        _app()
        from PySide6.QtWidgets import QLabel, QPushButton
        from ui.chat.chat_view import ImagePanel
        panel = ImagePanel(None, ["Soap Making, p. 2"])
        self.assertEqual(panel.findChildren(QPushButton), [])
        self.assertTrue(any("From: Soap Making, p. 2" in l.text() for l in panel.findChildren(QLabel)))


class TestPipelineRecords(unittest.TestCase):
    def test_book_passage_becomes_a_record(self):
        from tests.test_gates_together import passage, run
        trace, out = run([passage(LYE, "soap_book", 88, domain="survival")], 88,
                         "how do I make lye from wood ash", tab_id="survival")
        books = [l for l in out.source_links if l["kind"] == "book"]
        self.assertTrue(books, out.source_links)
        self.assertEqual(books[0]["source"], "soap_book")
        self.assertIn("rainwater", books[0]["passage"])
        self.assertEqual([l["label"] for l in out.source_links], out.sources)

    def test_kinds_from_labels(self):
        from core.answers.pipeline import QueryPipeline
        p = QueryPipeline.__new__(QueryPipeline)
        p._links = {}
        got = p._source_links(["Wikipedia — Halo (series)", "Obsidian — Camp plans", "Something"])
        self.assertEqual([l["kind"] for l in got], ["wiki", "note", "text"])
        self.assertEqual(got[0]["title"], "Halo (series)")


if __name__ == "__main__":
    unittest.main()
