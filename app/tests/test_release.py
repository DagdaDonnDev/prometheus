"""
Distributing Prometheus: the release zips (tools/make_release.py), a library zip brought in
on another computer without reading every book again (core/app/packs.py), Ollama fetched
into the folder (core/ai/ollama_local.download_ollama + core/app/fetch.py), and the
first-launch setup screen (ui/panels/setup_page.py). Downloads come from a local server.
"""

import http.server
import io
import json
import re
import os
import shutil
import socketserver
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))


class _Files(http.server.BaseHTTPRequestHandler):
    """Serves FILES[path] with Range support; DROP_AT cuts the first answer short."""
    FILES = {}
    DROP_AT = {}

    def do_GET(self):
        body = self.FILES.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        start = 0
        rng = self.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        cut = self.DROP_AT.pop(self.path, None)
        if cut is not None and not rng:
            self.wfile.write(body[:cut])                   # the connection drops part way
            self.wfile.flush()
            return
        self.wfile.write(body[start:])

    def log_message(self, *a):
        pass


def _serve():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Files)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class TestFetch(unittest.TestCase):
    def test_resumes_after_a_dropped_connection(self):
        from core.app import fetch
        server, base = _serve()
        self.addCleanup(server.shutdown)
        body = os.urandom(3 * fetch.PIECE + 123)
        _Files.FILES["/big.bin"] = body
        _Files.DROP_AT["/big.bin"] = fetch.PIECE + 7
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        said = []
        with mock.patch.object(fetch.time, "sleep", lambda s: None):
            got = fetch.download(base + "/big.bin", tmp / "big.bin", say=said.append)
        self.assertEqual(got.read_bytes(), body)
        self.assertFalse((tmp / "big.bin.part").exists())
        self.assertTrue(any("trying again" in s for s in said), said)
        self.assertTrue(any("Carrying on" in s for s in said), said)
        with self.assertRaises(fetch.FetchError):
            fetch.download(base + "/missing.bin", tmp / "m.bin", say=said.append)


class TestDownloadOllama(unittest.TestCase):
    def test_fetched_unpacked_and_found_in_the_folder(self):
        from core.ai import ollama_local as ol
        server, base = _serve()
        self.addCleanup(server.shutdown)
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as t:              # the macOS layout: ollama at the top
            data = b"#!/bin/sh\necho ollama\n"
            info = tarfile.TarInfo("ollama")
            info.size, info.mode = len(data), 0o755
            t.addfile(info, io.BytesIO(data))
            lib = tarfile.TarInfo("lib/ollama/libggml.so")
            lib.size = 3
            t.addfile(lib, io.BytesIO(b"abc"))
        _Files.FILES["/ollama-darwin.tgz"] = raw.getvalue()
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        (root / "ollama").mkdir()
        (root / "ollama" / "old.txt").write_text("an older copy")
        with mock.patch.object(ol, "PROJECT_DIR", root), mock.patch.object(ol, "RELEASES", base + "/"), \
                mock.patch.object(ol, "archive_name", return_value="ollama-darwin.tgz"), \
                mock.patch.object(ol.shutil, "which", return_value=None):
            self.assertEqual(ol.download_ollama(), 0)
            self.assertEqual(ol.find_ollama(), str(root / "ollama" / "ollama"))
        self.assertTrue((root / "ollama" / "lib" / "ollama" / "libggml.so").is_file())
        self.assertFalse((root / "ollama" / "old.txt").exists())            # replaced whole
        self.assertFalse((root / "downloads").exists())                     # the download is gone
        self.assertFalse((root / "ollama.new").exists() or (root / "ollama.old").exists())

    def test_windows_zip_layout_unpacks(self):
        from core.ai import ollama_local as ol
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        with zipfile.ZipFile(tmp / "ollama-windows-amd64.zip", "w") as z:
            z.writestr("ollama.exe", b"MZ")
            z.writestr("lib/ollama/vulkan/ggml-vulkan.dll", b"x")
        ol.unpack(tmp / "ollama-windows-amd64.zip", tmp / "out")
        self.assertTrue((tmp / "out" / "ollama.exe").is_file())
        self.assertTrue((tmp / "out" / "lib" / "ollama" / "vulkan" / "ggml-vulkan.dll").is_file())
        self.assertIn(ol.archive_name(), list(ol.ARCHIVES.values()) + [""])


def _library(root: Path, books=("survival/fire.pdf", "medical/wound.txt")):
    """A copy with books, page pictures, passages, a word search and the importer's notes."""
    import hashlib
    from core.library.library_index import LibraryIndex, source_signature
    kb = root / "knowledge_base"
    chunks, processed = [], {}
    for b in books:
        f = kb / b
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"%PDF fake " * 50 if b.endswith(".pdf") else b"Press firmly on the wound. " * 20)
        rel = f.relative_to(root)
        domain, source = rel.parts[1], f.stem
        processed[hashlib.md5(f"{rel}{f.stat().st_mtime}".encode()).hexdigest()] = {
            "file": str(rel), "source": source, "domain": domain, "chunks": 1, "paged": True}
        chunks.append({"content": f"{source} words about {domain} and the bow drill", "domain": domain,
                       "source": source, "page_num": 1})
    (kb / "survival" / "_images").mkdir(parents=True, exist_ok=True)
    (kb / "survival" / "_images" / "fire_p001.jpg").write_bytes(b"\xff\xd8jpg")
    (kb / "titles.json").write_text(json.dumps({"fire": "Fire Craft"}), encoding="utf-8")
    mem = root / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    (mem / "chunks_fallback.json").write_text(json.dumps(chunks), encoding="utf-8")
    (mem / "processed_sources.json").write_text(json.dumps(processed), encoding="utf-8")
    idx = LibraryIndex(mem / "library_search.sqlite")
    idx.build(chunks, source_signature(mem / "chunks_fallback.json"))
    idx.close()
    (mem / "config.json").write_text("{}", encoding="utf-8")                # personal: never packed
    (mem / "chats").mkdir()
    (mem / "chats" / "private.json").write_text("{}", encoding="utf-8")


class TestPacks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.old = os.getcwd()
        self.addCleanup(lambda: os.chdir(self.old))
        self.mine = self.tmp / "laptop"
        _library(self.mine)
        (self.mine / "knowledge_base" / "wikipedia").mkdir()
        (self.mine / "knowledge_base" / "wikipedia" / "Fire.txt").write_text("Fire is …", encoding="utf-8")

    def test_made_with_only_the_library(self):
        from core.app import packs
        z = packs.make("library", self.tmp / "out" / "Prometheus-Library.zip", self.mine, say=lambda s: None)
        names = zipfile.ZipFile(z).namelist()
        self.assertEqual(names[0], packs.PACK_FILE)
        self.assertIn("knowledge_base/survival/fire.pdf", names)
        self.assertIn("knowledge_base/survival/_images/fire_p001.jpg", names)
        self.assertIn("memory/library_search.sqlite", names)
        self.assertFalse([n for n in names if "wikipedia" in n or "chats" in n or "config.json" in n])
        info = packs.read_info(z)
        self.assertEqual((info["kind"], info["books"], info["has_index"]), ("library", 2, True))
        wiki = packs.make("wikipedia", self.tmp / "out" / "Prometheus-Wikipedia.zip", self.mine, say=lambda s: None)
        self.assertEqual([n for n in zipfile.ZipFile(wiki).namelist() if n != packs.PACK_FILE],
                         ["knowledge_base/wikipedia/Fire.txt"])

    def test_a_new_copy_takes_it_whole_and_reads_nothing_again(self):
        from core.app import inventory, packs
        from core.library.library_index import LibraryIndex
        download = self.tmp / "Downloads"
        new = download / "Prometheus" / "app"
        (new / "knowledge_base").mkdir(parents=True)
        packs.make("library", download / "Prometheus-Library.zip", self.mine, say=lambda s: None)
        time.sleep(1.1)                       # the copies land with other times than the originals
        found = packs.find(new)
        self.assertEqual([p.kind for p in found], ["library"])                 # beside the unzipped folder
        os.chdir(new)
        self.assertTrue(packs.bring_in(found[0].path, new, say=lambda s: None))
        self.assertTrue((new / "knowledge_base" / "survival" / "fire.pdf").is_file())
        self.assertEqual(inventory.new_books(new), [])                          # nothing to read again
        idx = LibraryIndex(new / "memory" / "library_search.sqlite")
        self.assertTrue(idx.fresh(new / "memory" / "chunks_fallback.json"))     # the search counts as made here
        idx.close()
        self.assertEqual(packs.waiting(new), [])
        self.assertFalse((new / "memory" / "chats").exists())

    def test_a_copy_with_its_own_books_only_adds_the_new_ones(self):
        from core.app import packs
        other = self.tmp / "other"
        _library(other, books=("survival/fire.pdf", "farming/seeds.txt"))
        z = packs.make("library", self.tmp / "lib.zip", self.mine, say=lambda s: None)
        before = (other / "memory" / "processed_sources.json").read_text(encoding="utf-8")
        ran = []
        with mock.patch.object(packs, "_run_importer", lambda root, say: ran.append(root) or True):
            self.assertTrue(packs.bring_in(z, other, say=lambda s: None))
        self.assertTrue((other / "knowledge_base" / "medical" / "wound.txt").is_file())     # new: added
        self.assertEqual(ran, [other])                                                       # then read
        self.assertEqual((other / "memory" / "processed_sources.json").read_text(encoding="utf-8"), before)

    def test_names_outside_the_folder_are_never_written(self):
        from core.app import packs
        bad = self.tmp / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr(packs.PACK_FILE, json.dumps({"kind": "wikipedia"}))
            z.writestr("knowledge_base/../../escaped.txt", "x")
            z.writestr("knowledge_base/wikipedia/ok.txt", "fine")
        dest = self.tmp / "dest"
        (dest / "knowledge_base").mkdir(parents=True)
        self.assertTrue(packs.bring_in(bad, dest, say=lambda s: None))
        self.assertFalse((self.tmp / "escaped.txt").exists())
        self.assertTrue((dest / "knowledge_base" / "wikipedia" / "ok.txt").is_file())
        self.assertIsNone(packs.read_info(self.tmp / "nothing.zip"))


class TestReleaseZip(unittest.TestCase):
    def test_the_app_zip_has_the_program_and_nothing_personal(self):
        import subprocess
        out = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(out, ignore_errors=True))
        done = subprocess.run([sys.executable, "tools/make_release.py", "--no-runtime", "--out", str(out)],
                              cwd=APP, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        made = list(out.glob("Prometheus-*.zip"))
        self.assertEqual(len(made), 1)
        names = set(zipfile.ZipFile(made[0]).namelist())
        for must in ("Prometheus/Prometheus.exe", "Prometheus/app/main.py", "Prometheus/app/release.json",
                     "Prometheus/Start here.txt", "Prometheus/app/core/app/config.py"):
            self.assertIn(must, names)
        for never in ("app/memory/", "app/models/", "app/voices/", "app/map/", "app/logs/", "packaging/android", "CLAUDE.md",
                      "chunks_fallback", "runtime/"):
            self.assertFalse([n for n in names if never in n], never)
        info = json.loads(zipfile.ZipFile(made[0]).read("Prometheus/app/release.json"))
        self.assertTrue(info["version"])
        self.assertIn(made[0].name, (out / "SHA256SUMS.txt").read_text())


class _Report:
    def __init__(self, items):
        self.items = items


class TestSetupScreen(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])

    def _pump(self, seconds, until):
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_ticks_sizes_runs_and_offers_a_restart(self):
        from core.app import inventory as inv
        from ui.panels import setup_page as sp
        job = lambda *a, **k: inv.Job("Get", [*a], **k)                       # noqa: E731
        quick = ["-c", "import time; [print(f'{p}%', flush=True) or time.sleep(0.02) for p in (10, 60, 100)]"]
        items = [
            inv.Item("The AI", "Ollama (runs the models)", inv.MISSING, job=job(*quick, online=True, size="about 1.8 GB")),
            inv.Item("The AI", "qwen3:4b-instruct", inv.MISSING, job=job(*quick, "--model", online=True,
                                                                          size="0.5–3 GB")),
            inv.Item("Library", "Wikipedia (top million articles)", inv.OPTIONAL, job=job("-c", "1/0", online=True,
                     size="27 GB download, about 15 GB kept")),
            inv.Item("Library", "Duplicate copies — can be deleted", inv.OPTIONAL, job=job("-c", "pass", confirm="x")),
            inv.Item("Map", "Heights", inv.MISSING, job=job("-c", "import sys; sys.exit(3)", online=True, size="about 1.25 GB")),
            inv.Item("Voice", "Piper", inv.OK),
        ]
        with mock.patch.object(sp.inventory, "scan", return_value=_Report(items)), \
                mock.patch.object(sp.shutil, "disk_usage", return_value=mock.Mock(free=40e9)):
            page = sp.SetupPage()
            self.assertTrue(self._pump(5, lambda: page.rows))
        names = {r.item.name: r for r in page.rows}
        self.assertNotIn("Duplicate copies — can be deleted", names)            # deleting: never here
        self.assertFalse(names["Wikipedia (top million articles)"].tick.isChecked())
        self.assertTrue(names["Ollama (runs the models)"].tick.isChecked())
        self.assertIn("up to 6.0 GB", page.space.text())                        # 1.8 + 3 + 1.25 (rounded)
        self.assertIn("Already here: Voice — Piper", page.have.text())
        with mock.patch.object(sp, "_Online") as online:
            online.return_value.done.connect.side_effect = lambda f: self._later.append(f)
            self._later = []
            page.start()
            for f in self._later:
                f(True)
        self.assertTrue(self._pump(20, lambda: page.go_btn.text() in ("Restart Prometheus", "Close")
                                   and not page.busy()))
        self.assertEqual(names["Ollama (runs the models)"].state.text(), "Done")
        self.assertTrue(names["Heights"].state.text().startswith("Didn't finish"))
        self.assertEqual(names["Wikipedia (top million articles)"].state.text(), "")      # not ticked: not run
        self.assertEqual(page.go_btn.text(), "Restart Prometheus")
        self.assertIn("except 1", page.space.text())

    def test_offline_skips_what_needs_the_internet(self):
        from core.app import inventory as inv
        from ui.panels import setup_page as sp
        items = [inv.Item("The AI", "Ollama (runs the models)", inv.MISSING,
                          job=inv.Job("Get", ["-c", "pass"], online=True, size="about 1.8 GB")),
                 inv.Item("Library", "Library — x.zip", inv.MISSING,
                          job=inv.Job("Bring it in", ["-c", "print('100%')"], size="1 GB"))]
        with mock.patch.object(sp.inventory, "scan", return_value=_Report(items)):
            page = sp.SetupPage()
            self.assertTrue(self._pump(5, lambda: page.rows))
        page._queue = [r for r in page.rows]
        page.go_btn.clicked.disconnect()
        page.go_btn.clicked.connect(page.stop)
        page._went_online(False)
        rows = {r.item.name: r for r in page.rows}
        self.assertTrue(self._pump(10, lambda: not page.busy() and rows["Library — x.zip"].state.text() == "Done"))
        self.assertEqual(rows["Ollama (runs the models)"].state.text(), "Skipped — needs the internet")

    def test_config_from_an_older_copy_skips_the_screen(self):
        from core.app import config as cfg_mod
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        path = tmp / "config.json"
        path.write_text(json.dumps({"assistant_name": "Prometheus"}), encoding="utf-8")
        with mock.patch.object(cfg_mod, "CONFIG_PATH", str(path)):
            self.assertTrue(cfg_mod.Config.load().setup_seen)
        self.assertFalse(cfg_mod.Config().setup_seen)                            # a brand-new copy


if __name__ == "__main__":
    unittest.main()


class TestReleaseWithoutGit(unittest.TestCase):
    """A Windows PC with GitHub Desktop has no git command: dulwich reads the same list."""

    def test_dulwich_lists_what_git_lists(self):
        import importlib
        sys.path.insert(0, str(APP / "tools"))
        old = os.getcwd()
        self.addCleanup(lambda: os.chdir(old))
        mr = importlib.import_module("make_release")
        with_git = mr.tracked()
        info_git = mr.version()
        with mock.patch.object(mr, "_git", return_value=""):
            without = mr.tracked()
            info = mr.version()
        self.assertEqual(sorted(without), sorted(with_git))
        self.assertEqual(info["commit"], info_git["commit"])
        self.assertIn("app/main.py", without)

    def test_the_bat_asks_and_passes_only_what_the_builder_knows(self):
        raw = (APP / "make_release.bat").read_bytes()
        self.assertTrue(raw.decode("ascii"))                               # cmd reads it as ANSI: plain ASCII
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))                  # every line CRLF
        text = raw.decode("ascii")
        self.assertIn(r"tools\make_release.py %ARGS%", text)
        builder = (APP / "tools" / "make_release.py").read_text(encoding="utf-8")
        for flag in re.findall(r"--[a-z-]+", text.split("%PY% tools\\make_release.py")[0]):
            if flag != "--fix-runtime" and flag != "--only":
                self.assertIn(f'"{flag}"', builder, flag)


class TestSetupUpdatesItself(unittest.TestCase):
    """A copy from a release zip (no .git) made updatable by setup, then updated at the restart."""

    def _git(self, cwd, *args):
        import subprocess
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                       capture_output=True)

    def setUp(self):
        import shutil as sh
        if sh.which("git") is None:
            self.skipTest("git isn't installed here (it only makes the test's own repository)")
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        # the project on "GitHub": two versions
        self.src = self.tmp / "project"
        (self.src / "app").mkdir(parents=True)
        (self.src / ".gitattributes").write_text("*.bat text eol=crlf\n")
        (self.src / "app" / "main.py").write_text("print('v1')\n")
        (self.src / "app" / "run.bat").write_bytes(b"@echo off\r\n:top\r\necho hi\r\n")
        self._git(self.src, "init", "-q", "-b", "main")
        self._git(self.src, "add", "-A")
        self._git(self.src, "commit", "-q", "-m", "one")
        import subprocess
        self.v1 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.src, capture_output=True, text=True).stdout.strip()
        (self.src / "app" / "main.py").write_text("print('v2')\n")
        (self.src / "app" / "new.py").write_text("x = 1\n")
        self._git(self.src, "add", "-A")
        self._git(self.src, "commit", "-q", "-m", "two")
        self.v2 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.src, capture_output=True, text=True).stdout.strip()
        # the release copy: version one's files, unzipped, no .git
        self.copy = self.tmp / "Prometheus"
        (self.copy / "app").mkdir(parents=True)
        (self.copy / ".gitattributes").write_text("*.bat text eol=crlf\n")
        (self.copy / "app" / "main.py").write_text("print('v1')\n")
        (self.copy / "app" / "run.bat").write_bytes(b"@echo off\r\n:top\r\necho hi\r\n")
        (self.copy / "app" / "release.json").write_text(json.dumps({"commit": self.v1}))
        (self.copy / "app" / "memory").mkdir()
        (self.copy / "app" / "memory" / "mine.json").write_text("{}")         # the person's own: untouched

    def test_made_updatable_then_updated(self):
        from core.app import updater
        with mock.patch.object(updater, "STATE", self.copy / "app" / "memory" / "update_state.json"), \
                mock.patch.object(updater, "LOG", self.copy / "app" / "logs" / "update.log"), \
                mock.patch.object(updater, "online", return_value=True):
            said = []
            result = updater.adopt(self.copy, url=str(self.src), say=said.append)
            self.assertTrue(result["ok"], result)
            self.assertEqual((result["current"], result["latest"], result["commits"]), (self.v1, self.v2, 1))
            self.assertTrue((self.copy / ".git").is_dir())
            self.assertEqual((self.copy / "app" / "main.py").read_text(), "print('v1')\n")  # nothing touched yet
            g = updater._backend(self.copy)
            self.assertEqual(g.changed(), [])                                # the index matches the files
            state = updater.read_state()
            self.assertEqual((state["waiting"], state["latest"], state["adopted"]), (1, self.v2, True))
            # the restart: the helper applies it
            done = updater.apply(self.v2, top=self.copy, url=str(self.src))
            self.assertTrue(done["ok"], done)
            self.assertEqual(done["backup"], "")                              # a fresh copy: nothing to keep
            self.assertEqual((self.copy / "app" / "main.py").read_text(), "print('v2')\n")
            self.assertTrue((self.copy / "app" / "new.py").is_file())
            self.assertTrue((self.copy / "app" / "memory" / "mine.json").is_file())
            self.assertNotIn(b"\n", (self.copy / "app" / "run.bat").read_bytes().replace(b"\r\n", b""))
            # a later run: already a git copy, only checks
            again = updater.adopt(self.copy, url=str(self.src), say=said.append)
            self.assertEqual((again["ok"], again["commits"]), (True, 0))

    def test_a_failure_leaves_no_half_made_git_folder(self):
        from core.app import updater
        with mock.patch.object(updater, "STATE", self.copy / "app" / "memory" / "update_state.json"):
            result = updater.adopt(self.copy, url=str(self.tmp / "nowhere"), say=lambda s: None)
        self.assertFalse(result["ok"])
        self.assertFalse((self.copy / ".git").exists())

    def test_the_setup_screen_offers_it_first(self):
        from PySide6.QtWidgets import QApplication
        from ui.panels import setup_page as sp
        app = QApplication.instance() or QApplication([])
        with mock.patch.object(sp.inventory, "scan", return_value=_Report([])):
            page = sp.SetupPage()
            end = time.time() + 5
            while not page.rows and time.time() < end:
                app.processEvents()
                time.sleep(0.02)
        first = page.rows[0]
        self.assertEqual(first.item.group, "Prometheus")
        self.assertTrue(first.tick.isChecked())
        self.assertEqual(first.job.args, ["-m", "core.app.updater", "--adopt"])
