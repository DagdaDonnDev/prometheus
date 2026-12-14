"""
The phone app (phone/) and its Android build kit (packaging/android/).

The APK itself is built on the owner's computer (WSL, buildozer, the Android NDK); here:
the phone's bridge against a real Hub server, what gets staged for the phone (and that it
runs on its own), the build spec's pins, and that the build hook matches the themes.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP / "tests"))


def _app():
    # the full QApplication (not QCoreApplication): later tests in the same run make widgets
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _pump(app, seconds, until):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if until():
            return True
        time.sleep(0.02)
    return False


class TestBridgeWithARealHub(unittest.TestCase):
    def setUp(self):
        from test_hub import FakeBrain, _free_port
        from core.hub.server import HubServer, HubState
        from core.hub.store import HubLog, Walkie
        self.app = _app()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.state = HubState("secret-token", FakeBrain(), ai=True, walkie=Walkie(self.tmp / "w.json"),
                              log=HubLog(self.tmp / "l.json"), name="ethan")
        self.port = _free_port()
        self.server = HubServer(self.state, "127.0.0.1", self.port)
        self.assertTrue(self.server.start(), self.server.error)
        self.addCleanup(self.server.stop)
        from phone.bridge import PhoneBridge
        self.phone = PhoneBridge(folder=self.tmp / "phone")
        self.addCleanup(self.phone._poll_timer.stop)

    def connect(self, token="secret-token"):
        self.phone.save("127.0.0.1", self.port, token, "Sam")
        good = token == "secret-token"
        _pump(self.app, 5, lambda: self.phone.connected if good else "token" in self.phone.status.lower())

    def test_connects_asks_and_carries_on_the_same_chat(self):
        self.connect("wrong")
        self.assertFalse(self.phone.connected)
        self.assertIn("token", self.phone.status.lower())
        self.connect()
        self.assertTrue(self.phone.connected)
        self.assertIn(f"127.0.0.1:{self.port}", self.phone.status)
        self.phone.ask("how long do I boil water?")
        self.assertTrue(_pump(self.app, 5, lambda: not self.phone.busy))
        self.assertEqual(self.phone.messages[-1]["text"], "Boil it for one minute.")
        self.phone.ask("and at altitude?")
        _pump(self.app, 5, lambda: not self.phone.busy)
        asked = self.state.brain.asked
        self.assertEqual(asked[1][2], "new-chat")             # the second question went to the same chat

    def test_walkie_both_ways_and_messages_wait_while_the_hub_is_away(self):
        self.connect()
        self.phone.send("on my way back")
        _pump(self.app, 5, lambda: "on my way back" in self.phone.walkieLog)
        self.assertEqual([m["text"] for m in self.state.walkie.after(0)], ["on my way back"])
        self.assertEqual(self.phone.walkieLog.count("on my way back"), 1)
        # their message comes back typed out
        self.state.walkie.add("hub", "kettle's on", "ethan")
        self.phone.check()
        self.assertTrue(_pump(self.app, 8, lambda: "[ethan]> kettle's on" in self.phone.walkieLog))
        # the Hub goes away: a message waits, then goes when it's back
        self.server.stop()
        self.phone.send("still out here")
        _pump(self.app, 5, lambda: "waiting to send" in self.phone.walkieLog)
        self.assertIn("waiting to send (1)", self.phone.walkieLog)
        self.server = type(self.server)(self.state, "127.0.0.1", self.port)
        self.assertTrue(self.server.start(), self.server.error)
        self.phone.check()
        self.assertTrue(_pump(self.app, 8, lambda: any(m["text"] == "still out here"
                                                       for m in self.state.walkie.after(0))))
        self.assertEqual(self.phone._outbox, [])

    def test_offline_sums_still_work(self):
        self.connect()
        self.server.stop()
        self.phone.ask("12 x 7")
        _pump(self.app, 8, lambda: not self.phone.busy)
        self.assertIn("12 x 7 = 84", self.phone.messages[-1]["text"])
        self.phone.ask("what's for dinner")
        _pump(self.app, 8, lambda: not self.phone.busy)
        self.assertIn("Hub offline", self.phone.messages[-1]["text"])


class TestStaging(unittest.TestCase):
    def test_only_what_the_phone_needs_and_it_runs_on_its_own(self):
        from tools import build_apk
        dest = Path(tempfile.mkdtemp()) / "stage"
        self.addCleanup(lambda: shutil.rmtree(dest.parent, ignore_errors=True))
        build_apk.stage(dest)
        files = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
        self.assertIn("main.py", files)
        self.assertIn("phone/qml/App.qml", files)
        self.assertNotIn("phone/buildozer.spec", files)
        self.assertFalse([f for f in files if f.startswith(("ui/", "memory/", "knowledge_base/", "models/"))])
        # isolated: nothing but the staged files, the standard library and Qt
        probe = ("import sys; sys.path.insert(0, '.'); import phone.bridge; "
                 "from core.ai.app_tools import calculate; print(calculate('15% of 200').reply); "
                 "import core.hub.client, core.hub.spinners")
        out = subprocess.run([sys.executable, "-I", "-c", probe], cwd=dest, capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("= 30", out.stdout)


class TestBuildKit(unittest.TestCase):
    def test_the_spec_keeps_the_pins_and_agrees_with_itself(self):
        spec = (APP / "phone" / "buildozer.spec").read_text(encoding="utf-8")
        value = lambda key: re.search(rf"(?m)^{re.escape(key)}\s*=\s*(.*)$", spec).group(1).strip()
        self.assertEqual(value("p4a.branch"), "v2024.01.21")
        self.assertEqual(value("p4a.bootstrap"), "qt")
        self.assertEqual(value("requirements"), "python3,shiboken6,PySide6")
        self.assertFalse(value("android.apptheme").startswith(('"', "'")))   # quoted = broken manifest
        self.assertEqual(value("package.name"), "prometheus")
        self.assertEqual(value("package.domain"), "org.prometheus")
        qt = value("android.qt_libs")
        self.assertIn(f"--qt-libs={qt}", value("p4a.extra_args"))
        self.assertIn("--private=/tmp/prometheus-phone-staging", value("p4a.extra_args"))
        for key in ("source.dir", "android.sdk_path", "android.ndk_path", "p4a.local_recipes", "p4a.hook",
                    "android.add_jars", "android.icon"):
            value(key)                                   # every line setup_buildozer_spec.sh rewrites exists
        recipe = (APP / "packaging/android/recipes/PySide6/__init__.py").read_text()
        for mod in ("Core", "Gui", "Network", "OpenGL", "Qml", "Quick", "QuickControls2"):
            self.assertIn(f"Qt{mod}.abi3.so", recipe)
            self.assertIn(mod, qt.split(","))

    def test_the_hook_parses_and_its_icons_match_the_themes(self):
        import importlib.util
        import types
        pkg, log = types.ModuleType("pythonforandroid"), types.ModuleType("pythonforandroid.logger")
        log.info = log.warning = lambda *a, **k: None
        saved = {k: sys.modules.get(k) for k in ("pythonforandroid", "pythonforandroid.logger")}
        sys.modules.update({"pythonforandroid": pkg, "pythonforandroid.logger": log})
        try:
            spec = importlib.util.spec_from_file_location("p4a_hook", APP / "packaging/android/p4a_hook.py")
            hook = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(hook)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        themes = json.loads((APP / "phone/themes.json").read_text(encoding="utf-8"))
        own = sorted(k for k, t in themes.items() if t.get("icon"))
        self.assertEqual(hook._theme_icon_slugs(), own)  # each theme the phone can ask for has its icon
        for name in ("icon.png", "icon_foreground.png", "icon_background.png"):
            self.assertTrue((APP / "packaging/android" / name).exists(), name)

    def test_no_keystore_or_wheel_is_committed(self):
        tracked = subprocess.run(["git", "ls-files", "packaging", "phone"], cwd=APP, capture_output=True,
                                 text=True).stdout.split()
        self.assertFalse([f for f in tracked if f.endswith((".keystore", ".jks", ".whl", ".apk", ".aab"))])


if __name__ == "__main__":
    unittest.main()
