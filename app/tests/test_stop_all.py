"""
Stop everything from this folder (owner, 2026-12-09: "a .bat to kill every
process using that app, so to remove the usb").
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
TOP = APP.parent


class TestFiles(unittest.TestCase):
    def test_windows_files(self):
        ps1 = (APP / "tools" / "stop_all.ps1").read_bytes()
        ps1.decode("ascii")                       # Windows PowerShell 5.1 reads a file without a BOM as ANSI
        for bat in (TOP / "Stop and eject.bat", APP / "stop_all.bat"):
            text = bat.read_bytes()
            self.assertIn(b"stop_all.ps1", text)
            self.assertNotIn(b"\n", text.replace(b"\r\n", b""))     # CRLF only
        self.assertIn(b"-NoEject", (APP / "stop_all.bat").read_bytes())
        self.assertFalse((APP / "kill_ollama.bat").exists())


@unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc")
class TestShell(unittest.TestCase):
    def test_stops_only_what_runs_from_the_folder(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            app = tmp / "top" / "app"
            (app / "logs").mkdir(parents=True)
            shutil.copy(APP / "stop_all.sh", app)
            ours = subprocess.Popen(["sleep", "60"], cwd=app, start_new_session=True)
            # "Prometheus": saves when asked to close
            main = subprocess.Popen([sys.executable, "-c",
                                     "import signal,sys,time\n"
                                     "signal.signal(signal.SIGTERM, lambda *a: (open('saved','w').close(), sys.exit(0)))\n"
                                     "time.sleep(60)"], cwd=app, start_new_session=True)
            (app / "logs" / "running.pid").write_text(str(main.pid))
            other = subprocess.Popen(["sleep", "60"], cwd=tmp, start_new_session=True)
            time.sleep(0.3)
            out = subprocess.run(["bash", str(app / "stop_all.sh")], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIsNotNone(ours.poll() if ours.wait(5) is not None else None)
            self.assertTrue((app / "saved").exists())          # closed politely, so it saved
            self.assertIsNone(other.poll())                    # not ours: left alone
            other.kill()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
