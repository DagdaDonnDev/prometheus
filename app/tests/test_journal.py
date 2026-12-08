"""
The journal (roadmap item 5): entries with their day, place and weather, the
timeline groups, search, and the AI reading it only for questions that look back.
"""
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from core.you.journal import Journal, group, wants_journal


class TestJournal(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.j = Journal(self.dir / "journal.sqlite")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_entries_keep_when_where_and_weather(self):
        e = self.j.add("Found a spring by the old mill. Water clear, tastes fine after boiling.",
                       day=12, place="Glenveagh", weather="rain, windy", where=(55.04, -7.97),
                       when=datetime(2026, 12, 8, 14, 5))
        self.assertEqual(e.meta(), "Tue 8 Dec, 14:05 · Day 12 · Glenveagh · rain, windy")
        got = self.j.newest()
        self.assertEqual((got.text, got.day, got.lat), (e.text, 12, 55.04))
        self.j.update(e.id, text="Found a spring by the mill.")
        self.assertEqual(self.j.newest().text, "Found a spring by the mill.")
        self.assertEqual(len(self.j.with_places()), 1)
        self.j.delete(e.id)
        self.assertEqual(self.j.count(), 0)
        with self.assertRaises(ValueError):
            self.j.add("   ")

    def test_search_and_timeline(self):
        now = datetime(2026, 12, 8, 12, 0)
        self.j.add("Snared a rabbit", when=now)
        self.j.add("Mended the roof", when=now - timedelta(days=1))
        self.j.add("Found the spring", place="Old mill", when=now - timedelta(days=3))
        self.j.add("Planted potatoes", when=now - timedelta(days=30))
        self.assertEqual([e.text for e in self.j.all("spring")], ["Found the spring"])
        self.assertEqual([e.text for e in self.j.all("old mill")], ["Found the spring"])     # place counts
        groups = group(self.j.all(), date(2026, 12, 8))
        self.assertEqual([(g, [e.text for e in es]) for g, es in groups],
                         [("Today", ["Snared a rabbit"]), ("Yesterday", ["Mended the roof"]),
                          ("This week", ["Found the spring"]), ("Earlier", ["Planted potatoes"])])

    def test_ai_reads_it_only_when_asked_about_what_happened(self):
        self.j.add("Found a spring by the old mill, good water", place="Old mill", day=9)
        self.j.add("Mended the roof", day=10)
        ctx = self.j.for_prompt("when did we last find water?")
        self.assertIn("From their journal", ctx)
        self.assertIn("spring by the old mill", ctx)
        self.assertNotIn("roof", ctx)                                   # on the subject only
        self.assertEqual(self.j.for_prompt("how do I purify water?"), "")
        for q in ("what did I write in my journal yesterday", "did we see anyone last week"):
            self.assertTrue(wants_journal(q), q)


class TestPage(unittest.TestCase):
    def test_save_and_spoken_words(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.panels.journal_page import JournalPage
        d = Path(tempfile.mkdtemp())
        j = Journal(d / "journal.sqlite")
        page = JournalPage(day=lambda: 4, place=lambda: "Camp", weather=lambda: "dry", journal=j)
        self.assertEqual((page._place_box.text(), page._weather_box.text()), ("Camp", "dry"))
        page._insert_heard("We found berries near the stream.")         # what Whisper heard
        page._add()
        e = j.newest()
        self.assertEqual((e.text, e.day, e.place, e.weather), ("We found berries near the stream.", 4, "Camp", "dry"))
        self.assertEqual(page._text.toPlainText(), "")
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
