"""
"QThread: Destroyed while thread '' is still running" then exit -1073740791
(owner's debug log, 2026-12-04): Qt ends the app when a running QThread object
is thrown away. ui/threads.keep_alive holds one until it finishes.
"""
import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent

SCRIPT = textwrap.dedent("""
    import sys, time
    from PySide6.QtCore import QCoreApplication, QThread, QTimer
    from ui.threads import keep_alive, still_running
    app = QCoreApplication([])

    class Slow(QThread):
        def run(self):
            time.sleep(0.6)               # a model still loading

    class Owner:
        job = None
        def ask(self):
            if sys.argv[1] == "keep":
                keep_alive(self.job)
            self.job = Slow()
            self.job.start()

    owner = Owner()
    owner.ask()
    owner.ask()                            # a second question while the first still waits
    QTimer.singleShot(150, lambda: print("kept", still_running(), flush=True))
    QTimer.singleShot(1500, lambda: (print("left", still_running(), flush=True), app.quit()))
    app.exec()
    print("ok", flush=True)
""")


class TestKeepAlive(unittest.TestCase):
    def _run(self, mode):
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(APP)}
        return subprocess.run([sys.executable, "-c", SCRIPT, mode], cwd=APP, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_dropping_a_running_job_crashes_without_it(self):
        r = self._run("drop")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Destroyed while thread", r.stderr)

    def test_kept_job_finishes_and_is_let_go(self):
        r = self._run("keep")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("kept 1", r.stdout)
        self.assertIn("left 0", r.stdout)
        self.assertIn("ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
