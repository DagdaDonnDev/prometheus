"""
The group rota (roadmap item 12): fair watch and chore turns, out-and-back with
late warnings, and only offered once there's a group.
"""
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from core.you import rota as R
from core.you.people import People


class TestRota(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.r = R.Rota(self.d / "rota.json")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_watch_through_the_night_and_turns_move(self):
        night = R.watch(["Ann", "Bob", "Cat"], "22:00", "06:00", 2, day=0)
        self.assertEqual(night, [("22:00", "00:00", "Ann"), ("00:00", "02:00", "Bob"),
                                 ("02:00", "04:00", "Cat"), ("04:00", "06:00", "Ann")])
        self.assertEqual(R.watch(["Ann", "Bob", "Cat"], "22:00", "06:00", 2, day=1)[0][2], "Bob")
        self.assertEqual(R.watch(["Ann"], "23:00", "00:30", 1)[-1], ("00:00", "00:30", "Ann"))   # short last shift
        self.assertEqual(R.watch([], "22:00", "06:00", 2), [])

    def test_chores_move_on_each_day(self):
        self.assertEqual(R.chores(["Water", "Wood"], ["Ann", "Bob"], 0), [("Water", "Ann"), ("Wood", "Bob")])
        self.assertEqual(R.chores(["Water", "Wood"], ["Ann", "Bob"], 1), [("Water", "Bob"), ("Wood", "Ann")])

    def test_out_and_back(self):
        now = time.time()
        trip = self.r.set_off("Bob", "to the river", now + 3600, now=now)
        self.assertEqual([t.name for t in self.r.out_now()], ["Bob"])
        self.assertEqual(self.r.overdue(now + 60), [])
        late = self.r.overdue(now + 3600 + 25 * 60)
        self.assertEqual(late[0].late_minutes(now + 3600 + 25 * 60), 25)
        self.assertIn("25 min late", late[0].words(now + 3600 + 25 * 60))
        self.r.came_back(trip.id)
        self.assertEqual(self.r.out_now(), [])

    def test_back_by_is_today_or_tomorrow(self):
        now = datetime(2026, 12, 8, 15, 0)
        self.assertEqual(datetime.fromtimestamp(R.back_by("17:30", now)), datetime(2026, 12, 8, 17, 30))
        self.assertEqual(datetime.fromtimestamp(R.back_by("09:00", now)), datetime(2026, 12, 9, 9, 0))

    def test_page(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.panels.rota_page import RotaPage, group_names
        people = People(self.d / "people")
        people.add("John")
        people.add("Mary")
        self.assertEqual(group_names(people, "Ethan"), ["Ethan", "John", "Mary"])
        page = RotaPage(day=lambda: 0, me=lambda: "", people=people, rota=self.r)
        self.assertIn("<b>You</b>", page._tonight.text())
        page._checks["You"].setChecked(False)                     # not on the watch tonight
        self.assertNotIn("<b>You</b>", page._tonight.text())
        self.assertEqual(self.r.load()["watch"]["off"], ["You"])
        page._out_where.setText("to the village")
        page._set_off()
        self.assertEqual(self.r.out_now()[0].where, "to the village")


if __name__ == "__main__":
    unittest.main()
