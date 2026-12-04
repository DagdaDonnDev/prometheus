"""tools/make_portable.py: everything gathered into the folder, nothing outside left behind."""

import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import make_portable as mp
from core.ai import ollama_local as ol


def _fake_model(store: Path, name: str):
    data = b"weights"
    d = "sha256:" + hashlib.sha256(data).hexdigest()
    (store / "blobs").mkdir(parents=True, exist_ok=True)
    (store / "blobs" / d.replace(":", "-")).write_bytes(data)
    m = store / ol._manifest_rel(name)
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_text(json.dumps({"config": {"digest": d}, "layers": []}))


class TestPortable(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.root = t / "prometheus"
        self.root.mkdir()
        self.home_store = t / "home" / ".ollama" / "models"
        for name in (ol.SPEAKER_MODEL, ol.DEFAULT_MODEL):
            _fake_model(self.home_store, name)
        # An installed Ollama (Linux layout: bin/ollama + lib/ollama/…)
        inst = t / "usr"
        (inst / "bin").mkdir(parents=True)
        exe = inst / "bin" / "ollama"
        exe.write_text("#!/bin/sh\necho 'ollama version is 9.9'\n")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        (inst / "lib" / "ollama").mkdir(parents=True)
        (inst / "lib" / "ollama" / "libggml.so").write_bytes(b"x" * 10)
        self.inst = inst
        self.patches = [
            mock.patch.object(mp, "ROOT", self.root),
            mock.patch.object(mp, "OLLAMA_DIR", self.root / "ollama"),
            mock.patch.object(mp, "PIPER_DIR", self.root / "piper"),
            mock.patch.object(ol, "PROJECT_DIR", self.root),
            mock.patch.object(ol, "MODELS_DIR", self.root / "models"),
            mock.patch.object(ol, "default_store", lambda: self.home_store),
            mock.patch.dict(os.environ, {"PATH": str(inst / "bin") + os.pathsep + os.environ["PATH"]}),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_models_move_in(self):
        self.assertFalse(mp.step_models(check=True))
        self.assertTrue(mp.step_models(check=False))
        for name in (ol.SPEAKER_MODEL, ol.DEFAULT_MODEL):
            self.assertIsNotNone(ol._find_manifest(self.root / "models", name))
            self.assertIsNone(ol._find_manifest(self.home_store, name))     # moved, not copied
        self.assertTrue(mp.step_models(check=True))

    @unittest.skipIf(os.name == "nt", "Linux install layout")
    def test_ollama_copied_with_its_libraries_and_used_first(self):
        self.assertFalse(mp.step_ollama(check=True))
        self.assertTrue(mp.step_ollama(check=False))
        self.assertTrue((self.root / "ollama" / "bin" / "ollama").is_file())
        self.assertTrue((self.root / "ollama" / "lib" / "ollama" / "libggml.so").is_file())
        self.assertEqual(ol.find_ollama(), str(self.root / "ollama" / "bin" / "ollama"))
        self.assertTrue(mp.step_ollama(check=True))

    def _gpu_libs(self):
        lib = self.root / "ollama" / "lib" / "ollama"
        for name in ("cuda_v12", "cuda_v13", "rocm", "vulkan"):
            (lib / name).mkdir(parents=True)
            (lib / name / "x.dll").write_bytes(b"x" * 100)
        (lib / "ggml-cpu.dll").write_bytes(b"c")
        return lib

    def test_every_graphics_card_kept_by_default(self):
        lib = self._gpu_libs()
        self.assertEqual(mp.trim_ollama("all"), 0)
        self.assertEqual(sorted(p.name for p in lib.iterdir()),
                         ["cuda_v12", "cuda_v13", "ggml-cpu.dll", "rocm", "vulkan"])

    def test_trim_to_one_maker_keeps_vulkan_and_cpu(self):
        lib = self._gpu_libs()
        self.assertEqual(mp.trim_ollama("nvidia"), 100)
        self.assertEqual(sorted(p.name for p in lib.iterdir()),
                         ["cuda_v12", "cuda_v13", "ggml-cpu.dll", "vulkan"])
        mp.trim_ollama("intel")                                       # neither NVIDIA nor AMD
        self.assertEqual(sorted(p.name for p in lib.iterdir()), ["ggml-cpu.dll", "vulkan"])

    def test_half_set_up_python_is_finished_not_skipped(self):
        rt = self.root / "runtime" / "python"
        rt.mkdir(parents=True)
        (rt / "python.exe").write_bytes(b"")
        with mock.patch.object(mp, "RUNTIME", rt), mock.patch.object(mp.os, "name", "nt"), \
                mock.patch.object(mp, "_install_packages", return_value=True) as install:
            self.assertFalse(mp.step_python(check=True))                 # reported, not "ok"
            self.assertTrue(mp.step_python(check=False))
            install.assert_called_once()
            (rt / "Lib" / "site-packages" / "PySide6").mkdir(parents=True)
            (self.root / "requirements.txt").write_text("PySide6-Essentials\nfaster-whisper  # voice\n")
            install.reset_mock()
            with mock.patch.object(mp, "missing_packages", return_value=[]):
                self.assertTrue(mp.step_python(check=False))          # all there: nothing to do
                install.assert_not_called()
            with mock.patch.object(mp, "missing_packages", return_value=["faster-whisper"]):
                self.assertTrue(mp.step_python(check=True))           # can start; the extra is named
                self.assertTrue(mp.step_python(check=False))
                install.assert_called_once()                          # a rerun fills in what's missing

    def test_piper_and_whisper_come_in(self):
        from core.voice import voice_manager
        from core.app import paths
        setup = self.root.parent / "prometheus_setup" / "piper_windows" / "piper"
        (setup / "espeak-ng-data").mkdir(parents=True)
        exe = setup / ("piper.exe" if os.name == "nt" else "piper")
        exe.write_text("x")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        snap = self.root / "memory" / "model_cache" / "models--Systran--faster-whisper-tiny" / "snapshots" / "abc"
        snap.mkdir(parents=True)
        (snap / "model.bin").write_bytes(b"w")
        with mock.patch.object(paths, "PROJECT_DIR", self.root), \
                mock.patch.dict(os.environ, {"PATH": "/nonexistent"}), \
                mock.patch("core.app.config.CONFIG_PATH", str(self.root / "memory" / "config.json")):
            self.assertFalse(mp.step_voice(check=True))
            self.assertTrue(mp.step_voice(check=False))
            self.assertTrue((self.root / "piper" / exe.name).is_file())
            self.assertTrue((self.root / "piper" / "espeak-ng-data").is_dir())    # kept beside it
            self.assertTrue((self.root / "models" / "whisper" / "tiny" / "model.bin").is_file())

    def test_portable_python_reads_installed_packages(self):
        d = self.root / "py"
        d.mkdir()
        (d / "python313._pth").write_text("python313.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n")
        mp.enable_site_packages(d)
        lines = (d / "python313._pth").read_text().splitlines()
        self.assertIn("import site", lines)
        self.assertNotIn("#import site", lines)
        self.assertEqual(lines[0], r"Lib\site-packages")
        self.assertEqual(lines[1], "..\\..")                          # the app folder: python -m core.…
        self.assertFalse(mp.enable_site_packages(d))                 # running twice changes nothing
        self.assertEqual((d / "python313._pth").read_text().splitlines(), lines)

    def test_launchers(self):
        # Next to the app folder: the committed exe stays, the .sh is written
        (self.root.parent / "Prometheus.exe").write_bytes(b"MZ")
        mp.step_launchers(check=False)
        sh = self.root.parent / "prometheus.sh"
        self.assertTrue(os.access(sh, os.X_OK))
        self.assertIn('cd "$(dirname "$0")/app"', sh.read_text())
        self.assertFalse((self.root / "Prometheus.bat").exists())


    def test_card_sizes(self):
        # The owner's top-1M Wikipedia (~15 GB) needs a bigger card than 16 GB
        self.assertEqual(mp.card_limit_gib(16), 14)          # as before
        self.assertEqual(mp.card_limit_gib(32), 28)
        self.assertEqual(mp.card_limit_gib(64), 56)

if __name__ == "__main__":
    unittest.main()


class TestPortablePythonPackages(unittest.TestCase):
    """Owner, 2026-12-04: run from the Microsoft Store Python, the portable one
    saw the Store's own packages — pip installed nothing and said "ready"."""

    def test_requirements_and_names(self):
        specs = mp.requirements()
        self.assertIn("PySide6-Essentials>=6.6.0", specs)
        self.assertFalse(any(s.startswith("#") or not s for s in specs))
        self.assertEqual(mp._name("PySide6-Essentials>=6.6.0"), "PySide6-Essentials")
        self.assertEqual(mp._name("lxml"), "lxml")
        self.assertEqual(set(mp.CORE_PACKAGES) <= {mp._name(s) for s in specs}, True)

    def test_its_own_python_never_reads_a_pcs_packages(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "x", "PIP_USER": "1", "PYTHONHOME": "y"}):
            env = mp._own_env()
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        for key in ("PYTHONPATH", "PIP_USER", "PYTHONHOME"):
            self.assertNotIn(key, env)

    def test_a_package_only_counts_if_its_in_the_portable_folder(self):
        import sys
        import numpy
        home = Path(numpy.__file__).resolve().parents[2]          # …/lib/python3.x
        self.assertEqual(mp.missing_packages(Path(sys.executable), ["numpy", "no-such-thing-xyz"], inside=home),
                         ["no-such-thing-xyz"])
        # seen somewhere else on this computer = missing from the portable folder
        self.assertEqual(mp.missing_packages(Path(sys.executable), ["numpy"], inside=Path(tempfile.gettempdir())),
                         ["numpy"])

    def test_pyside_must_load_from_the_portable_folder(self):
        import sys
        import PySide6
        with mock.patch.object(mp, "RUNTIME", Path(PySide6.__file__).resolve().parents[2]):
            self.assertTrue(mp.loads_own_pyside(Path(sys.executable)))
        with mock.patch.object(mp, "RUNTIME", Path(tempfile.gettempdir()) / "elsewhere"):
            self.assertFalse(mp.loads_own_pyside(Path(sys.executable)))      # the owner's case: from the PC

    def test_core_first_then_each_extra_and_failures_named(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "Lib" / "site-packages" / "pip").mkdir(parents=True)
        calls = []

        def pip(exe, specs):
            calls.append(list(specs))
            return 1 if any(s.startswith("faster-whisper") for s in specs) else 0

        everything = [mp._name(s) for s in mp.requirements()]
        with mock.patch.object(mp, "RUNTIME", tmp), mock.patch.object(mp, "_pip", pip), \
                mock.patch.object(mp, "missing_packages", lambda exe, names, inside=None: list(names)), \
                mock.patch.object(mp, "loads_own_pyside", lambda exe: True), \
                mock.patch.object(mp, "enable_site_packages", lambda d: None):
            self.assertTrue(mp._install_packages(tmp / "python.exe"))
        self.assertEqual({mp._name(s) for s in calls[0]}, set(mp.CORE_PACKAGES))    # together, first
        self.assertTrue(all(len(c) == 1 for c in calls[1:]))                         # then one at a time
        self.assertEqual({mp._name(c[0]) for c in calls[1:]}, set(everything) - set(mp.CORE_PACKAGES))
        # the window's packages failing stops it (nothing to start with)
        with mock.patch.object(mp, "RUNTIME", tmp), mock.patch.object(mp, "_pip", lambda e, s: 1), \
                mock.patch.object(mp, "missing_packages", lambda exe, names, inside=None: list(names)), \
                mock.patch.object(mp, "enable_site_packages", lambda d: None):
            self.assertFalse(mp._install_packages(tmp / "python.exe"))
