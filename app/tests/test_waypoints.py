"""Getting somewhere: waypoints, trail, distance/bearing/time/climb, the sun compass (owner, 2026-12-04)."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.app import map_heights, sky, waypoints as wp


class TestWayFinding(unittest.TestCase):
    def test_distance_and_bearing(self):
        self.assertAlmostEqual(wp.km_between(0, 0, 1, 0), 111.19, places=1)
        self.assertAlmostEqual(wp.bearing(0, 0, 1, 0), 0.0, places=3)        # north
        self.assertAlmostEqual(wp.bearing(0, 0, 0, 1), 90.0, places=3)       # east
        self.assertAlmostEqual(wp.bearing(0, 0, -1, -1), 225.0, delta=0.1)   # south-west
        self.assertEqual((wp.toward(214), wp.short_toward(214)), ("south-west", "SW"))
        self.assertEqual(wp.toward(359), "north")

    def test_naismith(self):
        self.assertEqual(wp.walking_minutes(5.0, 0), 60)
        self.assertEqual(wp.walking_minutes(5.0, 600), 120)
        self.assertEqual(wp.duration(183), "3 h 03 min")
        self.assertEqual(wp.duration(40), "40 min")
        line = wp.describe(wp.Route(km=2.34, bearing=214, toward="south-west", ascent=180, descent=60, minutes=46))
        self.assertEqual(line, "2.3 km · bearing 214° (south-west) · about 46 min walking, 180 m up, 60 m down")
        far = wp.describe(wp.Route(km=850, bearing=90, toward="east"))
        self.assertNotIn("walking", far)                                     # not a walk any more

    def test_climb_from_the_heights(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            z = 12
            x, y, _, _ = map_heights.tile_of(53.07, -4.08, 12)
            ramp = np.tile(np.arange(256, dtype=np.int32) * 2, (256, 1))   # rises 2 m a pixel eastwards
            db = sqlite3.connect(tmp / "heights.sqlite")
            db.execute("CREATE TABLE tiles (z INTEGER, x INTEGER, y INTEGER, data BLOB)")
            db.execute("INSERT INTO tiles VALUES (?,?,?,?)", (z, x, y, map_heights.pack(ramp)))
            db.commit()
            db.close()
            h = wp.Heights(tmp / "heights.sqlite")
            w_lon, e_lon = map_heights.box_around(53.07, -4.08, 0.5)[1], map_heights.box_around(53.07, -4.08, 0.5)[3]
            up, down = wp.climb(53.07, w_lon, 53.07, e_lon, h)
            a, b = h.at(53.07, w_lon), h.at(53.07, e_lon)
            self.assertEqual((up, down), (b - a, 0))
            up2, down2 = wp.climb(53.07, e_lon, 53.07, w_lon, h)
            self.assertEqual((up2, down2), (0, b - a))
            h.close()
            self.assertEqual(wp.climb(10, 10, 10.01, 10.01, wp.Heights(tmp / "none.sqlite")), (None, None))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_store(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            s = wp.Waypoints(tmp / "w.sqlite")
            a = s.add("Camp", 53.07, -4.08)
            s.add("Spring", 53.08, -4.09)
            s.rename(a, "Base camp")
            self.assertEqual([w.name for w in s.all()], ["Base camp", "Spring"])
            self.assertEqual(s.near(53.07001, -4.08001).name, "Base camp")
            self.assertIsNone(s.near(53.075, -4.085))
            s.delete(a)
            self.assertEqual(len(s.all()), 1)
            s.walked(53.0, -4.0)
            s.walked(53.00001, -4.0)                      # the same spot again: not a new point
            s.walked(53.01, -4.0)
            self.assertEqual(len(s.trail()), 2)
            self.assertAlmostEqual(s.trail_km(), 1.11, places=2)
            s.clear_trail()
            self.assertEqual(s.trail(), [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestSunCompass(unittest.TestCase):
    def test_sun_position(self):
        noon = sky.sun_position(datetime(2026, 6, 21, 12, 2, tzinfo=timezone.utc), 51.5, 0.0)
        self.assertAlmostEqual(noon.azimuth, 180, delta=1)
        self.assertAlmostEqual(noon.elevation, 61.9, delta=0.5)      # 90 − 51.5 + 23.44
        morning = sky.sun_position(datetime(2026, 6, 21, 6, 0, tzinfo=timezone.utc), 51.5, 0.0)
        self.assertAlmostEqual(morning.azimuth, 75, delta=2)         # rises north of east in summer
        south = sky.sun_position(datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc), -33.87, 151.2)
        self.assertGreater(south.elevation, 70)                      # Sydney midsummer midday
        self.assertTrue(south.azimuth < 90 or south.azimuth > 270 or south.elevation > 80)

    def test_words_day_and_night(self):
        from ui.panels.sun_compass import sun_words
        az, words = sun_words(51.5, 0.0, datetime(2026, 6, 21, 12, 2, tzinfo=timezone.utc))
        self.assertAlmostEqual(az, 180, delta=1)
        self.assertIn("due south", words)
        az, words = sun_words(51.5, 0.0, datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc))
        self.assertIsNone(az)
        self.assertIn("North Star", words)
        az, words = sun_words(-33.9, 151.2, datetime(2026, 6, 21, 12, 0, tzinfo=timezone.utc))
        self.assertIn("Southern Cross", words)


class TestOnTheMap(unittest.TestCase):
    def test_flat_map_draws_you_trail_waypoints_and_the_line(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.dialogs.flat_map import FlatMap
        m = FlatMap()
        m.resize(500, 400)
        m.go_to(53.09, -4.11, zoom=11)
        m.me = (53.1229, -4.1404)
        m.trail = [(53.117, -4.129), (53.1229, -4.1404)]
        m.waypoints = [(53.0685, -4.0763, "Summit")]
        m.set_marker(53.0685, -4.0763)
        img = m.grab().toImage()
        self.assertEqual((img.width(), img.height()), (500, 400))


class TestPickEditDelete(unittest.TestCase):
    """Owner, 2026-12-11: "on map need to be able to select and edit and delete waypoints" — a click
    found a waypoint only within 30 m (under a pixel at most zooms), so flags couldn't be picked."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_store_move_edit_get(self):
        s = wp.Waypoints(self.tmp / "w.sqlite")
        a = s.add("Camp", 53.07, -4.08)
        s.edit(a, "Base camp", "stream 50 m north")
        s.move(a, 53.1, -4.1)
        w = s.get(a)
        self.assertEqual((w.name, w.note, w.lat, w.lon), ("Base camp", "stream 50 m north", 53.1, -4.1))
        self.assertIsNone(s.get(999))

    def _press(self, m, x, y, to=None):
        from PySide6.QtCore import QPointF, Qt, QEvent
        from PySide6.QtGui import QMouseEvent

        def ev(kind, pt):
            return QMouseEvent(kind, QPointF(*pt), QPointF(*pt), Qt.LeftButton,
                               Qt.LeftButton if kind != QEvent.MouseButtonRelease else Qt.NoButton, Qt.NoModifier)
        m.mousePressEvent(ev(QEvent.MouseButtonPress, (x, y)))
        if to:
            m.mouseMoveEvent(ev(QEvent.MouseMove, ((x + to[0]) / 2, (y + to[1]) / 2)))
            m.mouseMoveEvent(ev(QEvent.MouseMove, to))
        m.mouseReleaseEvent(ev(QEvent.MouseButtonRelease, to or (x, y)))

    def test_click_picks_drag_moves_only_the_picked_one(self):
        from ui.dialogs.flat_map import FlatMap
        m = FlatMap()
        m.resize(500, 400)
        m.go_to(53.07, -4.08, zoom=8)
        m.waypoints = [(53.07, -4.08, "Camp", 7)]
        clicked, moved, spots = [], [], []
        m.waypoint_clicked.connect(clicked.append)
        m.waypoint_moved.connect(lambda *a: moved.append(a))
        m.location_clicked.connect(lambda *a: spots.append(a))
        sx, sy = m._near(*m._world(53.07, -4.08))[0]
        self._press(m, sx + 5, sy - 12)                       # on the flag
        self.assertEqual((clicked, spots), ([7], []))
        centre = (m.cx, m.cy)
        self._press(m, sx + 5, sy - 12, to=(sx + 65, sy - 12))  # not picked yet: the map pans
        self.assertEqual(moved, [])
        self.assertNotEqual((m.cx, m.cy), centre)
        m.go_to(53.07, -4.08, zoom=8)
        m.picked_waypoint = 7
        sx, sy = m._near(*m._world(53.07, -4.08))[0]
        self._press(m, sx + 5, sy - 12, to=(sx + 65, sy + 28))  # picked: the flag moves
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0][0], 7)
        self.assertGreater(moved[0][2], -4.08)                 # east
        self.assertLess(moved[0][1], 53.07)                    # south
        self._press(m, 30, 30)                                 # elsewhere: an ordinary spot
        self.assertEqual(len(spots), 1)

    def test_panel_edit_and_delete(self):
        from unittest import mock
        from ui.dialogs import map_view
        from core.app.map_engine import MapEngine
        widget = map_view.MapWidget(MapEngine())
        widget.info_panel.store = wp.Waypoints(self.tmp / "w.sqlite")
        wid = widget.info_panel.store.add("Camp", 53.07, -4.08)
        widget.refresh_overlays()
        widget._on_waypoint_clicked(wid)
        self.assertEqual(widget.canvas.picked_waypoint, wid)
        self.assertTrue(widget.info_panel._rename_btn.isVisibleTo(widget.info_panel))
        self.assertIn("Camp", widget.info_panel._waypoint_row.words.text())
        with mock.patch.object(map_view.EditWaypointDialog, "exec", return_value=True), \
             mock.patch.object(map_view.EditWaypointDialog, "values", return_value=("Spring", "dry in August")):
            widget.info_panel._edit_waypoint()
        self.assertEqual(widget.info_panel.store.get(wid).note, "dry in August")
        self.assertIn("Spring", widget.info_panel._waypoint_row.words.text())
        widget._on_waypoint_moved(wid, 53.2, -4.2)
        self.assertEqual(widget.info_panel.store.get(wid).lat, 53.2)
        self.assertEqual(widget.canvas.waypoints[0][:2], (53.2, -4.2))
        with mock.patch("ui.layout_helpers.confirm_danger", return_value=True):
            widget.info_panel._delete_waypoint()
        self.assertEqual(widget.info_panel.store.all(), [])
        self.assertIsNone(widget.canvas.picked_waypoint)
        self.assertEqual(widget.canvas.waypoints, [])


if __name__ == "__main__":
    unittest.main()
