"""
Read the library aloud (roadmap item 11): the reader reads page after page, turns
the pages itself, keeps the place on Pause, and skips pages with no words.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class FakeVoice:
    available = True

    def __init__(self):
        self.said, self.speaking, self.stopped = [], False, 0

    def stop(self):
        self.stopped += 1
        self.speaking = False

    def begin_reply(self):
        pass

    def on_token(self, t):
        self.said.append(t.strip())
        self.speaking = True

    def flush(self):
        pass

    def is_speaking(self):
        return self.speaking


class TestReadAloud(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.dir = Path(tempfile.mkdtemp())
        book = self.dir / "guide.txt"
        book.write_text(("First page sentence. " * 120) + "\n" + ("Second page words here. " * 120) +
                        "\n" + ("The end of the book. " * 40))
        from core.library import book_pages
        self.patch = mock.patch.object(book_pages, "READING", self.dir / "reading.json") \
            if hasattr(book_pages, "READING") else mock.patch.object(book_pages, "remember_page", lambda k, p: None)
        self.patch.start()
        self.pages = book_pages.open_book(str(book))
        self.assertGreater(self.pages.count, 2)

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_reads_turns_and_pauses(self):
        from ui.panels.book_reader import BookReader
        voice = FakeVoice()
        r = BookReader(self.pages, "Guide", start=0, tts=voice)
        self.assertTrue(r._read_btn.isEnabled())
        r._read_btn.setChecked(True)
        self.assertTrue(voice.said and voice.said[0].startswith("First page sentence."))
        self.assertGreater(len(voice.said), 10)                  # sentence by sentence
        # The voice finishes the page → two quiet ticks → the next page
        r._reading_tick()
        voice.speaking = False
        r._reading_tick()
        r._reading_tick()
        self.assertEqual(r.page, 1)
        # Pause: the voice stops, the page stays
        r._read_btn.setChecked(False)
        self.assertFalse(r._reading)
        self.assertEqual(r.page, 1)
        self.assertEqual(r._read_btn.text(), "Read aloud")

    def test_no_voice_no_button(self):
        from ui.panels.book_reader import BookReader
        r = BookReader(self.pages, "Guide", start=0, tts=None)
        self.assertFalse(r._read_btn.isEnabled())

    def test_last_page_stops(self):
        from ui.panels.book_reader import BookReader
        voice = FakeVoice()
        r = BookReader(self.pages, "Guide", start=self.pages.count - 1, tts=voice)
        r._read_btn.setChecked(True)
        r._reading_tick()                                          # speaking the last page
        voice.speaking = False
        for _ in range(2):
            r._reading_tick()
        self.assertFalse(r._reading)                               # nothing after it: stops


if __name__ == "__main__":
    unittest.main()
