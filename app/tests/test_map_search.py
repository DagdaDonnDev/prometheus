"""Searching the map (owner, 2026-12-04: "searching on the map still doesn't work")."""

import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.app import map_engine


class TestMapSearch(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "vector").mkdir()
        app = Path(__file__).resolve().parent.parent
        towns = app / "map" / "vector" / "ne_10m_populated_places_simple.geojson"
        if towns.exists():
            shutil.copy(towns, self.tmp / "vector")
        else:   # a tiny stand-in with the same fields
            (self.tmp / "vector" / "ne_10m_populated_places_simple.geojson").write_text(
                '{"features": ['
                '{"properties": {"name": "Cork", "iso_a2": "IE", "adm0name": "Ireland", "pop_max": 188907},'
                ' "geometry": {"coordinates": [-8.47, 51.9]}},'
                '{"properties": {"name": "S\\u00e3o Paulo", "iso_a2": "BR", "adm0name": "Brazil", "pop_max": 18845000},'
                ' "geometry": {"coordinates": [-46.6, -23.6]}},'
                '{"properties": {"name": "Dublin", "iso_a2": "IE", "adm0name": "Ireland", "pop_max": 1059000},'
                ' "geometry": {"coordinates": [-6.25, 53.35]}},'
                '{"properties": {"name": "Dublin", "iso_a2": "US", "adm0name": "United States of America", '
                '"pop_max": 22623}, "geometry": {"coordinates": [-82.9, 32.5]}}]}', encoding="utf-8")
        self.p = mock.patch.object(map_engine, "MAP_DIR", self.tmp)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_without_the_place_list_the_towns_on_the_map_are_searched(self):
        e = map_engine.MapEngine()
        self.assertFalse(e.has_place_list())
        self.assertEqual(e.search_locations("cork")[0].country, "IE")
        self.assertEqual(e.search_locations("sao paulo")[0].name, "São Paulo")     # accents don't matter
        self.assertEqual(e.search_locations("Dublin, United States of America")[0].country, "US")
        self.assertEqual(e.search_locations("Dublin, us")[0].country, "US")
        self.assertEqual(e.search_locations("Dublin")[0].country, "IE")            # the bigger one by default
        self.assertEqual(e.search_locations("nowhere-xyz"), [])
        self.assertEqual(e.search_locations("  , IE"), [])

    def test_with_geonames_an_exact_name_beats_a_bigger_one_containing_it(self):
        db = sqlite3.connect(str(self.tmp / "locations.db"))
        db.execute("CREATE TABLE locations (id INTEGER PRIMARY KEY, name TEXT NOT NULL, lat REAL NOT NULL, "
                   "lon REAL NOT NULL, feature TEXT, country TEXT, population INTEGER DEFAULT 0, "
                   "elevation INTEGER DEFAULT 0, timezone TEXT)")
        db.executemany("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)", [
            (1, "Corkscrew Junction", 10, 10, "PPL", "US", 900000, 0, ""),
            (2, "Cork", 51.9, -8.47, "PPLA2", "IE", 190000, 0, ""),
            (3, "Corkery Spring", 52, -8, "SPNG", "IE", 0, 0, ""),
        ])
        db.commit()
        db.close()
        e = map_engine.MapEngine()
        self.assertTrue(e.has_place_list())
        self.assertEqual([l.name for l in e.search_locations("cork")][:3],
                         ["Cork", "Corkscrew Junction", "Corkery Spring"])

    def _db(self, rows):
        db = sqlite3.connect(str(self.tmp / "locations.db"))
        db.execute("CREATE TABLE locations (id INTEGER PRIMARY KEY, name TEXT NOT NULL, lat REAL NOT NULL, "
                   "lon REAL NOT NULL, feature TEXT, country TEXT, population INTEGER DEFAULT 0, "
                   "elevation INTEGER DEFAULT 0, timezone TEXT)")
        db.executemany("INSERT INTO locations VALUES (?,?,?,?,?,?,?,?,?)", rows)
        db.commit()
        db.close()

    def test_landmarks_nearest_first_and_told_apart(self):
        # Hundreds of springs are called "Spring": the one near the map's centre first
        self._db([(1, "Spring", 42.4, 19.2, "SPNG", "ME", 0, 974, ""),
                  (2, "Spring", 52.1, -9.5, "SPNG", "IE", 0, 120, ""),
                  (3, "Springfield", 39.8, -89.6, "PPLA", "US", 116000, 0, ""),
                  (4, "Carrauntoohil", 51.99, -9.74, "PK", "IE", 0, 1038, "")])
        e = map_engine.MapEngine()
        got = e.search_locations("spring", near=(51.9, -8.5))
        self.assertEqual([(l.name, l.country) for l in got][:2], [("Spring", "IE"), ("Spring", "ME")])
        self.assertEqual(len(e.exact(got, "Spring")), 2)                   # two the same → a list to pick
        line = e.describe_result(got[0], near=(51.9, -8.5))
        self.assertTrue(line.startswith("Spring — spring"), line)
        self.assertRegex(line, r"\d+ km west$")
        peak = e.search_locations("carrauntoohil")[0]
        self.assertEqual(e.describe_result(peak).split(" · ")[0], "Carrauntoohil — peak, 1,038 m")


class TestMapSearchBox(unittest.TestCase):
    def test_the_box_on_the_map_page_goes_there(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.dialogs.map_view import MapWidget
        w = MapWidget(map_engine.MapEngine(), compact=True)
        w.resize(900, 600)
        w._search.setText("53.35, -6.26")
        w._search.returnPressed.emit()
        self.assertAlmostEqual(w.canvas.marker[0], 53.35, places=2)
        self.assertAlmostEqual(w.canvas.marker[1], -6.26, places=2)

    def test_return_in_any_box_isnt_taken_by_the_window(self):
        # A window-wide Return shortcut (to send chat messages) took Return from
        # every box: the map search never ran (owner, 2026-12-04)
        src = (Path(__file__).resolve().parent.parent / "ui" / "main_window.py").read_text(encoding="utf-8")
        self.assertNotIn('QKeySequence("Return")', src)

    def test_info_button_on_the_map_page_hides_the_place_panel(self):
        from types import SimpleNamespace
        from ui.main_window import MainWindow
        shown = []
        w = SimpleNamespace(_page="Map", config=SimpleNamespace(map_info_open=True, save=lambda: None),
                            _map_widget=SimpleNamespace(info_panel=SimpleNamespace(setVisible=shown.append)),
                            _sidebar_btn=SimpleNamespace(setChecked=lambda on: None))
        MainWindow._toggle_sidebar(w)
        MainWindow._toggle_sidebar(w)
        self.assertEqual(shown, [False, True])


if __name__ == "__main__":
    unittest.main()


class TestWhySlow(unittest.TestCase):
    """Owner, 2026-12-04: "why is the models sometimes fast and sometimes not"."""

    def test_how_much_is_on_the_graphics_card(self):
        import json
        from core.app import hardware

        class _Resp:
            def __init__(self, data):
                self.data = json.dumps(data).encode()

            def read(self):
                return self.data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        ps = {"models": [{"name": "qwen3:4b-instruct", "size": 4_000_000_000, "size_vram": 2_480_000_000},
                         {"name": "lfm", "size": 1_000_000_000, "size_vram": 1_000_000_000}]}
        opener = mock.Mock()
        opener.open.return_value = _Resp(ps)
        with mock.patch("urllib.request.build_opener", return_value=opener):
            self.assertAlmostEqual(hardware.gpu_share("http://x", "qwen3:4b-instruct"), 0.62)
            self.assertEqual(hardware.gpu_share("http://x", "lfm"), 1.0)
            self.assertIsNone(hardware.gpu_share("http://x", "not-loaded"))
        self.assertIn("62%", hardware.slow_note(0.62))
        self.assertIn("processor", hardware.slow_note(0.0))
        self.assertEqual(hardware.slow_note(1.0), "")
        self.assertEqual(hardware.slow_note(None), "")
