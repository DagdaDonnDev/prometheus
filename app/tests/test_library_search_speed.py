"""
Library search speed (owner, 2026-12-09: "the search engine has slowed down"):
notes split into words once, the three groups side by side, one search at a time.
"""
import os
import tempfile
import time
import unittest
from pathlib import Path


class TestNoteWords(unittest.TestCase):
    def test_words_worked_out_once_per_version(self):
        from core.library import obsidian
        obsidian._words_cache.clear()
        a = obsidian._note_words("x.md", 1.0, "Garden plan", "Sow peas in March")
        self.assertIn("garden", a[0])
        self.assertIn("peas", a[1])
        # same version → the cached sets (not worked out again)
        self.assertIs(obsidian._note_words("x.md", 1.0, "Garden plan", "changed?")[1], a[1])
        # a newer version → read again
        self.assertIn("beans", obsidian._note_words("x.md", 2.0, "Garden plan", "Sow beans")[1])


class TestGroupsSideBySide(unittest.TestCase):
    def test_each_group_heard_as_it_finishes(self):
        from core.library import search_all
        old = (search_all.search_books, search_all.search_notes, search_all.search_wikipedia)
        try:
            search_all.search_books = lambda q, k: (time.sleep(0.3), [{"title": "slow"}])[1]
            search_all.search_notes = lambda q: [{"title": "note"}]
            search_all.search_wikipedia = lambda q, k: (time.sleep(0.3), [{"title": "wiki"}])[1]
            heard = []
            started = time.perf_counter()
            out = search_all.search_everything("peas", None, on_group=lambda k, r: heard.append(k))
            took = time.perf_counter() - started
        finally:
            search_all.search_books, search_all.search_notes, search_all.search_wikipedia = old
        self.assertEqual(heard[0], "note")                  # the quick one isn't held up
        self.assertEqual(sorted(heard), ["book", "note", "wikipedia"])
        self.assertLess(took, 0.5)                          # 0.3 + 0.3 side by side, not one after the other
        self.assertEqual(set(out["_ms"]), {"book", "note", "wikipedia"})


class TestOneSearchAtATime(unittest.TestCase):
    def test_typing_doesnt_pile_up_searches(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from core.library import search_all
        from ui.panels.wiki_search import WikiSearchWidget
        running, queries = [], []
        old = search_all.search_everything

        def slow(q, knowledge=None, on_group=None):
            running.append(q)
            queries.append(q)
            peak = len(running)
            time.sleep(0.2)
            running.remove(q)
            return {"book": [{"title": q, "snippet": "", "where": ""}], "note": [], "wikipedia": [],
                    "_ms": {"book": 200, "peak": peak}}
        search_all.search_everything = slow
        try:
            w = WikiSearchWidget(None)
            for q in ("p", "pe", "pea", "peas"):          # four pauses in typing
                w._box.setText(q)
                w._search_now()
            deadline = time.time() + 5
            while (w._workers or w._waiting) and time.time() < deadline:
                app.processEvents()
                time.sleep(0.01)
            app.processEvents()
        finally:
            search_all.search_everything = old
        self.assertEqual(queries, ["p", "peas"])          # the running one, then the newest
        self.assertEqual(w._count.text(), "1 found")
        self.assertEqual(w._last_ms.get("peak"), 1)       # never two at once


if __name__ == "__main__":
    unittest.main()
