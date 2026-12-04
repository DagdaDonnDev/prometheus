"""
Updating itself from GitHub (owner, 2026-12-04): check, update and undo,
with dulwich (no git installed) and with the git program. A real "GitHub"
repository on disk, and a copy one version behind it.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from core.app import updater as up


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                            GIT_COMMITTER_EMAIL="t@t"))


@unittest.skipUnless(shutil.which("git"), "needs git to make the test repositories")
class TestUpdater(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        # "GitHub": two versions
        self.origin = self.tmp / "origin"
        (self.origin / "app" / "core").mkdir(parents=True)
        _git(self.origin, "init", "-q", "-b", "main")
        (self.origin / "app" / "core" / "x.py").write_text("v1\n")
        (self.origin / "app" / "core" / "gone.py").write_text("old\n")
        (self.origin / "app" / "requirements.txt").write_text("numpy\n")
        (self.origin / ".gitignore").write_text("app/memory/\n")
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "-q", "-m", "first version")
        # the stick: a copy of version 1 with chats (ignored) and a hand-edited code file
        self.stick = self.tmp / "stick"
        _git(self.tmp, "clone", "-q", str(self.origin), str(self.stick))
        (self.stick / "app" / "memory").mkdir()
        (self.stick / "app" / "memory" / "tabs.json").write_text("my chats")
        (self.stick / "app" / "core" / "x.py").write_text("edited here\n")
        # GitHub moves on
        (self.origin / "app" / "core" / "x.py").write_text("v2\n")
        (self.origin / "app" / "core" / "new.py").write_text("new\n")
        (self.origin / "app" / "core" / "gone.py").unlink()
        _git(self.origin, "add", "-A")
        _git(self.origin, "commit", "-q", "-m", "second version: new things")
        self.patches = [mock.patch.object(up, "PROJECT_DIR", self.stick / "app"),
                        mock.patch.object(up, "STATE", self.stick / "app" / "memory" / "update_state.json"),
                        mock.patch.object(up, "LOG", self.stick / "app" / "logs" / "update.log")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, use_git_program: bool):
        backend = up._GitProgram if use_git_program else up._Dulwich
        with mock.patch.object(up, "_backend", lambda top: backend(top)):
            # Step 1: check — what's new, and the file edited on this copy
            self.assertTrue(up.due_today())
            c = up.check(self.stick, url=str(self.origin))
            self.assertTrue(c.ok, c.error)
            self.assertTrue(c.available)
            self.assertEqual(c.changes, ["second version: new things"])
            self.assertEqual(c.edited, ["app/core/x.py"])
            up.remember_check(c)
            self.assertFalse(up.due_today())
            self.assertEqual(up.read_state()["waiting"], 1)
            # Step 2: update — code is the new version, the chats untouched, the edit backed up
            r = up.apply(c.latest, self.stick, url=str(self.origin))
            self.assertTrue(r["ok"], r.get("error"))
            self.assertEqual((self.stick / "app" / "core" / "x.py").read_text(), "v2\n")
            self.assertTrue((self.stick / "app" / "core" / "new.py").exists())
            self.assertFalse((self.stick / "app" / "core" / "gone.py").exists())
            self.assertEqual((self.stick / "app" / "memory" / "tabs.json").read_text(), "my chats")
            with zipfile.ZipFile(r["backup"]) as z:
                self.assertEqual(z.read("app/core/x.py"), b"edited here\n")
            self.assertFalse(r["packages"])                    # requirements didn't change
            self.assertEqual(up.undo_target(), c.current)
            self.assertFalse(up.check(self.stick, url=str(self.origin)).available)    # now up to date
            # Step 3: undo — back to the first version
            r = up.apply(up.undo_target(), self.stick, undo=True)
            self.assertTrue(r["ok"], r.get("error"))
            self.assertEqual((self.stick / "app" / "core" / "x.py").read_text(), "v1\n")
            self.assertTrue((self.stick / "app" / "core" / "gone.py").exists())
            self.assertEqual(up.undo_target(), "")             # nothing more to undo

    def test_with_dulwich(self):
        try:
            import dulwich  # noqa: F401
        except ImportError:
            self.skipTest("dulwich isn't installed")
        self._run(use_git_program=False)

    def test_with_the_git_program(self):
        self._run(use_git_program=True)

    def test_the_helper_waits_then_updates_then_reopens(self):
        import subprocess as sp
        import sys
        import time
        with mock.patch.object(up, "_backend", lambda top: up._GitProgram(top)), \
                mock.patch.object(up, "top_dir", lambda: self.stick), \
                mock.patch.object(up, "repo_url", lambda top=None: str(self.origin)):
            latest = up.check(self.stick, url=str(self.origin)).latest
            app = sp.Popen([sys.executable, "-c", "import time; time.sleep(1.0)"])      # Prometheus, closing
            order = []
            with mock.patch.object(up, "relaunch", lambda: order.append(("reopened", time.time()))):
                started = time.time()
                code = up.main(["--apply", latest, "--wait", str(app.pid), "--restart"])
            app.wait()
        self.assertEqual(code, 0)
        self.assertGreater(order[0][1] - started, 0.8)            # waited for it to close
        self.assertEqual((self.stick / "app" / "core" / "x.py").read_text(), "v2\n")

    def test_new_packages_are_installed(self):
        (self.origin / "app" / "requirements.txt").write_text("numpy\ndulwich\n")
        _git(self.origin, "commit", "-q", "-am", "needs dulwich")
        with mock.patch.object(up, "_backend", lambda top: up._GitProgram(top)), \
                mock.patch.object(up, "install_packages", return_value=True) as install:
            c = up.check(self.stick, url=str(self.origin))
            r = up.apply(c.latest, self.stick, url=str(self.origin))
        self.assertTrue(r["packages"] and r["packages_ok"])
        install.assert_called_once()

    def test_no_git_folder_or_no_connection(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        self.assertIn(".git", up.check(plain).error)
        with mock.patch.object(up, "online", return_value=False):
            self.assertEqual(up.check(self.stick, url="https://example.invalid/x").error, "No internet connection.")

    def test_where_updates_come_from(self):
        (self.stick / ".git" / "config").write_text('[remote "origin"]\n\turl = https://github.com/a/b\n')
        self.assertEqual(up.repo_url(self.stick), "https://github.com/a/b")
        (self.stick / ".git" / "config").write_text('[remote "origin"]\n\turl = /some/local/path\n')
        self.assertEqual(up.repo_url(self.stick), up.REPO_URL)


if __name__ == "__main__":
    unittest.main()
