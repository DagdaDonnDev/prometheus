"""The Tools page (roadmap item 2): the calculator and the practical calculators."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.app import calc
from core.app.calc import CalcError, evaluate, fmt


class TestParser(unittest.TestCase):
    def test_sums(self):
        cases = {"2 × (3 + 4)²": 98, "2*(3+4)^2": 98, "1/3": 1 / 3, "-2^2": -4, "2^-1": 0.5, "2^3^2": 512,
                 "50%": 0.5, "200*15%": 30, "5!": 120, "√9": 3, "√(2+7)": 3, "2π": 6.283185307179586,
                 "3²+4²": 25, "12,5*2": 25, "ln e": 1, "log 1000": 3, "(1+2)(3+4)": 21, "10 − 4 ÷ 2": 8}
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertAlmostEqual(evaluate(text), want, places=9)

    def test_degrees_and_radians(self):
        self.assertAlmostEqual(evaluate("sin 30"), 0.5)
        self.assertEqual(evaluate("sin 180"), 0.0)                        # not 1.2e-16
        self.assertAlmostEqual(evaluate("sin(π/6)", degrees=False), 0.5)
        self.assertAlmostEqual(evaluate("atan 1"), 45)
        self.assertAlmostEqual(evaluate("ans*2", ans=21), 42)

    def test_plain_errors(self):
        for text, words in (("10/0", "divide by 0"), ("(1+2", "isn't closed"), ("3)", "never opened"),
                            ("abc", "don't know"), ("tan 90", "no value"), ("√-4", "negative"),
                            ("", "nothing"), ("2 +", "isn't finished"), ("__import__('os')", "don't")):
            with self.subTest(text=text):
                with self.assertRaises(CalcError) as e:
                    evaluate(text)
                self.assertIn(words, str(e.exception))

    def test_formatting(self):
        self.assertEqual(fmt(0.1 + 0.2), "0.3")
        self.assertEqual(fmt(1234567.0), "1,234,567")
        self.assertEqual(fmt(1 / 3), "0.3333333333")
        self.assertEqual(fmt(1e20), "1e+20")

    def test_memory_and_history(self):
        c = calc.Calculator()
        self.assertEqual(c.run("6*7"), "42")
        c.mem("M+", 42)
        c.mem("M-", 2)
        self.assertEqual(c.memory, 40)
        self.assertEqual(c.run("ans+1"), "43")
        self.assertEqual(c.history[-1], ("ans+1", "43"))


class TestPractical(unittest.TestCase):
    def test_water(self):
        self.assertEqual(calc.water_per_day(18, "light")[0], 3.0)
        self.assertEqual(calc.water_per_day(30, "hard")[0], 8.0)
        self.assertEqual(calc.water_days(30, 2, 18, "light")[0], 5.0)
        drops, how = calc.bleach_drops(10)
        self.assertEqual(drops, 20)                                      # the library's 2 drops a litre
        self.assertIn("30 minutes", how)
        self.assertEqual(calc.bleach_drops(10, cloudy=True)[0], 40)
        self.assertEqual((calc.boil_minutes(300)[0], calc.boil_minutes(2500)[0]), (1, 3))

    def test_food(self):
        kcal, _ = calc.food_kcal(70, "moderate")
        self.assertTrue(2500 <= kcal <= 2900, kcal)
        self.assertGreater(calc.food_kcal(70, "moderate", cold=True)[0], kcal)

    def test_sun_hours_match_dublin(self):
        # Measured horizontal sunlight in Dublin: ~0.6 kWh/m² a day in December, ~5 in June
        self.assertTrue(0.3 <= calc.clear_sky_sun_hours(53.3, 12) <= 0.8)
        self.assertTrue(4.2 <= calc.clear_sky_sun_hours(53.3, 6) <= 5.5)
        r, how = calc.solar(300, 53.3, 6, 12, 1, lithium=False)
        self.assertEqual(r["battery_wh"], 600)                           # lead-acid: used to half
        self.assertEqual(r["battery_ah"], 50)
        self.assertGreater(r["panel_w"], 60)
        with self.assertRaises(CalcError):
            calc.solar(300, 80, 12)                                      # polar night: no sun

    def test_units(self):
        self.assertAlmostEqual(calc.convert(10, "length", "km", "mile"), 6.2137, places=3)
        self.assertAlmostEqual(calc.convert(100, "temperature", "°C", "°F"), 212)
        self.assertAlmostEqual(calc.convert(-40, "temperature", "°F", "°C"), -40)
        self.assertAlmostEqual(calc.convert(1, "volume", "gallon (UK)", "l"), 4.54609)


class TestToolsPage(unittest.TestCase):
    def test_page_works_and_remembers(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        old = os.getcwd()
        tmp = tempfile.mkdtemp()
        os.chdir(tmp)
        try:
            from ui.panels.tools_page import ToolsPage
            page = ToolsPage(where=lambda: (53.12, -4.13))
            c = page.panels["calc"]
            c.entry.setText("6 × 7")
            c.equals()
            self.assertEqual(c.result.text(), "42")
            c.memory("M+")
            saved = json.loads(Path("memory/calculator.json").read_text())
            self.assertEqual((saved["memory"], saved["history"][-1]), (42.0, ["6 × 7", "42"]))
            second = ToolsPage(where=lambda: None)
            self.assertEqual(second.panels["calc"].history.count(), 1)    # kept between runs
            water = page.panels["water"]
            water.people.setValue(2)
            self.assertIn("for all", water.need.big.text())
            page.show_tool("units")
            self.assertIs(page.currentWidget(), page.panels["units"])
            self.assertTrue(page.panels["walk"].out.big.text().startswith("About"))
        finally:
            os.chdir(old)
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class TestMorse(unittest.TestCase):
    def test_code_and_timing(self):
        from core.app import morse
        self.assertEqual(morse.encode("sos"), "...---...")
        self.assertEqual(morse.encode("Help me!"), ".... . .-.. .--. / -- . -.-.--")
        self.assertEqual(morse.decode(".... . .-.. .--. / -- ."), "HELP ME")
        self.assertEqual(morse.decode("... --- ..."), "SOS")
        self.assertEqual(morse.decode("..--.--"), "?")
        self.assertEqual(morse.unit_ms(5), 240)
        self.assertEqual(morse.timeline("ET", 100), [(True, 100), (False, 300), (True, 300)])
        self.assertEqual(morse.timeline("E E", 100), [(True, 100), (False, 700), (True, 100)])

    def test_panel_flashes_and_stops(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        import time
        from ui.panels.tools_page import SignalPanel
        p = SignalPanel()
        p.speed.setValue(20)                                   # 60 ms a short
        p.repeat.setChecked(False)
        self.assertIn("·", p.code.text())
        p.start()
        self.assertEqual(p.go.text(), "Stop")
        end = time.time() + 5
        while p._steps and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        self.assertEqual((p._steps, p.go.text()), ([], "Flash it"))
        p.heard.setText("-.-. .- .-.. .-..")
        self.assertEqual(p.read.big.text(), "CALL")
