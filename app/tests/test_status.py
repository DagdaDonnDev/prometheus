"""You › Status: one glance (owner, 2026-12-04)."""

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.app import battery


class TestBattery(unittest.TestCase):
    def test_linux_power_supply(self):
        root = Path(tempfile.mkdtemp())
        try:
            (root / "BAT0").mkdir()
            (root / "BAT0" / "type").write_text("Battery\n")
            (root / "BAT0" / "capacity").write_text("57\n")
            (root / "BAT0" / "status").write_text("Discharging\n")
            (root / "BAT0" / "energy_now").write_text("30000000\n")
            (root / "BAT0" / "power_now").write_text("15000000\n")
            (root / "AC").mkdir()
            (root / "AC" / "type").write_text("Mains\n")
            (root / "AC" / "online").write_text("0\n")
            b = battery._linux(root)
            self.assertEqual((b.percent, b.charging, b.plugged, b.minutes_left), (57, False, False, 120))
            self.assertEqual(b.words(), "57% · on battery, about 2 h 00 min left")
            (root / "BAT0" / "status").write_text("Charging\n")
            self.assertTrue(battery._linux(root).charging)
            shutil.rmtree(root / "BAT0")
            self.assertIsNone(battery._linux(root))          # a desktop: no battery
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_read_never_raises(self):
        battery.read()


class TestStatusPage(unittest.TestCase):
    def test_daylight_words(self):
        from ui.panels.status_page import daylight_words
        big, times = daylight_words(51.5, 0.0, datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(big, "Daylight left: 8 h 21 m")                    # sunset 20:21 UTC
        self.assertIn("Sunrise 0", times)
        big, _ = daylight_words(51.5, 0.0, datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc))
        self.assertTrue(big.startswith("Dark — sunrise in"), big)
        big, _ = daylight_words(78.2, 15.6, datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(big, "The sun doesn't set today")                  # Svalbard midsummer

    def test_cards_with_and_without_a_location(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from core.you.memory import Memory
        from ui.panels.status_page import StatusPage
        old = os.getcwd()
        tmp = tempfile.mkdtemp()
        os.chdir(tmp)
        try:
            os.makedirs("memory")
            mem = Memory()
            here = [None]
            page = StatusPage(mem, lambda: here[0], engine=None)
            page.refresh()
            self.assertEqual(page.cards["where"].big.text(), "Not set")
            self.assertFalse(page.set_where.isHidden())
            self.assertFalse(page.do_check.isHidden())
            mem.data["user"]["assessment_answers"] = {"surroundings": "forest", "temperature": "cold",
                                                      "injury": "serious", "companions": "alone", "supplies": "none"}
            mem.data["alerts"]["medical_condition"] = "Injury reported: serious"
            here[0] = (53.12, -4.14)
            page.refresh()
            self.assertTrue(page.set_where.isHidden())
            self.assertIn("53.12", page.cards["where"].lines.text())
            self.assertTrue(page.cards["priorities"].big.text())           # the first priority
            self.assertTrue(page.do_check.isHidden())
            self.assertEqual(page.alert.text(), "Injury reported: serious")
            self.assertTrue(page.cards["light"].big.text())
        finally:
            os.chdir(old)
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class TestBatterySaver(unittest.TestCase):
    """Roadmap item 9: low power at 30 %, the AI off at 10 %, back when plugged in."""

    def test_levels(self):
        from core.app.battery import Battery, saver_level
        on = lambda p, cur="normal": saver_level(Battery(p), 30, 10, cur)
        self.assertEqual(on(80), "normal")
        self.assertEqual(on(30), "low")
        self.assertEqual(on(10), "ai_off")
        self.assertEqual(on(12, "ai_off"), "ai_off")           # no flapping on the way back up
        self.assertEqual(on(33, "low"), "low")
        self.assertEqual(on(36, "low"), "normal")
        self.assertEqual(saver_level(Battery(5, plugged=True), 30, 10, "ai_off"), "normal")
        self.assertEqual(saver_level(Battery(5, charging=True), 30, 10, "ai_off"), "normal")
        self.assertEqual(saver_level(None, 30, 10, "low"), "normal")            # no battery (a desktop)
        self.assertEqual(saver_level(Battery(5), 30, 10, enabled=False), "normal")
