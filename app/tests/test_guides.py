"""Step-by-step guides that work without the AI (owner, 2026-12-04)."""

import os
import re
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.app import guides

APP = Path(__file__).resolve().parent.parent


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class TestGuideWords(unittest.TestCase):
    def test_every_guide_is_complete(self):
        keys = [g["key"] for g in guides.GUIDES]
        self.assertEqual(len(keys), len(set(keys)))
        for g in guides.GUIDES:
            self.assertTrue((APP / "assets" / "icons" / f"{g['icon']}.svg").exists(), g["icon"])
            self.assertGreaterEqual(len(g["steps"]), 4, g["key"])
            for s in g["steps"]:
                self.assertTrue(s["text"].strip())
                if "guide" in s:
                    self.assertIn(s["guide"], guides.BY_KEY)
                if "timer" in s:
                    self.assertGreater(s["timer"], 0)
                if "beat" in s:
                    self.assertTrue(100 <= s["beat"] <= 120)       # pushes a minute, current guidance

    def test_cpr_pushes_before_breaths(self):
        steps = [s["text"] for s in guides.BY_KEY["cpr"]["steps"]]
        push = next(i for i, t in enumerate(steps) if "Push" in t)
        breaths = next(i for i, t in enumerate(steps) if "rescue breaths" in t)
        self.assertLess(push, breaths)

    def test_figures_agree_with_the_library(self):
        # The guide and the hand-written water guide must say the same amounts
        water = (APP / "knowledge_base" / "water_purification" / "water_purification_complete.md").read_text(
            encoding="utf-8")
        self.assertIn("2 drops per liter, wait 30 minutes", water)
        self.assertIn("boil 1 minute", water)
        bleach = next(s for s in guides.BY_KEY["water"]["steps"] if "Bleach" in s["text"])
        self.assertIn("2 drops a litre", bleach["detail"])
        self.assertEqual(bleach["timer"], 30 * 60)
        boil = next(s for s in guides.BY_KEY["water"]["steps"] if "Boil" in s["text"])
        self.assertEqual(boil["timer"], 60)
        # and the emergency guide the AI reads gives CPR the same way
        em = (APP / "knowledge_base" / "emergency_medicine" / "emergency_procedures.md").read_text(encoding="utf-8")
        self.assertIn("100-120 a minute", em)
        self.assertNotIn("100/minute", em)

    def test_matching_a_message(self):
        self.assertEqual(guides.match("he's not breathing what do i do")["key"], "cpr")
        self.assertEqual(guides.match("my friend is bleeding a lot")["key"], "bleeding")
        self.assertEqual(guides.match("how do I purify water")["key"], "water")
        self.assertEqual(guides.match("burned my hand on the stove")["key"], "burns")
        self.assertIsNone(guides.match("tell me about halo"))
        self.assertEqual(guides.fmt_time(605), "10:05")


class TestGuideScreens(unittest.TestCase):
    def test_steps_timer_beat_and_time_note(self):
        app = _app()
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from ui.panels.guides import GuidesPanel
        p = GuidesPanel(ai_ready=lambda: True)
        p.resize(640, 760)
        p.open("cpr")
        v = p.view
        self.assertIs(p.currentWidget(), v)
        QTest.keyClick(v, Qt.Key_Right)
        self.assertEqual(v.i, 1)
        v.show_step(4)                                   # the pushes
        self.assertFalse(v.beat.isHidden())
        v.beat._tick.setInterval(10)
        v.beat.toggle()
        end = time.time() + 3
        while v.beat.n < 30 and time.time() < end:
            app.processEvents()
        self.assertEqual(v.beat.count.text(), "2 breaths")
        v.beat.stop()
        v.show_step(len(guides.BY_KEY["cpr"]["steps"]) - 1)
        self.assertFalse(v._ask.isHidden())              # the AI is there: offer it
        self.assertEqual(v._next.text(), "Done")
        v._next.click()
        self.assertIs(p.currentWidget(), p.list)
        p.open("bleeding")
        v.show_step(1)
        self.assertEqual(v.timer.clock.text(), "10:00")
        v.show_step(4)
        v._note_time()
        self.assertRegex(v._noted_label.text(), r"^On at \d\d:\d\d")
        v.show_step(5)
        v._link.click()                                  # "Go to: Shock"
        self.assertEqual(v.guide["key"], "shock")

    def test_quick_help_lists_them_first(self):
        _app()
        from ui.panels.quick_access import QuickAccessWidget
        q = QuickAccessWidget(ai_ready=lambda: False)
        self.assertEqual(set(q.guide_list.buttons), set(guides.BY_KEY))
        q.open_guide("choking")
        self.assertEqual(q.stack.currentIndex(), 1)
        q.guide_view.show_step(len(guides.BY_KEY["choking"]["steps"]) - 1)
        self.assertTrue(q.guide_view._ask.isHidden())   # no AI: no "Ask the AI"


class TestWhenTheAIFails(unittest.TestCase):
    def test_the_matching_guide_opens(self):
        from ui.main_window import MainWindow
        notes, opened = [], []
        chat = SimpleNamespace(hide_researching=lambda: None, finish_assistant_message=lambda: None,
                               add_error=lambda e: None, add_note=notes.append)
        tab = SimpleNamespace(history=[{"role": "user", "content": "she's choking and can't breathe"}])
        w = SimpleNamespace(chat_view=chat, _end_generation=lambda: None,
                            tab_manager=SimpleNamespace(get_active_tab=lambda: tab),
                            _show_quick_access=opened.append)
        _app()
        MainWindow._on_error(w, "Can't reach Ollama")
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        self.assertEqual(opened, ["choking"])
        self.assertIn("works without the AI", notes[0])


if __name__ == "__main__":
    unittest.main()
