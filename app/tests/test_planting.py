"""
The planting calendar (roadmap item 7): frost dates and the growing season from the
map's climate data, both hemispheres, and what goes in the ground when.
"""
import os
import unittest
from types import SimpleNamespace

from core.app import planting as pl


def normals(low, high):
    return SimpleNamespace(low=low, high=high)


DUBLIN = normals([1.5, 2.0, 3.0, 4.0, 6.0, 9.0, 11.0, 10.5, 9.0, 6.5, 3.5, 2.5],
                 [7.5, 8.0, 9.4, 12.0, 14.4, 17.0, 19.0, 19.1, 16.6, 13.5, 9.5, 7.9])
SOUTH = normals([16.5, 16.5, 15.0, 12.0, 8.0, 4.0, 3.0, 3.5, 5.0, 8.0, 12.0, 15.0],          # a cool southern place
                [26.0, 26.0, 24.0, 21.0, 17.0, 13.0, 12.0, 13.0, 16.0, 19.0, 22.0, 25.0])
TROPICS = normals([15.0] * 12, [27.0] * 12)
POLAR = normals([-20.0] * 12, [-5.0] * 12)


class TestSeason(unittest.TestCase):
    def test_dublin(self):
        s = pl.season(DUBLIN)
        self.assertEqual(pl.nice(s.last_frost), "mid April")
        self.assertEqual(pl.nice(s.first_frost), "early November")
        self.assertTrue(200 < s.frost_free_days() < 220)

    def test_southern_hemisphere_frosts_in_june(self):
        s = pl.season(SOUTH)
        self.assertIn(pl.nice(s.last_frost).split()[1], ("August", "September"))
        self.assertEqual(pl.nice(s.first_frost), "mid June")          # the night low reaches 4 °C on 15 June

    def test_no_frost_and_frost_all_year(self):
        self.assertEqual(pl.season(TROPICS).frost, "none")
        self.assertEqual(pl.season(TROPICS).growing_days, 365)
        self.assertEqual(pl.season(POLAR).frost, "all year")
        self.assertEqual(pl.season(POLAR).growing_days, 0)
        self.assertIn("unusual", pl.season(TROPICS).words()[0])

    def test_daily_curve_passes_through_the_months(self):
        d = pl.daily(list(range(12)))
        self.assertEqual(d[14], 0)            # 15 Jan
        self.assertEqual(d[134], 4)           # 15 May
        self.assertTrue(0 < d[364] < 11)      # December → January wraps round


class TestCrops(unittest.TestCase):
    def test_dublin_calendar(self):
        cal = pl.calendar(DUBLIN)
        months = lambda name, key="outside": [pl.MONTHS[m][:3] for m in cal["crops"][name][key]]
        self.assertEqual(months("Potatoes")[0], "Apr")                   # 2 weeks before the last frost is fine
        self.assertEqual(months("Tomatoes"), ["Jun", "Jul", "Aug"])        # only after the frost, warm enough
        self.assertTrue(months("Tomatoes", "indoors"))                     # started indoors first
        self.assertNotIn("Jan", months("Peas"))
        todo = pl.this_month(cal, 4)                                       # May
        self.assertIn("Peas", todo["sow"])
        self.assertIn("Potatoes", todo["plant"])

    def test_tender_crops_never_where_frost_lasts_all_year(self):
        cal = pl.calendar(POLAR)
        self.assertTrue(all(not c["outside"] for c in cal["crops"].values()))

    def test_no_indoor_starts_where_there_is_no_frost(self):
        cal = pl.calendar(TROPICS)
        self.assertFalse(cal["crops"]["Tomatoes"]["indoors"])
        self.assertTrue(cal["crops"]["Tomatoes"]["outside"])


class TestPanel(unittest.TestCase):
    def test_panel_shows_where_you_are_or_asks(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.panels.planting_panel import PlantingPanel
        from ui.panels.tools_page import _Here
        panel = PlantingPanel(_Here(lambda: None))
        self.assertIn("Set where you are", panel.out.big.text())
        self.assertFalse(panel.ask_btn.isEnabled())
        panel = PlantingPanel(_Here(lambda: (53.35, -6.26)))
        self.assertIn("frost", panel.out.big.text())
        asked = []
        panel.ask.connect(lambda tab, q: asked.append((tab, q)))
        panel.ask_btn.click()
        self.assertEqual(asked[0][0], "farming")


if __name__ == "__main__":
    unittest.main()
