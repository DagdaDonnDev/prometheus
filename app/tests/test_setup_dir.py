"""prometheus_setup beside the prometheus folder is found (owner, 2026-12-10), even with an
empty one left inside app/, and a moved Wikipedia dump isn't downloaded again."""
import shutil
import tempfile
import unittest
from pathlib import Path

from core.app import paths


class TestSetupDir(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.app = self.d / "prometheus" / "app"
        self.app.mkdir(parents=True)
        self.beside = self.d / "prometheus_setup"

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_beside_the_prometheus_folder(self):
        self.beside.mkdir()
        (self.beside / "enwiki-latest-pages-articles-multistream.xml.bz2.part").write_bytes(b"x")
        (self.app / "prometheus_setup").mkdir()                 # an empty one left behind
        self.assertEqual(paths.setup_dir(self.app), self.beside)
        self.assertEqual(paths.find_setup_file("enwiki-latest-pages-articles-multistream.xml.bz2", self.app),
                         self.beside)
        self.assertIsNone(paths.find_setup_file("other.bz2", self.app))

    def test_a_finished_dump_beats_a_stale_part(self):
        name = "enwiki-latest-pages-articles-multistream.xml.bz2"
        (self.app / "prometheus_setup").mkdir()
        (self.app / "prometheus_setup" / (name + ".part")).write_bytes(b"x")
        self.beside.mkdir()
        (self.beside / name).write_bytes(b"x")
        self.assertEqual(paths.find_setup_file(name, self.app), self.beside)

    def test_nothing_yet_inside_app(self):
        self.assertEqual(paths.setup_dir(self.app), self.app / "prometheus_setup")


if __name__ == "__main__":
    unittest.main()
