"""
tools/bootstrap_map.py and core/app/map_heights.py (owner, 2026-12-02: "prep the
bootstrap with the map settings and sources"). Every download goes to a small
local web server standing in for Natural Earth, GeoNames, the terrain tiles,
Overpass and WorldClim, so these run offline.
"""

import gzip
import http.server
import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

import numpy as np


def _centre_of(z: int, x: int, y: int):
    """(lat, lon) in the middle of a tile."""
    from core.app.map_layers import to_lonlat
    lon, lat = to_lonlat((x + 0.5) / 2 ** z, (y + 0.5) / 2 ** z)
    return lat, lon


def _terrarium_png(heights: np.ndarray) -> bytes:
    """Heights (metres, 256 × 256) → a terrarium PNG, made with Qt like the reader."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    v = heights.astype(np.float64) + 32768
    r = np.floor(v / 256)
    g = np.floor(v - r * 256)
    b = np.round((v - r * 256 - g) * 256)
    rgb = np.ascontiguousarray(np.stack([r, g, b], -1).clip(0, 255).astype(np.uint8))
    image = QImage(rgb.data, 256, 256, 256 * 3, QImage.Format_RGB888).copy()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    image.save(buf, "PNG")
    return bytes(data)


class _Server:
    """A local web server: routes {path: bytes or callable(handler) -> bytes}."""

    def __init__(self, routes):
        self.routes, self.hits = routes, []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self):
                path = self.path.split("?")[0]
                outer.hits.append(path)
                body = outer.routes.get(path)
                if callable(body):
                    body = body(self)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                start = 0
                rng = self.headers.get("Range")
                if rng:
                    start = int(rng.split("=")[1].split("-")[0])
                    self.send_response(206)
                else:
                    self.send_response(200)
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                self.wfile.write(body[start:])

            do_GET = _answer

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                self._answer()

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


class _InTemp(unittest.TestCase):
    """Each test runs in an empty folder (the bootstrap's paths are relative)."""

    def setUp(self):
        from tools import bootstrap_map
        self.bm = bootstrap_map
        self.old = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        os.makedirs("map")
        # Plain-proxy-free: talk to 127.0.0.1 directly
        self._env = mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        os.chdir(self.old)
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestHeights(unittest.TestCase):
    def test_packing_keeps_every_metre(self):
        from core.app import map_heights as m
        rng = np.random.default_rng(1)
        h = rng.integers(-1000, 9500, (256, 256)).astype(np.float64)
        back = m.unpack(m.pack(h))
        expect = np.clip(h, m.SEA_FLOOR, m.HIGHEST)
        self.assertTrue(np.array_equal(back, expect))
        self.assertEqual(m.SEA_FLOOR, -450)            # the Dead Sea shore (-430 m) survives

    def test_terrarium_pngs_are_read_exactly(self):
        from core.app import map_heights as m
        h = np.tile(np.arange(256) * 10 - 300, (256, 1)).astype(np.float64)
        self.assertTrue(np.array_equal(np.round(m.decode_terrarium(_terrarium_png(h))), h))

    def test_tile_maths(self):
        from core.app import map_heights as m
        self.assertEqual(m.tile_of(10, 10, 0)[:2], (0, 0))
        self.assertEqual(m.tile_of(51.5074, -0.1278, 10)[:2], (511, 340))     # London
        s, w, n, e = m.box_around(53.0, -4.0, 10)
        self.assertAlmostEqual(n - s, 20 / 111.32, places=3)
        tiles = m.tiles_for_box(s, w, n, e, 12)
        self.assertTrue(all(z == 12 for z, _, _ in tiles) and 4 <= len(tiles) <= 30)

    def test_height_at_uses_the_closest_zoom(self):
        from core.app import map_heights as m
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "h.sqlite")
            db = m.open_store(path)
            db.execute("INSERT INTO tiles VALUES (0,0,0,?)", (m.pack(np.full((256, 256), 100.0)),))
            x, y, _, _ = m.tile_of(53.0, -4.0, 5)
            db.execute("INSERT INTO tiles VALUES (5,?,?,?)", (x, y, m.pack(np.full((256, 256), 640.0))))
            db.commit()
            db.close()
            self.assertEqual(m.height_at(53.0, -4.0, path), 640)
            self.assertEqual(m.height_at(-30.0, 120.0, path), 100)
            self.assertIsNone(m.height_at(0, 0, os.path.join(d, "none.sqlite")))


class TestSettings(_InTemp):
    def test_the_card_chooses_the_world_detail_and_is_remembered(self):
        self.assertEqual(self.bm.MapSettings().card_gb, 64)          # the owner's card
        s = self.bm.MapSettings(card_gb=16)
        self.assertEqual(s.world_level(), 7)
        s.card_gb = 64
        self.assertEqual(s.world_level(), 8)
        s.world_heights_level = 5
        s.area = {"name": "Test", "lat": 53.0, "lon": -4.0, "radius_km": 40}
        s.save()
        again = self.bm.MapSettings.load()
        self.assertEqual((again.card_gb, again.world_level(), again.area["name"]), (64, 5, "Test"))

    def test_estimates_grow_with_the_settings(self):
        small = self.bm.MapSettings(card_gb=16)
        big = self.bm.MapSettings(card_gb=64, area={"name": "x", "lat": 53, "lon": -4, "radius_km": 40})
        total = lambda s: sum(n for _, n in self.bm.estimate(s))
        self.assertLess(total(small), total(big))
        world8 = dict(self.bm.estimate(big))["World heights (level 8)"]
        self.assertTrue(1.1e9 < world8 < 1.5e9)                   # land tiles to 8 ≈ 1.25 GB
        world7 = dict(self.bm.estimate(small))["World heights (level 7)"]
        self.assertTrue(0.3e9 < world7 < 0.6e9)                   # land tiles to 7 ≈ 0.41 GB

    def test_an_old_saved_card_size_is_not_a_choice(self):
        """Owner, 2026-12-03: "the bootstrap for map is only pulling to level 6" — an
        older run had saved card_gb 16 (the default then)."""
        os.makedirs("map", exist_ok=True)
        with open("map/map_settings.json", "w") as f:
            json.dump({"card_gb": 16, "world_heights_level": None, "countries": []}, f)
        self.assertEqual(self.bm.MapSettings.load().card_gb, 64)
        s = self.bm.MapSettings.load()
        s.card_gb, s.card_chosen = 32, True                         # given with --card: remembered
        s.save()
        self.assertEqual(self.bm.MapSettings.load().card_gb, 32)

    def test_the_finest_world_detail_that_fits(self):
        """Owner, 2026-12-03: "semi usable for anywhere, not just quite usable for one place"."""
        s = self.bm.MapSettings(card_gb=16)

        def folder(gb):          # the app folder is this big; no map yet
            return lambda path: int(gb * 2**30) if path == self.bm.ROOT_DIR else 0
        with mock.patch.object(self.bm, "folder_size", side_effect=folder(11.1)):   # the owner's folder
            self.assertEqual(self.bm.best_world_level(s), 8)
        with mock.patch.object(self.bm, "folder_size", side_effect=folder(13.2)):
            self.assertEqual(self.bm.best_world_level(s), 7)
        with mock.patch.object(self.bm, "folder_size", side_effect=folder(13.8)):
            self.assertEqual(self.bm.best_world_level(s), 6)
        self.assertIsNone(self.bm.MapSettings().area)                # no close-up unless asked

    def test_a_map_that_wont_fit_the_card_stops_unless_forced(self):
        s = self.bm.MapSettings(card_gb=16)
        with mock.patch.object(self.bm, "folder_size", return_value=int(14.5 * 2**30)):
            self.assertFalse(self.bm.check_card(s))
            self.assertTrue(self.bm.check_card(s, force=True))
        with mock.patch.object(self.bm, "folder_size", return_value=2**30):
            self.assertTrue(self.bm.check_card(s))


class TestDownloads(_InTemp):
    def test_interrupted_downloads_carry_on(self):
        body = bytes(range(256)) * 400
        srv = _Server({"/f.bin": body})
        try:
            dest = self.bm.Path("map/f.bin")
            part = self.bm.Path("map/f.bin.partial")
            part.write_bytes(body[:5000])                         # what an earlier run got
            self.bm.fetch(srv.url + "/f.bin", dest, quiet=True)
            self.assertEqual(dest.read_bytes(), body)
            self.assertFalse(part.exists())
        finally:
            srv.close()

    def test_heights_are_fetched_once_packed_and_resumed(self):
        from core.app import map_heights as m
        png = _terrarium_png(np.full((256, 256), 250.0))
        srv = _Server({f"/t/{z}/{x}/{y}.png": png for z in range(3) for x in range(2 ** z) for y in range(2 ** z)})
        try:
            url = srv.url + "/t/{z}/{x}/{y}.png"
            tiles = self.bm.world_tiles(2)
            self.assertEqual(len(tiles), 1 + 4 + 16)
            self.assertEqual(self.bm.get_heights(tiles, "test", workers=4, url=url), 0)
            self.assertEqual(m.height_at(10, 10, "map/heights.sqlite"), 250)
            before = len(srv.hits)
            self.bm.get_heights(tiles, "test", workers=4, url=url)
            self.assertEqual(len(srv.hits), before)               # nothing fetched twice
        finally:
            srv.close()

    def test_only_tiles_touching_land_are_fetched(self):
        """Owner, 2026-12-03: "80k tiles takes a long time" — the map colours
        heights only on land, so all-sea tiles aren't fetched."""
        from core.app import map_heights as m
        keep = self.bm.land_check(8)                              # no map/vector here: built-in 50m
        tile = lambda lat, lon, z: (z, *m.tile_of(lat, lon, z)[:2])
        self.assertTrue(keep(tile(53.3, -7.5, 8)))                # Ireland
        self.assertTrue(keep(tile(-21.1, 55.5, 8)))               # Réunion, a small island
        self.assertFalse(keep(tile(-40.0, -130.0, 8)))            # South Pacific
        self.assertFalse(keep(tile(30.0, -40.0, 7)))              # mid Atlantic
        self.assertTrue(keep((0, 0, 0)))
        # a coarser tile touches land whenever any tile inside it does
        for z, x, y in [tile(53.3, -7.5, 8), tile(-21.1, 55.5, 8)]:
            self.assertTrue(all(keep((z - k, x >> k, y >> k)) for k in range(1, 9)))
        world = self.bm.world_tiles(8)
        share = sum(map(keep, world)) / len(world)
        self.assertTrue(0.40 < share < 0.55, share)               # 10m outlines: 0.48

        png = _terrarium_png(np.full((256, 256), 120.0))
        srv = _Server({f"/t/{z}/{x}/{y}.png": png for z in range(3) for x in range(2 ** z) for y in range(2 ** z)})
        try:
            tiles = self.bm.world_tiles(2)
            no_odd = lambda t: (t[1] + t[2]) % 2 == 0
            self.assertEqual(self.bm.get_heights(tiles, "test", workers=3, url=srv.url + "/t/{z}/{x}/{y}.png",
                                                 keep=no_odd), 0)
            self.assertEqual(sorted(srv.hits), sorted(f"/t/{z}/{x}/{y}.png" for z, x, y in tiles if no_odd((z, x, y))))
            # the map still finds a height under a tile that wasn't fetched (from the coarser one)
            self.assertEqual(m.height_at(*_centre_of(2, 1, 0), "map/heights.sqlite"), 120)
        finally:
            srv.close()

    def test_world_outlines_and_the_built_in_world(self):
        square = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Polygon",
                                             "coordinates": [[[-10, 50], [-5, 50], [-5, 55], [-10, 55], [-10, 50]]]}},
            {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [0.004, 0], [1, 1]]}}]}
        body = json.dumps(square).encode()
        srv = _Server({f"/{n}.geojson": body for n, _, _ in self.bm.NE_LAYERS})
        try:
            with mock.patch.object(self.bm, "NE_URLS", [srv.url + "/{name}.geojson"]):
                self.assertEqual(self.bm.get_world(quiet=True), [])
            out = self.bm.pack_builtin(out=self.bm.Path("world.json.gz"))
            data = json.loads(gzip.open(out, "rt").read())
            self.assertEqual(set(data["layers"]), {"land", "lakes", "rivers", "borders"})
            ring = data["layers"]["land"][0]
            # first point absolute, then changes; 0.01° steps
            self.assertEqual(ring[:4], [-1000, 5000, 500, 0])
            line = data["layers"]["land"][1]
            self.assertEqual(line, [0, 0, 100, 100])               # 0.004° rounds onto the first point
        finally:
            srv.close()

    def test_places_from_geonames(self):
        def row(gid, name, lat, lon, code, cc, pop=0, elev=""):
            return "\t".join([str(gid), name, name, "", str(lat), str(lon), "P" if code.startswith("PPL") else "H",
                              code, cc, "", "", "", "", "", str(pop), elev, "", "Europe/Dublin", "2024-01-01"])
        cities = "\n".join([row(1, "Macroom", 51.904, -8.957, "PPL", "IE", 3800),
                            row(2, "Cork", 51.898, -8.471, "PPLA", "IE", 125000)]) + "\n"
        country = "\n".join([row(3, "Tobar Mhuire", 51.91, -9.0, "SPNG", "IE"),
                             row(4, "Some shop", 51.9, -9.0, "SHOP", "IE"),
                             row(5, "Mullaghanish", 51.98, -9.13, "MT", "IE", elev="649")]) + "\n"

        def zipped(name, text):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                z.writestr(name, text)
            return b.getvalue()
        srv = _Server({"/cities1000.zip": zipped("cities1000.txt", cities),
                       "/countryInfo.txt": b"#info", "/featureCodes_en.txt": b"#codes",
                       "/IE.zip": zipped("IE.txt", country),
                       "/alternateNamesV2.zip": zipped("alternateNamesV2.txt",
                                                       "9\t3\ten\tMary's Well\t1\t\t\t\t\t\n")})
        try:
            s = self.bm.MapSettings(countries=["IE"], landmarks=False)
            with mock.patch.object(self.bm, "GEONAMES", srv.url + "/"):
                self.assertEqual(self.bm.get_places(s), [])
            db = sqlite3.connect("map/locations.db")
            names = {r[0] for r in db.execute("SELECT name FROM locations")}
            db.close()
            self.assertEqual(names, {"Macroom", "Cork", "Mary's Well", "Mullaghanish"})   # no shop;
            # the spring by its English name, the Irish one kept beside it
            self.assertEqual(self.bm.find_place("macroom")["country"], "IE")
            self.assertEqual(self.bm.country_at(51.95, -9.1), "IE")
            self.assertFalse(os.path.exists("map/_downloads/IE.zip"))      # zip deleted once unpacked
        finally:
            srv.close()

    def test_natural_landmarks_worldwide(self):
        """Owner, 2026-12-04: springs, wells, peaks, passes, caves… everywhere (measured: 787,864, 105 MB)."""
        def row(gid, name, lat, lon, code, cc, pop=0, elev=""):
            return "\t".join([str(gid), name, name, "", str(lat), str(lon), "X", code, cc, "", "", "", "", "",
                              str(pop), elev, "", "Europe/Dublin", "2024-01-01"])
        world = "\n".join([row(1, "Cork", 51.898, -8.471, "PPLA", "IE", 125000),          # a town: not a landmark
                           row(2, "Tobar Mhuire", 51.91, -9.0, "SPNG", "IE"),
                           row(3, "Carrauntoohil", 52.0, -9.74, "MT", "IE", elev="1038"),
                           row(4, "Torc Waterfall", 52.0, -9.5, "FLLS", "IE"),
                           row(5, "Ballagh Pass", 51.97, -9.6, "PASS", "IE"),
                           row(6, "Hill of Nothing", 52.1, -9.2, "HLL", "IE"),            # hills left out
                           row(7, "A stream", 52.1, -9.2, "STM", "IE")]) + "\n"
        cities = row(1, "Cork", 51.898, -8.471, "PPLA", "IE", 125000) + "\n"

        def zipped(name, text):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                z.writestr(name, text)
            return b.getvalue()
        srv = _Server({"/cities1000.zip": zipped("cities1000.txt", cities), "/countryInfo.txt": b"#",
                       "/featureCodes_en.txt": b"#", "/allCountries.zip": zipped("allCountries.txt", world),
                       "/alternateNamesV2.zip": zipped("alternateNamesV2.txt", "")})
        try:
            with mock.patch.object(self.bm, "GEONAMES", srv.url + "/"):
                self.assertEqual(self.bm.get_places(self.bm.MapSettings()), [])
            self.assertTrue(os.path.exists("map/geonames/landmarks.txt.gz"))            # kept, small
            self.assertFalse(os.path.exists("map/_downloads/allCountries.zip"))         # the big one isn't
            db = sqlite3.connect("map/locations.db")
            got = dict(db.execute("SELECT name, feature FROM locations").fetchall())
            db.close()
            self.assertEqual(got, {"Cork": "PPLA", "Tobar Mhuire": "SPNG", "Carrauntoohil": "MT",
                                   "Torc Waterfall": "FLLS", "Ballagh Pass": "PASS"})
            # the map draws them as landmarks, never as town names
            from core.app import map_layers
            from pathlib import Path as _P
            marks = map_layers.Landmarks(_P("map")).visible(-10, 51.5, -8, 52.5, 11)
            self.assertEqual({m[0] for m in marks}, {"Tobar Mhuire", "Carrauntoohil", "Torc Waterfall", "Ballagh Pass"})
            self.assertEqual({m[0]: m[3] for m in marks}["Carrauntoohil"], "summit")
            self.assertEqual(map_layers.Landmarks(_P("map")).visible(-10, 51.5, -8, 52.5, 6), [])   # zoomed out
            towns = map_layers.Places(_P("map")).visible(-10, 51.5, -8, 52.5, 12)
            self.assertEqual([t[0] for t in towns], ["Cork"])
            # nearest landmarks and the AI's map context
            from core.app import map_engine
            with mock.patch.object(map_engine, "MAP_DIR", _P("map")):
                e = map_engine.MapEngine()
                near = e.nearby_landmarks(52.0, -9.73)
                self.assertEqual(near[0]["name"], "Carrauntoohil")
                self.assertEqual(map_engine.describe_landmark(near[0]),
                                 "Carrauntoohil (mountain, 1,038 m) — 0.7 km west")
                ctx = e.context_for_prompt(52.0, -9.73, with_weather=False)
                self.assertIn("Nearest water on the map: Torc Waterfall (waterfall)", ctx)
                self.assertIn("High ground and passes nearby: Carrauntoohil", ctx)
            self.assertIn("Natural landmarks (worldwide)", dict(self.bm.estimate(self.bm.MapSettings())))
            self.assertNotIn("Natural landmarks (worldwide)",
                             dict(self.bm.estimate(self.bm.MapSettings(landmarks=False))))
        finally:
            srv.close()

    def test_local_detail_from_openstreetmap(self):
        answer = {"elements": [
            {"type": "node", "id": 1, "lat": 51.9, "lon": -9.0, "tags": {"natural": "spring", "name": "Tobar"}},
            {"type": "node", "id": 2, "lat": 51.91, "lon": -9.01, "tags": {"amenity": "pharmacy"}},
            {"type": "node", "id": 3, "lat": 51.92, "lon": -9.02, "tags": {"tourism": "wilderness_hut"}},
            {"type": "way", "id": 10, "tags": {"waterway": "stream"},
             "geometry": [{"lat": 51.9, "lon": -9.0}, {"lat": 51.91, "lon": -9.02}]},
            {"type": "way", "id": 11, "tags": {"highway": "track"},
             "geometry": [{"lat": 51.95, "lon": -9.1}, {"lat": 51.96, "lon": -9.1}]},
        ]}
        tile = _terrarium_png(np.full((256, 256), 120.0))
        area = {"name": "Test", "lat": 51.9, "lon": -9.0, "radius_km": 5}
        s = self.bm.MapSettings(world_heights_level=4, local_heights_level=8, area=area)
        routes = {"/api": json.dumps(answer).encode()}
        routes.update({f"/t/{z}/{x}/{y}.png": tile for z, x, y in self.bm.area_tiles(area, 5, 8)})
        srv = _Server(routes)
        try:
            with mock.patch.object(self.bm, "TERRAIN_URL", srv.url + "/t/{z}/{x}/{y}.png"):
                failed = self.bm.get_local(s, overpass_urls=[srv.url + "/blocked", srv.url + "/api"])
            self.assertEqual(failed, [])                            # first mirror missing → second used
            from core.app import map_heights as m
            self.assertEqual(m.height_at(51.9, -9.0, "map/heights.sqlite"), 120)   # close-up heights stored
            db = sqlite3.connect("map/local.sqlite")
            kinds = dict(db.execute("SELECT kind, COUNT(*) FROM points GROUP BY kind").fetchall())
            shapes = dict(db.execute("SELECT kind, COUNT(*) FROM shapes GROUP BY kind").fetchall())
            blob = db.execute("SELECT coords FROM shapes WHERE kind='stream'").fetchone()[0]
            db.close()
            self.assertEqual(kinds, {"water": 1, "medical": 1, "shelter": 1})
            self.assertEqual(shapes, {"stream": 1, "track": 1})
            import zlib
            from array import array
            pts = array("f", zlib.decompress(blob))
            self.assertAlmostEqual(pts[3], -9.02, places=4)
            # Same area again: Overpass isn't asked twice
            asked = srv.hits.count("/api")
            with mock.patch.object(self.bm, "get_heights", lambda *a, **k: 0):
                self.bm.get_local(s, overpass_urls=[srv.url + "/api"])
            self.assertEqual(srv.hits.count("/api"), asked)
        finally:
            srv.close()

    def test_climate_normals_become_one_small_store(self):
        from tests.test_weather import tiff_bytes, world_months
        from core.app import climate
        low, high, rain = world_months()
        routes = {}
        for var, cube, scale in (("tmin", low, 1), ("tmax", high, 1), ("prec", rain, 1)):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as z:
                for m in range(12):
                    grid = cube[..., m].astype(np.float32 if var != "prec" else np.int16)
                    z.writestr(f"wc2.1_10m_{var}_{m + 1:02d}.tif",
                               tiff_bytes(grid, compression=5 if var != "prec" else 8))
            routes[f"/wc2.1_10m_{var}.zip"] = b.getvalue()
        srv = _Server(routes)
        try:
            self.assertEqual(self.bm.get_climate(srv.url + "/wc2.1_10m_{var}.zip"), [])
            self.assertTrue(os.path.exists("map/climate.sqlite"))
            self.assertFalse(os.path.exists("map/_downloads/worldclim"))       # the grids are deleted after
            n = climate.normals(55, -5, map_dir="map")
            self.assertEqual(n.detail, "10′")
            self.assertAlmostEqual(n.low[0], float(low[3, 17, 0]), places=1)
            self.assertAlmostEqual(n.rain[6], float(rain[3, 17, 6]), places=0)
            asked = len(srv.hits)
            self.assertEqual(self.bm.get_climate(srv.url + "/missing/{var}"), [])   # already here: not asked
            self.assertEqual(len(srv.hits), asked)
        finally:
            srv.close()
            climate.forget()


if __name__ == "__main__":
    unittest.main()


class TestEnglishNames(unittest.TestCase):
    """Owner, 2026-12-04: "An Dá Chích Anann … more commonly referred to as the Paps"."""

    def test_names_chosen(self):
        import tools.bootstrap_map as bm
        self.assertEqual(bm.english_alternate("An Da Chich Anann (An Chioch Thoir)",
                                              "An Da Chich Anann (An Chioch Thoir),The Paps East"), "The Paps East")
        self.assertEqual(bm.english_alternate("Errigal Mountain", "An Earagail"), "")     # already English
        self.assertEqual(bm.english_or_local("An Earagail", "Errigal Mountain"), "Errigal Mountain")
        self.assertEqual(bm.english_or_local("Carrauntoohil", "Carrauntoohill"), "Carrauntoohil")   # a spelling
        self.assertEqual(bm.english_or_local("Killonecaha Hill", "Killonecaha"), "Killonecaha Hill")
        self.assertEqual(bm.english_or_local("Muckish", ""), "Muckish")

    def test_list_built_with_english_names_and_searchable_by_both(self):
        import gzip, io, shutil, sqlite3, tempfile, zipfile
        from pathlib import Path
        from unittest import mock
        import tools.bootstrap_map as bm
        from core.app import map_engine
        tmp = Path(tempfile.mkdtemp())
        try:
            geo = tmp / "geonames"
            geo.mkdir()
            row = lambda gid, name, alts, feat, lat, lon: "\t".join(
                [str(gid), name, name, alts, str(lat), str(lon), "T", feat, "IE", "", "", "", "", "", "0", "690",
                 "", "Europe/Dublin", "2020-01-01"]) + "\n"
            (geo / "IE.txt").write_text(
                row(2962075, "An Da Chich Anann (An Chioch Thoir)", "An Da Chich Anann (An Chioch Thoir),The Paps East",
                    "MTS", 52.01, -9.26) +
                row(2964520, "An Earagail", "Errigal,Errigal Mountain", "MT", 55.03, -8.11) +
                row(1, "Carrauntoohil", "", "MT", 51.99, -9.74), encoding="utf-8")
            alt = io.StringIO()
            alt.write("1\t2964520\ten\tErrigal Mountain\t1\t\t\t\t\t\n")
            alt.write("2\t1\ten\tCarrauntoohill\t\t\t\t\t\t\n")
            alt.write("3\t2964520\tde\tErrigal\t\t\t\t\t\t\n")
            alt.write("4\t2964520\ten\tOld Errigal\t\t\t\t1\t\t\n")             # historic: not used
            with zipfile.ZipFile(tmp / "src.zip", "w") as z:
                z.writestr("alternateNamesV2.txt", alt.getvalue())
            with mock.patch.object(bm, "DOWNLOADS", tmp), \
                    mock.patch.object(bm, "fetch", lambda url, dest=None, **k: shutil.copy(tmp / "src.zip", dest)):
                self.assertEqual(bm.get_english_names(geo), [])
            db_path = tmp / "locations.db"
            bm.build_locations_db(geo, db_path)
            db = sqlite3.connect(db_path)
            got = dict(db.execute("SELECT name, local_name FROM locations"))
            db.close()
            self.assertEqual(got, {"The Paps East": "An Da Chich Anann (An Chioch Thoir)",
                                   "Errigal Mountain": "An Earagail", "Carrauntoohil": ""})
            with mock.patch.object(map_engine, "MAP_DIR", tmp):
                e = map_engine.MapEngine()
                hit = e.search_locations("An Earagail")[0]
                self.assertEqual((hit.name, hit.local_name), ("Errigal Mountain", "An Earagail"))
                self.assertEqual(e.describe_result(e.search_locations("paps")[0]).split(" — ")[0],
                                 "The Paps East (An Da Chich Anann)")
                self.assertEqual(len(e.exact(e.search_locations("An Earagail"), "An Earagail")), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
