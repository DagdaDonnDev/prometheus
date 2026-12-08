"""
The star finder (roadmap item 8): the sky maths checked against things that are
known — the sidereal time at J2000, planets' oppositions, Venus's greatest
elongations, the North Star's height, the midsummer sun.
"""
import os
import unittest
from datetime import datetime, timezone

from core.app import stars as st


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


class TestSky(unittest.TestCase):
    def test_sidereal_time_at_j2000(self):
        self.assertAlmostEqual(st.sidereal_degrees(st.J2000, 0), 280.46061837, places=5)

    def test_oppositions_and_elongations(self):
        # Opposition: the planet opposite the sun (a little off 180° — they sit off the sun's path)
        for name, when in (("Jupiter", utc(2024, 12, 7, 12)), ("Mars", utc(2025, 1, 16, 12)),
                           ("Saturn", utc(2024, 9, 8, 12)), ("Jupiter", utc(2023, 11, 3, 12))):
            self.assertGreater(st.elongation(name, when), 174, (name, when))
        self.assertAlmostEqual(st.elongation("Venus", utc(2025, 1, 10, 12)), 47.2, delta=0.5)
        self.assertAlmostEqual(st.elongation("Venus", utc(2023, 6, 4, 12)), 45.4, delta=0.5)
        self.assertAlmostEqual(st.elongation("Mercury", utc(2024, 9, 5, 12)), 18.1, delta=0.7)

    def test_north_star_height_is_the_latitude(self):
        for lat in (10, 30, 53.35, 70):
            az, alt = st.horizontal(2.5303 * 15, 89.2641, utc(2026, 12, 8, 22), lat, -6.26)
            self.assertAlmostEqual(alt, lat, delta=1.0)
            self.assertLess(min(az, 360 - az), 1.5)

    def test_sun_and_darkness(self):
        self.assertAlmostEqual(st.sun_altitude(utc(2026, 6, 21, 12, 35), 53.35, -6.26), 60.0, delta=0.5)
        self.assertEqual(st.darkness(utc(2026, 6, 21, 12, 35), 53.35, -6.26), "day")
        self.assertEqual(st.darkness(utc(2026, 12, 8, 22), 53.35, -6.26), "dark")

    def test_whats_up(self):
        up = st.whats_up(utc(2026, 12, 8, 22), 53.35, -6.26)
        names = [b.name for b in up]
        self.assertIn("Capella", names)                                 # high on a winter evening
        self.assertNotIn("Acrux", names)                                # the Southern Cross never rises in Ireland
        self.assertNotIn("Canopus", names)
        self.assertTrue(all(b.alt >= 5 for b in up))
        self.assertEqual([b.mag for b in up], sorted(b.mag for b in up))     # brightest first
        south = st.whats_up(utc(2026, 5, 8, 12), -33.87, 151.2)          # Sydney, 10 pm in May
        self.assertIn("Acrux", [b.name for b in south])
        self.assertIn("Southern Cross", st.find_south_pole_or_north(utc(2026, 5, 8, 12), -33.87, 151.2))
        self.assertIn("North Star", st.find_south_pole_or_north(utc(2026, 12, 8, 22), 53.35, -6.26))
        self.assertEqual(st.compass(350), "north")
        self.assertEqual(st.compass(135), "south-east")


class TestPanel(unittest.TestCase):
    def test_panel(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.panels.sky_panel import SkyPanel
        from ui.panels.tools_page import _Here
        nowhere = SkyPanel(_Here(lambda: None))
        self.assertIn("Set where you are", nowhere.out.big.text())
        panel = SkyPanel(_Here(lambda: (53.35, -6.26)))
        self.assertTrue(panel.out.how.text())                           # how to find north
        panel.chart.resize(400, 400)
        panel.chart.grab()                                              # paints without error


if __name__ == "__main__":
    unittest.main()
