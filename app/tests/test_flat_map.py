"""
The flat map, redrawn from real data (owner, 2026-12-03: "redraw please").
core/app/map_layers.py (what's drawn) and ui/dialogs/flat_map.py (drawing it).
"""

import json
import math
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class TestPositions(unittest.TestCase):
    def test_degrees_and_world_fractions_round_trip(self):
        from core.app.map_layers import to_lonlat, to_world
        for lon, lat in ((-4.076, 53.068), (151.2, -33.87), (0, 0), (179.9, 84.0)):
            x, y = to_world(lon, lat)
            back = to_lonlat(float(x), float(y))
            self.assertAlmostEqual(back[0], lon, places=6)
            self.assertAlmostEqual(back[1], lat, places=6)
        self.assertEqual(tuple(map(float, to_world(-180, 0))), (0.0, 0.5))


class TestTrimming(unittest.TestCase):
    def _inside(self, ring, points):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QPainterPath, QPolygonF
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        path.addPolygon(QPolygonF([QPointF(a, b) for a, b in ring]))
        return [path.contains(QPointF(a, b)) for a, b in points]

    def test_trimming_never_changes_what_is_filled_inside_the_tile(self):
        _app()
        from core.app.map_layers import trim_to_box
        rng = np.random.default_rng(4)
        box = (0.4, 0.4, 0.6, 0.6)
        grid = [(0.4 + i * 0.2 / 24, 0.4 + j * 0.2 / 24) for i in range(1, 24) for j in range(1, 24)]
        for _ in range(25):
            # A wiggly coastline-like ring, much bigger than the tile
            t = np.linspace(0, 2 * math.pi, 900, endpoint=False)
            r = 0.3 + 0.08 * np.sin(t * rng.integers(3, 9)) + rng.normal(0, 0.01, t.size)
            ring = np.column_stack([0.5 + r * np.cos(t) + rng.normal(0, 0.05),
                                    0.5 + r * np.sin(t) + rng.normal(0, 0.05)])
            trimmed = trim_to_box(ring, *box, pixel=1e-9)
            self.assertLess(len(trimmed), len(ring))
            self.assertEqual(self._inside(ring, grid), self._inside(trimmed, grid))

    def test_a_ring_all_around_the_tile_still_covers_it(self):
        _app()
        from core.app.map_layers import trim_to_box
        t = np.linspace(0, 2 * math.pi, 5000, endpoint=False)
        ring = np.column_stack([0.5 + 0.4 * np.cos(t), 0.5 + 0.4 * np.sin(t)])
        trimmed = trim_to_box(ring, 0.49, 0.49, 0.51, 0.51, pixel=1e-9)
        self.assertLess(len(trimmed), 20)
        self.assertEqual(self._inside(trimmed, [(0.5, 0.5)]), [True])


class TestRelief(unittest.TestCase):
    def test_flat_ground_and_slopes_facing_the_light(self):
        from core.app.map_layers import hillshade
        flat = hillshade(np.full((256, 256), 100.0), 12, 53)
        self.assertAlmostEqual(float(flat.mean()), math.sin(math.radians(45)), places=3)
        rows = np.arange(256, dtype=np.float64)[:, None].repeat(256, axis=1)
        facing_north = hillshade(rows * 5.0, 12, 53)            # rising to the south → faces north(-west light)
        facing_south = hillshade((255 - rows) * 5.0, 12, 53)
        self.assertGreater(facing_north[128, 128], facing_south[128, 128])


class TestLayers(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "vector").mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_heights_fall_back_to_a_coarser_tile(self):
        from core.app import map_heights, map_layers
        db = map_heights.open_store(self.dir / "heights.sqlite")
        h = np.tile(np.arange(256, dtype=np.float64), (256, 1))      # rises to the east
        db.execute("INSERT INTO tiles VALUES (2,1,1,?)", (map_heights.pack(h),))
        db.commit()
        db.close()
        layers = map_layers.Layers(self.dir)
        self.assertTrue(np.array_equal(layers.heights(2, 1, 1), h))
        piece = layers.heights(4, 5, 4)              # the north-east quarter of the level-2 tile, enlarged
        self.assertEqual(piece.shape, (256, 256))
        self.assertEqual(piece[0, 0], 64)
        self.assertIsNone(layers.heights(4, 0, 0))   # nothing covers it

    def test_place_names_prefer_geonames_else_natural_earth(self):
        from core.app import map_layers
        towns = {"features": [
            {"properties": {"name": "Big City", "pop_max": 3_000_000}, "geometry": {"coordinates": [-6.26, 53.35]}},
            {"properties": {"name": "Village", "pop_max": 900}, "geometry": {"coordinates": [-6.3, 53.3]}}]}
        (self.dir / "vector" / "ne_10m_populated_places_simple.geojson").write_text(json.dumps(towns))
        places = map_layers.Places(self.dir)
        self.assertEqual([p[0] for p in places.visible(-7, 53, -6, 54, zoom=4)], ["Big City"])
        self.assertEqual([p[0] for p in places.visible(-7, 53, -6, 54, zoom=12)], ["Big City", "Village"])
        db = sqlite3.connect(self.dir / "locations.db")
        db.execute("CREATE TABLE locations (id INTEGER, name TEXT, lat REAL, lon REAL, feature TEXT, country TEXT,"
                   " population INTEGER, elevation INTEGER, timezone TEXT)")
        db.execute("INSERT INTO locations VALUES (1,'Tobar',53.3,-6.4,'SPNG','IE',0,0,'')")
        db.execute("INSERT INTO locations VALUES (2,'Naas',53.2,-6.66,'PPLA','IE',21000,0,'')")
        db.commit()
        db.close()
        # GeoNames' list wins; only towns are written as place names (2026-12-04) —
        # a spring is a landmark, drawn by its own layer
        self.assertEqual([p[0] for p in places.visible(-7, 53, -6, 54, zoom=12)], ["Naas"])
        self.assertEqual([m[0] for m in map_layers.Landmarks(self.dir).visible(-7, 53, -6, 54, 12)], ["Tobar"])

    def test_the_close_up_comes_from_openstreetmap_when_zoomed_in(self):
        from core.app import map_heights, map_layers
        from tools.bootstrap_map import store_local
        store_local({"elements": [
            {"type": "node", "id": 1, "lat": 53.07, "lon": -4.07, "tags": {"natural": "spring"}},
            {"type": "way", "id": 2, "tags": {"waterway": "stream"},
             "geometry": [{"lat": 53.06, "lon": -4.08}, {"lat": 53.075, "lon": -4.06}]}]},
            self.dir / "local.sqlite")
        layers = map_layers.Layers(self.dir)
        x, y, _, _ = map_heights.tile_of(53.07, -4.07, 13)
        shapes, points = layers.local(13, x, y)
        self.assertEqual([s[0] for s in shapes], ["stream"])
        self.assertEqual([p[0] for p in points], ["water"])
        x9, y9, _, _ = map_heights.tile_of(53.07, -4.07, 9)
        self.assertEqual(layers.local(9, x9, y9), ([], []))          # too far out

    def test_the_summary_says_what_is_there(self):
        from core.app.map_layers import summary
        line = summary(self.dir)
        self.assertIn("Outlines: built-in", line)
        self.assertIn("Heights: not downloaded", line)
        self.assertIn("tools/bootstrap_map.py", line)

    def test_land_only_heights_count_as_complete(self):
        # Only land tiles are fetched; a full level 8 download read as "level 3"
        import sqlite3
        from core.app.map_heights import LAND_TILES
        from core.app.map_layers import summary
        d = Path(tempfile.mkdtemp())
        db = sqlite3.connect(d / "heights.sqlite")
        db.execute("CREATE TABLE tiles (z INTEGER, x INTEGER, y INTEGER, data BLOB)")
        db.executemany("INSERT INTO tiles VALUES (?, ?, 0, x'00')",
                       [(z, i) for z in range(6) for i in range(LAND_TILES[z])])
        db.commit()
        db.close()
        self.assertIn("Heights: world to level 5", summary(d))


class TestDrawing(unittest.TestCase):
    def test_a_tile_from_the_built_in_world(self):
        _app()
        from core.app import map_layers
        from ui import theme
        from ui.dialogs import flat_map
        theme.state.name = "dark"
        layers = map_layers.Layers(Path(tempfile.mkdtemp()))
        c = flat_map._colours()
        img = flat_map.render_tile(layers, 3, 4, 2, c)          # Europe
        self.assertEqual((img.width(), img.height()), (256, 256))
        colours = {img.pixel(x, y) for x in range(0, 256, 16) for y in range(0, 256, 16)}
        self.assertIn(c["ocean"].rgb(), colours)
        self.assertIn(c["land"].rgb(), colours)

    def test_clicking_tells_where(self):
        _app()
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        from core.app import map_layers
        from ui.dialogs.flat_map import FlatMap
        m = FlatMap(map_layers.Layers(Path(tempfile.mkdtemp())))
        m.resize(600, 400)
        m.go_to(53.0, -4.0, 9)
        got = []
        m.location_clicked.connect(lambda lat, lon: got.append((lat, lon)))
        centre = QPointF(300, 200)
        for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            ev = QMouseEvent(kind, centre, centre, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
            (m.mousePressEvent if kind == QEvent.MouseButtonPress else m.mouseReleaseEvent)(ev)
        self.assertAlmostEqual(got[0][0], 53.0, places=3)
        self.assertAlmostEqual(got[0][1], -4.0, places=3)
        self.assertEqual(m.marker, got[0])
        for _ in range(40):
            m.zoom_in()
        self.assertEqual(m.zoom, 15)


class TestSwitchesAndWrapping(unittest.TestCase):
    """Owner, 2026-12-03: wireframe on the flat map too, switches for borders,
    rivers, heights…, and "if you keep going down you hit the top"."""

    def test_wireframe_draws_lines_on_the_background(self):
        _app()
        from core.app import map_layers
        from ui import theme
        from ui.dialogs import flat_map
        theme.state.name = "dark"
        layers = map_layers.Layers(Path(tempfile.mkdtemp()))
        c = flat_map._colours("wireframe", {})
        img = flat_map.render_tile(layers, 3, 4, 2, c)
        colours = {img.pixel(x, y) for x in range(256) for y in range(256)}
        self.assertIn(c["bg"].rgb(), colours)                    # no sea fill
        self.assertNotIn(c["land"].rgb(), colours)               # no land fill
        self.assertIn(c["accent"].rgb(), colours)                # the coast

    def test_contours_follow_the_heights(self):
        from ui.dialogs import flat_map
        self.assertEqual(flat_map.contour_step(3), 1000)
        self.assertEqual(flat_map.contour_step(13), 20)
        _app()
        from ui import theme
        theme.state.name = "dark"
        c = flat_map._colours("wireframe", {})
        slope = np.tile(np.linspace(0, 2000, 256, dtype=np.float32), (256, 1))   # rising to the east
        img = flat_map._contours(slope, 3, c)
        lines = [x for x in range(255) if (img.pixel(x, 128) >> 24) & 0xFF]
        self.assertEqual(len(lines), 2)                          # 1000 m and 2000 m (the last)… once each
        flat = flat_map._contours(np.full((256, 256), 300.0, np.float32), 3, c)
        self.assertFalse(any((flat.pixel(x, y) >> 24) & 0xFF for x in range(0, 256, 8) for y in range(0, 256, 8)))

    def test_a_layer_switched_off_is_not_drawn(self):
        _app()
        from core.app import map_layers
        from ui import theme
        from ui.dialogs import flat_map
        theme.state.name = "dark"
        layers = map_layers.Layers(Path(tempfile.mkdtemp()))
        on = flat_map.render_tile(layers, 3, 4, 2, flat_map._colours("solid", {}))
        off = flat_map.render_tile(layers, 3, 4, 2, flat_map._colours("solid", {"rivers": False, "borders": False}))
        self.assertNotEqual(on, off)
        c = flat_map._colours("solid", {"rivers": False, "borders": False, "lakes": False, "ice": False})
        bare = flat_map.render_tile(layers, 3, 4, 2, c)
        colours = {bare.pixel(x, y) for x in range(256) for y in range(256)}
        self.assertNotIn(c["river"].rgb(), colours)

    def test_going_down_past_the_bottom_comes_back_at_the_top(self):
        _app()
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        from core.app import map_layers
        from ui.dialogs.flat_map import FlatMap
        m = FlatMap(map_layers.Layers(Path(tempfile.mkdtemp())))
        m.resize(600, 400)
        m.go_to(-84.0, 10.0, 3)
        for _ in range(60):
            m.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.NoModifier))
        self.assertTrue(0.0 <= m.cy < 0.5)                       # now in the north
        lat, lon = m._lat_lon_at(300, 200)
        self.assertGreater(lat, 0)
        self.assertGreater(len(m._copies()), 0)
        m.zoom = 1.0                                             # zoomed right out: copies above and below
        self.assertTrue(len({ky for _, ky in m._copies()}) >= 1)


if __name__ == "__main__":
    unittest.main()


class TestReliefDetail(unittest.TestCase):
    """Owner, 2026-12-03: "missing so much details on height map wise, like ireland just looks flat"."""

    def test_coarse_heights_are_enlarged_smoothly_not_in_blocks(self):
        from core.app.map_layers import enlarge
        piece = np.array([[0.0, 100.0], [100.0, 200.0]])
        big = enlarge(piece, 4)
        self.assertEqual(big.shape, (8, 8))
        self.assertEqual(big[0, 0], 0.0)
        self.assertEqual(big[-1, -1], 200.0)
        steps = np.diff(big[3])                           # along a row: a slope, not one jump
        self.assertTrue((steps >= 0).all())
        self.assertGreater((steps > 0).sum(), 2)

    def test_low_hills_get_their_own_colours(self):
        from core.app.map_layers import height_tint
        t = height_tint(np.array([0.0, 100.0, 300.0, 1000.0, 3000.0]))
        self.assertEqual(t[0], 0.0)
        self.assertGreater(t[1], 0.25)                    # 100 m is already well on the way
        self.assertGreater(t[2] - t[1], 0.15)             # 100 → 300 m reads as a change
        self.assertAlmostEqual(float(t[-1]), 1.0, places=5)


class TestGlobe(unittest.TestCase):
    """Owner: "left clicking doesnt work for the globe", "the globe is laggy"."""

    def test_clicking_the_globe_finds_the_spot(self):
        _app()
        from ui.dialogs.globe_view import GlobeWidget
        g = GlobeWidget()
        g.resize(800, 600)
        g.face(53.0, -8.0)
        self.assertEqual(g.lat_lon_at(400, 300), (53.0, -8.0))
        self.assertIsNone(g.lat_lon_at(5, 5))             # off the ball
        lat, lon = g.lat_lon_at(400, 250)                 # above the centre: further north
        self.assertGreater(lat, 53.0)
        got = []
        g.location_clicked.connect(lambda a, b: got.append((a, b)))
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        at = QPointF(400, 300)
        g.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, at, at, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        g.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, at, at, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(got, [(53.0, -8.0)])
        self.assertEqual(g.marker, (53.0, -8.0))

    def test_paths_are_built_in_one_go(self):
        _app()
        import time
        from ui.dialogs.globe_view import GlobeWidget, path_from
        p = path_from(np.array([0.0, 10, 10]), np.array([0.0, 0, 10]), np.array([True, False, False]))
        self.assertEqual(p.elementCount(), 3)
        g = GlobeWidget()
        g.resize(800, 600)
        g.show()
        g.repaint()
        t = time.perf_counter()
        for _ in range(5):
            g.lon0 += 10
            g.repaint()
        self.assertLess((time.perf_counter() - t) / 5, 0.1)      # was ~0.12 s a frame point by point


class TestPlaceNames(unittest.TestCase):
    def test_derry_is_derry(self):
        """Owner, 2026-12-03: "its just derry not london derry"."""
        from core.app import map_layers
        d = Path(tempfile.mkdtemp())
        (d / "vector").mkdir()
        towns = {"features": [{"properties": {"name": "Londonderry/Derry", "pop_max": 90000},
                               "geometry": {"coordinates": [-7.32, 55.0]}}]}
        (d / "vector" / "ne_10m_populated_places_simple.geojson").write_text(json.dumps(towns))
        self.assertEqual([p[0] for p in map_layers.Places(d).visible(-8, 54, -7, 56, zoom=8)], ["Derry"])
        db = sqlite3.connect(d / "locations.db")
        db.execute("CREATE TABLE locations (id INTEGER, name TEXT, lat REAL, lon REAL, feature TEXT, country TEXT,"
                   " population INTEGER, elevation INTEGER, timezone TEXT)")
        db.execute("INSERT INTO locations VALUES (1,'Londonderry',55.0,-7.32,'PPL','GB',90000,0,'')")
        db.commit()
        db.close()
        self.assertEqual([p[0] for p in map_layers.Places(d).visible(-8, 54, -7, 56, zoom=8)], ["Derry"])


class TestGlobeZoom(unittest.TestCase):
    """Owner, 2026-12-03: "any way we can zoom more on the globe?"."""

    def test_zooms_far_in_and_still_finds_the_spot(self):
        _app()
        from ui.dialogs import globe_view as gv
        g = gv.GlobeWidget()
        g.resize(800, 600)
        g.face(53.35, -6.26)
        for _ in range(40):
            g.wheelEvent(type("W", (), {"angleDelta": lambda self: type("P", (), {"y": lambda s: 120})()})())
        self.assertEqual(g.zoom, gv.MAX_ZOOM)
        self.assertGreaterEqual(gv.MAX_ZOOM, 40)
        lat, lon = g.lat_lon_at(400 + 100, 300)                  # 100 px east of Dublin, zoomed right in
        self.assertAlmostEqual(lat, 53.35, delta=0.2)
        self.assertTrue(-6.26 < lon < -5.0)

    def test_rings_out_of_view_are_skipped(self):
        _app()
        from ui.dialogs import globe_view as gv
        g = gv.GlobeWidget()
        g.resize(800, 600)
        g.face(53.35, -6.26)
        r, cx, cy = g._geometry()
        everything = g._project_layer("land", r, cx, cy)[0]
        g.zoom = 30
        r, cx, cy = g._geometry()
        close = g._project_layer("land", r, cx, cy)[0]
        self.assertLess(len(close), len(everything) / 2)          # (Eurasia is one ring — always partly in view)
        self.assertGreater(len(close), 0)


class TestNoFreezeFromAUsbStick(unittest.TestCase):
    """Owner, 2026-12-11: "giant freeze when going to map on usb" — the status line
    counted every height tile, and every redraw read the places file, on the
    window's thread."""

    def test_height_levels_are_counted_once_and_never_on_the_ui_path(self):
        from core.app.map_heights import LAND_TILES
        from core.app import map_layers
        d = Path(tempfile.mkdtemp())
        db = sqlite3.connect(d / "heights.sqlite")
        db.execute("CREATE TABLE tiles (z INTEGER, x INTEGER, y INTEGER, data BLOB)")
        db.executemany("INSERT INTO tiles VALUES (?, ?, 0, x'00')",
                       [(z, i) for z in range(5) for i in range(LAND_TILES[z])])
        db.commit()
        db.close()
        self.assertIn("Heights: checking", map_layers.summary(d, quick=True))     # not counted yet
        self.assertIn("world to level 4", map_layers.summary(d))                 # counted (thread's job)
        self.assertTrue((d / map_layers.LEVELS_CACHE).exists())
        self.assertIn("world to level 4", map_layers.summary(d, quick=True))     # remembered
        # the file changes (more downloaded) → counted again
        db = sqlite3.connect(d / "heights.sqlite")
        db.executemany("INSERT INTO tiles VALUES (5, ?, 0, x'0000')", [(i,) for i in range(LAND_TILES[5])])
        db.commit()
        db.close()
        os.utime(d / "heights.sqlite", (1, 1))
        self.assertIn("Heights: checking", map_layers.summary(d, quick=True))
        self.assertIn("world to level 5", map_layers.summary(d))

    def test_a_slow_lookup_never_holds_up_drawing(self):
        import threading
        import time
        from core.app.map_layers import Lookups
        go, arrived = threading.Event(), threading.Event()

        def slow(west, south, east, north, zoom):
            go.wait(5)                                   # a cold USB read
            return [("Derry", -7.3, 55.0, 85000, "PPL")]
        look = Lookups(on_ready=arrived.set)
        start = time.perf_counter()
        self.assertEqual(look.get("places", slow, -10, 50, 0, 58, 6), [])   # nothing yet, no wait
        self.assertLess(time.perf_counter() - start, 0.2)
        go.set()
        self.assertTrue(arrived.wait(5))
        rows = look.get("places", slow, -10, 50, 0, 58, 6)
        self.assertEqual(rows[0][0], "Derry")
        # a small move reuses it; somewhere new shows the last names meanwhile
        self.assertEqual(look.get("places", slow, -9.9, 50.1, 0.1, 58.1, 6), rows)
        arrived.clear()
        self.assertEqual(look.get("places", slow, 20, 40, 30, 48, 6), rows)
        self.assertTrue(arrived.wait(5))

    def test_the_map_draws_while_names_are_looked_up(self):
        import threading
        import time
        app = _app()
        from ui.dialogs.flat_map import FlatMap
        from core.app import map_layers
        go = threading.Event()

        class SlowPlaces:
            def visible(self, *a):
                go.wait(5)
                return [("Slowtown", -8.0, 53.0, 2_000_000, "PPL")]
        layers = map_layers.Layers(Path(tempfile.mkdtemp()))
        layers.places = SlowPlaces()
        m = FlatMap(layers)
        m.resize(500, 400)
        m.go_to(53.0, -8.0, 5)
        start = time.perf_counter()
        m.grab()
        self.assertLess(time.perf_counter() - start, 2)
        go.set()
        end = time.time() + 5
        while time.time() < end and not m._lookups._done:
            app.processEvents()
            time.sleep(0.02)
        self.assertTrue(m._lookups._done)
