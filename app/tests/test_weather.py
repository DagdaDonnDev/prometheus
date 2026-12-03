"""
Weather without the internet (owner, 2026-12-03: "assume rtc, normal weather
for time of year per zone, and the user can report weather for an area and
report temp, sunrise and sunset"), plus the map's grid and coordinates
("a grid so coordinates can be referenced… type in coordinates… tapping a
location gives you coordinates").

  tools/geotiff.py      reading WorldClim's GeoTIFFs (LZW, Deflate)
  core/app/climate.py   the month's normals and the climate zone
  core/app/sky.py       sunrise, sunset, twilight, the moon
  core/app/weather.py   reports, and "today here"
  core/app/coords.py    coordinates typed in / shown
"""

import os
import struct
import tempfile
import unittest
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ── Test GeoTIFFs, made here ───────────────────────────────────────────────

def lzw_encode(data: bytes) -> bytes:
    """TIFF LZW (MSB first, early change) — the reader's opposite, for tests."""
    out, bits, nbits = bytearray(), 0, 0
    width = 9

    def emit(code):
        nonlocal bits, nbits
        bits = (bits << width) | code
        nbits += width
        while nbits >= 8:
            nbits -= 8
            out.append((bits >> nbits) & 0xFF)
        bits &= (1 << nbits) - 1

    table = {bytes([i]): i for i in range(256)}
    nxt = 258
    emit(256)
    w = b""
    for ch in data:
        wc = w + bytes([ch])
        if wc in table:
            w = wc
            continue
        emit(table[w])
        table[wc] = nxt
        nxt += 1
        if nxt >= (1 << width) and width < 12:       # the decoder, a code behind, switches at nxt − 1
            width += 1
        if nxt >= 4093:                          # table full: start again
            emit(256)
            table = {bytes([i]): i for i in range(256)}
            nxt, width = 258, 9
        w = bytes([ch])
    if w:
        emit(table[w])
    emit(257)
    if nbits:
        out.append((bits << (8 - nbits)) & 0xFF)
    return bytes(out)


def tiff_bytes(grid: np.ndarray, compression: int = 1, predictor: int = 1) -> bytes:
    """A one-band, one-row-per-strip GeoTIFF covering the whole world."""
    rows, cols = grid.shape
    if grid.dtype == np.float32:
        data = np.where(np.isnan(grid), np.float32(-3.4e38), grid).astype("<f4")
        sample, bits, nodata = 3, 32, "-3.4e+38"
    else:
        data = grid.astype("<i2")
        sample, bits, nodata = 2, 16, "-32768"
    strips = []
    for r in range(rows):
        row = data[r].copy()
        if predictor == 2:
            row[1:] = np.diff(data[r])
        raw = row.tobytes()
        strips.append(lzw_encode(raw) if compression == 5 else zlib.compress(raw) if compression == 8 else raw)
    cell = 360.0 / cols
    # Layout: header, strips, then the directory and its long values
    body = b"".join(strips)
    offsets, pos = [], 8
    for s in strips:
        offsets.append(pos)
        pos += len(s)
    extra = bytearray()
    ifd_at = 8 + len(body)
    entries = []

    def long_value(kind, fmt, values):
        nonlocal extra
        at = len(extra)
        extra += struct.pack("<" + fmt * len(values), *values)
        return at

    tags = [(256, 4, [cols]), (257, 4, [rows]), (258, 3, [bits]), (259, 3, [compression]),
            (262, 3, [1]), (273, 4, offsets), (277, 3, [1]), (278, 4, [1]),
            (279, 4, [len(s) for s in strips]), (284, 3, [1]), (317, 3, [predictor]), (339, 3, [sample]),
            (33550, 12, [cell, cell, 0.0]), (33922, 12, [0.0, 0.0, 0.0, -180.0, 90.0, 0.0]),
            (42113, 2, list(nodata.encode() + b"\0"))]
    n = len(tags)
    extra_at = ifd_at + 2 + 12 * n + 4
    for tag, kind, values in tags:
        fmt = {3: "H", 4: "I", 12: "d", 2: "B"}[kind]
        size = struct.calcsize(fmt) * len(values)
        if size <= 4:
            packed = struct.pack("<" + fmt * len(values), *values).ljust(4, b"\0")
        else:
            packed = struct.pack("<I", extra_at + long_value(kind, fmt, values))
        entries.append(struct.pack("<HHI", tag, kind, len(values)) + packed)
    head = b"II" + struct.pack("<HI", 42, ifd_at)
    return head + body + struct.pack("<H", n) + b"".join(entries) + struct.pack("<I", 0) + bytes(extra)


def world_months():
    """An 18 × 36 test world (10° cells, 12 months): sea down the first three
    columns, colder towards the poles, wetter in July."""
    lat = 85 - np.arange(18) * 10.0
    months = np.arange(12)
    base = 28 - np.abs(lat)[:, None, None] * 0.6 + np.zeros((18, 36, 1))
    season = 6 * np.cos((months - 6) / 12 * 2 * np.pi) * np.sign(lat)[:, None, None]
    low = (base + season - 5).astype(np.float32)
    high = (base + season + 5).astype(np.float32)
    rain = np.round(40 + 30 * np.cos((months - 6) / 12 * 2 * np.pi) + np.zeros((18, 36, 12))).astype(np.float32)
    for a in (low, high, rain):
        a[:, :3, :] = np.nan
    rain = np.where(np.isnan(rain), -32768, rain).astype(np.int16)
    return low, high, rain


class TestGeoTiff(unittest.TestCase):
    def test_lzw_round_trip_including_table_restarts(self):
        from tools.geotiff import lzw_decode
        rng = np.random.default_rng(1)
        for data in (b"", b"a", b"abababababab", bytes(rng.integers(0, 256, 30000, dtype=np.uint8)),
                     bytes(rng.integers(0, 4, 50000, dtype=np.uint8))):
            self.assertEqual(lzw_decode(lzw_encode(data)), data)

    def test_floats_lzw_and_integers_deflate_with_predictor(self):
        from tools import geotiff
        rng = np.random.default_rng(2)
        f = rng.normal(0, 20, (6, 12)).astype(np.float32)
        f[0, 0] = np.nan
        i = rng.integers(0, 3000, (6, 12)).astype(np.int16)
        d = Path(tempfile.mkdtemp())
        (d / "f.tif").write_bytes(tiff_bytes(f, compression=5))
        (d / "i.tif").write_bytes(tiff_bytes(i, compression=8, predictor=2))
        g = geotiff.read(d / "f.tif")
        self.assertEqual((g.west, g.north, g.cell), (-180.0, 90.0, 30.0))
        self.assertLess(g.data[0, 0], -1e30)                  # nodata kept as stored
        self.assertTrue(np.array_equal(g.data[1:], f[1:]))
        self.assertTrue(np.array_equal(geotiff.read(d / "i.tif").data, i))


class TestClimate(unittest.TestCase):
    def tearDown(self):
        from core.app import climate
        climate.forget()

    def test_the_built_in_copy_covers_the_world(self):
        from core.app import climate
        n = climate.normals(53.07, -4.07, map_dir=tempfile.mkdtemp())      # no store: built in
        self.assertEqual(n.detail, "1°")
        self.assertEqual(n.zone, "Cfb")
        self.assertTrue(-2 < n.low[11] < 5 and 4 < n.high[11] < 10)        # December in Snowdonia
        self.assertIsNone(climate.normals(30, -40, map_dir=tempfile.mkdtemp()))   # mid-Atlantic
        coast = climate.normals(53.27, -9.3, map_dir=tempfile.mkdtemp())       # Galway Bay: nearest land
        self.assertIsNotNone(coast)

    def test_zones_from_real_months(self):
        from core.app.climate import koppen, biome_for
        cases = {   # (lows, highs, rain) from WorldClim cells
            "Cfb": ([2, 2, 3, 4, 7, 9, 11, 11, 9, 7, 4, 3], [8, 8, 10, 12, 15, 18, 20, 19, 17, 14, 10, 8],
                    [70, 52, 54, 52, 56, 59, 52, 72, 58, 72, 72, 73], 53.35),
            "Csa": ([3, 3, 5, 8, 12, 15, 18, 18, 15, 11, 7, 4], [12, 13, 15, 18, 23, 27, 31, 31, 27, 22, 17, 13],
                    [78, 75, 63, 65, 48, 34, 19, 33, 68, 113, 111, 91], 41.9),
            "BWh": ([7, 9, 12, 16, 20, 24, 26, 26, 23, 18, 12, 8], [20, 23, 27, 31, 35, 38, 39, 38, 35, 30, 25, 21],
                    [0, 0, 0, 0, 1, 0, 1, 2, 0, 0, 0, 0], 23),
            "Af": ([23, 24, 24, 24, 25, 25, 25, 25, 24, 24, 24, 23], [30, 31, 32, 32, 32, 31, 31, 31, 31, 31, 31, 30],
                   [250, 160, 180, 170, 170, 140, 150, 150, 140, 160, 250, 290], 1.35),
            "Am": ([23, 23, 23, 23, 23, 22, 22, 22, 23, 23, 23, 23], [30, 30, 30, 30, 30, 31, 31, 32, 33, 33, 32, 31],
                   [284, 287, 315, 307, 255, 113, 87, 58, 83, 126, 183, 217], -3.1),
            "Dfd": ([-44, -41, -28, -11, 2, 10, 12, 8, 0, -14, -33, -43], [-37, -32, -16, 0, 12, 22, 25, 21, 11, -5, -26, -36],
                    [10, 8, 6, 8, 18, 33, 40, 40, 25, 21, 16, 11], 62),
            "ET": ([-17, -17, -17, -14, -6, 0, 3, 2, -2, -7, -12, -15], [-10, -10, -10, -7, -1, 4, 7, 6, 2, -2, -6, -8],
                   [35, 33, 37, 22, 17, 20, 29, 35, 35, 37, 33, 38], 78.2),
        }
        for zone, (low, high, rain, lat) in cases.items():
            self.assertEqual(koppen(low, high, rain, lat), zone)
            self.assertTrue(biome_for(zone, lat))
        self.assertEqual(biome_for("ET", 46), "Mountain Tundra")
        self.assertEqual(biome_for("ET", 78), "Arctic / Tundra")

    def test_words_and_comparison(self):
        from core.app import climate
        n = climate.Normals([1] * 12, [6] * 12, [160] * 12, 53, -4, "1°", "Cfb")
        self.assertEqual(climate.month_line(n, 12), "Normal for December: 1 to 6 °C, 160 mm of rain")
        self.assertEqual(climate.compare(n, 12, 10), "4 °C above the usual high")
        self.assertEqual(climate.compare(n, 12, -3), "4 °C below the usual low")
        self.assertEqual(climate.compare(n, 12, 4), "about normal")
        cold = climate.Normals([-20] * 12, [-12] * 12, [3] * 12, 70, 0, "1°")
        self.assertEqual(climate.month_line(cold, 1), "Normal for January: -20 to -12 °C, almost no rain")


class TestSky(unittest.TestCase):
    def test_sunrise_and_sunset_match_the_almanac(self):
        from core.app import sky
        s = sky.sun_day(date(2024, 6, 21), 51.5074, -0.1278)          # London: 04:43 / 21:21 BST
        self.assertEqual(s.sunrise.strftime("%H:%M"), "03:43")
        self.assertEqual(s.sunset.strftime("%H:%M"), "20:21")
        s = sky.sun_day(date(2024, 3, 20), -33.87, 151.21)             # Sydney: 07:00 / 19:08 AEDT
        self.assertEqual((s.sunrise + timedelta(hours=11)).strftime("%H:%M"), "06:58")
        self.assertEqual((s.sunset + timedelta(hours=11)).strftime("%H:%M"), "19:07")

    def test_polar_day_and_night(self):
        from core.app import sky
        self.assertEqual(sky.sun_day(date(2024, 6, 21), 78.2, 15.6).polar, "day")
        night = sky.sun_day(date(2024, 12, 21), 69.65, 18.96)          # Tromsø: no sunrise, some twilight
        self.assertEqual(night.polar, "night")
        self.assertIsNotNone(night.dawn)
        self.assertIn("polar night", sky.sun_line(date(2024, 12, 21), 69.65, 18.96, 1))
        self.assertIn("midnight sun", sky.sun_line(date(2024, 6, 21), 78.2, 15.6, 2))

    def test_moon_phases(self):
        from core.app import sky
        self.assertEqual(sky.moon(datetime(2024, 4, 8, 18, 21, tzinfo=timezone.utc)).name, "New moon")
        full = sky.moon(datetime(2024, 4, 23, 23, 49, tzinfo=timezone.utc))
        self.assertEqual(full.name, "Full moon")
        self.assertGreater(full.lit, 0.99)

    def test_far_places_use_their_own_sun_time(self):
        from core.app import sky
        mine = sky.device_offset_hours()
        self.assertEqual(sky.local_offset_hours(mine * 15), mine)          # near: this device's clock
        far = ((round(mine) + 8 + 12) % 24) - 12
        self.assertEqual(sky.local_offset_hours(far * 15), float(far))


class TestReports(unittest.TestCase):
    def setUp(self):
        from core.app import weather
        self.log = weather.WeatherLog(Path(tempfile.mkdtemp()) / "w.sqlite")
        self.now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)

    def test_near_in_distance_and_time(self):
        log, now = self.log, self.now
        a = log.add(53.08, -4.06, "Llanberis", 4, "Cloudy", "Rain", "Strong wind", "path flooded",
                    when=now - timedelta(hours=2))
        log.add(53.5, -4.0, "far", 9, when=now - timedelta(hours=1))          # ~48 km: not near
        log.add(53.07, -4.07, "old", 2, when=now - timedelta(days=5))         # too old
        found = log.near(53.07, -4.07, now=now)
        self.assertEqual([r.id for r in found], [a])
        self.assertLess(found[0].km, 2)
        self.assertEqual(found[0].words(), '4 °C, cloudy, rain, strong wind — "path flooded"')
        log.delete(a)
        self.assertEqual(log.near(53.07, -4.07, now=now), [])

    def test_today_here_puts_it_together(self):
        from core.app import weather
        self.log.add(53.07, -4.07, "", 12, "Clear", "Nothing", "Calm", when=self.now - timedelta(hours=1))
        t = weather.here(53.07, -4.07, self.log, now=self.now)
        lines = t.lines()
        self.assertTrue(lines[0].startswith("Normal for December:"))
        self.assertTrue(any(l.startswith("Sunrise ") for l in lines))
        self.assertIn("Reported 1 h ago: 12 °C, clear, calm · ", lines[-1])
        self.assertIn("above the usual high", lines[-1])
        prompt = t.for_prompt()
        self.assertIn("not a forecast", prompt)
        self.assertIn("They reported the weather here 1 h ago", prompt)
        # Nothing reported: the assistant is told to ask, not to guess
        t2 = weather.here(53.07, -4.07, self.log, now=self.now + timedelta(days=1))
        self.assertIsNone(t2.latest())
        self.assertIn("Nobody has reported", t2.for_prompt())

    def test_weather_goes_into_answers_only_when_it_matters(self):
        from core.app import weather
        self.assertTrue(weather.wanted("survival", "how do I make a fire"))
        self.assertTrue(weather.wanted("prometheus", "when does it get dark?"))
        self.assertTrue(weather.wanted("chemistry", "will it freeze tonight"))
        self.assertFalse(weather.wanted("chemistry", "how is soap made"))
        self.assertFalse(weather.wanted("prometheus", "tell me about halo"))


class TestCoordinates(unittest.TestCase):
    def test_ways_people_write_them(self):
        from core.app.coords import parse
        want = (53.068056, -4.076111)
        for text in ("53.068056, -4.076111", "53.068056 -4.076111", "53.068056N 4.076111W",
                     "N53.068056 W4.076111", "53°04'05\"N 4°04'34\"W", "53 4 5 N, 4 4 34 W",
                     "4°04′34″W 53°04′05″N", "53,068056, -4,076111"):
            got = parse(text)
            self.assertIsNotNone(got, text)
            self.assertAlmostEqual(got[0], want[0], places=4, msg=text)
            self.assertAlmostEqual(got[1], want[1], places=4, msg=text)
        self.assertEqual(parse("S33 52 E151 12"), (-33.866667, 151.2))
        self.assertEqual(parse("51.9 9.0"), (51.9, 9.0))                  # two decimals: never 51°9′
        for not_coords in ("Macroom", "Cork 2", "95, 10", "12", "1,2,3", ""):
            self.assertIsNone(parse(not_coords), not_coords)

    def test_showing_them(self):
        from core.app import coords
        self.assertEqual(coords.dms(53.068056, -4.076111), "53°04′05″N  4°04′34″W")
        self.assertEqual(coords.decimal(53.068056, -4.076111), "53.06806, -4.07611")
        self.assertEqual(coords.grid_step(40), 10)
        self.assertEqual(coords.grid_label(53.5, 0.5, "N", "S"), "53°30′N")
        self.assertEqual(coords.grid_label(-4.0, 1, "E", "W"), "4°W")


class TestMapScreen(unittest.TestCase):
    def test_typing_coordinates_and_the_grid(self):
        _app()
        from core.app.map_engine import MapEngine
        from ui.dialogs.map_view import MapWidget
        w = MapWidget(MapEngine(), grid=False)
        w.resize(1000, 640)
        w._search.setText("53°04'05\"N 4°04'34\"W")
        w._do_search()
        self.assertAlmostEqual(w.canvas.marker[0], 53.068056, places=4)
        self.assertIn("53.06806, -4.07611", w.info_panel._coords.text())
        self.assertIn("53°04′05″N", w.info_panel._coords.text())
        self.assertTrue(all(b.isEnabled() for b in w.info_panel._buttons))
        plain = w.canvas.grab().toImage()
        w.grid_btn.click()
        self.assertTrue(w.canvas.show_grid)
        self.assertNotEqual(plain, w.canvas.grab().toImage())             # lines and labels drawn
        w._on_hover(10.0, 20.0)
        self.assertNotIn("10.00000", w._status.text())                      # the "Went to" message stays a moment
        w._said.stop()
        w._on_hover(10.0, 20.0)
        self.assertIn("10.00000, 20.00000", w._status.text())

    def test_this_is_where_i_am_and_reporting(self):
        _app()
        from core.app import weather
        from core.app.map_engine import MapEngine
        from ui.dialogs.map_view import MapWidget
        from ui.dialogs.weather_report import WeatherReportDialog
        log = weather.WeatherLog(Path(tempfile.mkdtemp()) / "w.sqlite")
        w = MapWidget(MapEngine())
        got = []
        w.location_set.connect(lambda *a: got.append(a))
        w.info_panel.update_location(53.07, -4.07)
        w.info_panel._set_mine()
        self.assertEqual(got[0][:2], (53.07, -4.07))
        d = WeatherReportDialog(53.07, -4.07, "Llanberis", log)
        self.assertTrue(d.temp.isHidden())                                  # only when measured
        d.measured.setChecked(True)
        d.temp.setValue(5)
        d.falling.setCurrentText("Snow")
        d._save()
        r = log.near(53.07, -4.07)[0]
        self.assertEqual((r.temp_c, r.falling, r.place), (5.0, "Snow", "Llanberis"))


if __name__ == "__main__":
    unittest.main()
