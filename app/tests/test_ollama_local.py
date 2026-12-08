"""prometheus/models: moving a model in, and running our own Ollama for it."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from core.ai import ollama_local as ol


def _blob(store: Path, data: bytes) -> str:
    d = "sha256:" + hashlib.sha256(data).hexdigest()
    (store / "blobs").mkdir(parents=True, exist_ok=True)
    (store / "blobs" / d.replace(":", "-")).write_bytes(data)
    return d


def _model(store: Path, name: str, blobs) -> Path:
    digests = [_blob(store, b) for b in blobs]
    m = store / ol._manifest_rel(name)
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_text(json.dumps({"config": {"digest": digests[0]},
                             "layers": [{"digest": d} for d in digests[1:]]}))
    return m


class TestNames(unittest.TestCase):
    def test_manifest_paths(self):
        self.assertEqual(ol._manifest_rel("llama3.2:3b").as_posix(),
                         "manifests/registry.ollama.ai/library/llama3.2/3b")
        self.assertEqual(ol._manifest_rel(ol.DEFAULT_MODEL).as_posix(),
                         "manifests/hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF/latest")
        self.assertEqual(ol._manifest_rel("bob/x").as_posix(),
                         "manifests/registry.ollama.ai/bob/x/latest")


class TestMove(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = Path(self.tmp.name) / "home_ollama"
        self.dst = Path(self.tmp.name) / "prometheus_models"
        self.quiet = lambda *_: None

    def tearDown(self):
        self.tmp.cleanup()

    def test_move_keeps_blobs_other_models_use(self):
        _model(self.src, ol.DEFAULT_MODEL, [b"config", b"weights" * 1000, b"shared template"])
        _model(self.src, "llama3.2:3b", [b"other config", b"shared template"])
        ok = ol.move_model(ol.DEFAULT_MODEL.lower(), self.src, self.dst, say=self.quiet)
        self.assertTrue(ok)
        # Here: manifest + all three blobs
        self.assertIsNotNone(ol._find_manifest(self.dst, ol.DEFAULT_MODEL))
        self.assertEqual(len(list((self.dst / "blobs").iterdir())), 3)
        # Old folder: our manifest gone, our own blobs gone, the shared one kept
        self.assertIsNone(ol._find_manifest(self.src, ol.DEFAULT_MODEL))
        left = {p.read_bytes() for p in (self.src / "blobs").iterdir()}
        self.assertEqual(left, {b"other config", b"shared template"})
        # Doing it again is harmless
        self.assertTrue(ol.move_model(ol.DEFAULT_MODEL, self.src, self.dst, say=self.quiet))

    def test_bad_copy_is_not_moved(self):
        m = _model(self.src, ol.DEFAULT_MODEL, [b"config", b"weights"])
        bad = next(p for p in (self.src / "blobs").iterdir() if p.read_bytes() == b"weights")
        bad.write_bytes(b"corrupted")                 # doesn't match its name any more
        self.assertFalse(ol.move_model(ol.DEFAULT_MODEL, self.src, self.dst, say=self.quiet))
        self.assertTrue(m.exists())                   # old copy untouched
        self.assertIsNone(ol._find_manifest(self.dst, ol.DEFAULT_MODEL))

    def test_locked_old_copy_is_finished_next_time(self):
        _model(self.src, ol.DEFAULT_MODEL, [b"config", b"weights"])
        real_unlink = Path.unlink
        def locked(self_, *a, **k):
            if self_.parent.name == "blobs" and self_.read_bytes() == b"weights":
                raise PermissionError("in use")
            return real_unlink(self_, *a, **k)
        notes = []
        with mock.patch.object(Path, "unlink", locked):
            self.assertTrue(ol.move_model(ol.DEFAULT_MODEL, self.src, self.dst, say=notes.append))
        self.assertTrue(any("still in use" in n for n in notes))
        self.assertIsNotNone(ol._find_manifest(self.src, ol.DEFAULT_MODEL))   # kept for next time
        # Ollama closed: run again
        self.assertTrue(ol.move_model(ol.DEFAULT_MODEL, self.src, self.dst, say=self.quiet))
        self.assertIsNone(ol._find_manifest(self.src, ol.DEFAULT_MODEL))
        self.assertEqual(list((self.src / "blobs").iterdir()), [])

    def test_missing_model(self):
        self.assertFalse(ol.move_model("nothing:here", self.src, self.dst, say=self.quiet))

    def test_local_models_listing(self):
        with mock.patch.object(ol, "MODELS_DIR", self.dst):
            self.assertFalse(ol.has_local_models())
            _model(self.dst, ol.DEFAULT_MODEL, [b"c"])
            _model(self.dst, "llama3.2:3b", [b"d"])
            self.assertEqual(ol.local_models(),
                             ["hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest", "llama3.2:3b"])


FAKE_SERVE = r'''
import http.server, json, os
host, port = os.environ["OLLAMA_HOST"].split(":")
assert os.environ["OLLAMA_MODELS"]
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        names = [n for n in os.environ.get("FAKE_NAMES", "").split(",") if n]
        body = json.dumps({"models": [{"name": n} for n in names]}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.HTTPServer((host, int(port)), H).serve_forever()
'''


def setUpModule():
    # start() reads/writes which graphics-card route this PC uses: never the real
    # memory/ollama_gpu.json, and the stand-in servers below are "known" PCs
    # (no waiting for Ollama's device report)
    global _gpu_patch
    tmp = tempfile.mkdtemp()
    state = Path(tmp) / "ollama_gpu.json"
    state.write_text(json.dumps({ol._machine(): {"how": "gpu", "checked": "2026-01-01"}}))
    _gpu_patch = mock.patch.object(ol, "GPU_STATE", state)
    _gpu_patch.start()


def tearDownModule():
    _gpu_patch.stop()


class TestOwnServer(unittest.TestCase):
    def test_start_connect_stop(self):
        # A stand-in for `ollama serve`: run as `python serve` from a temp folder
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "serve").write_text(FAKE_SERVE)
        models = root / "models"
        _model(models, ol.DEFAULT_MODEL, [b"c"])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        host = f"127.0.0.1:{port}"
        cwd = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, cwd)
        with mock.patch.multiple(ol, MODELS_DIR=models, HOST=host, URL=f"http://{host}", PORTS=(port,)), \
                mock.patch.dict(os.environ, {"FAKE_NAMES": ol.DEFAULT_MODEL}), \
                mock.patch.object(ol, "find_ollama", return_value=sys.executable):
            self.assertTrue(ol.start(wait=10))
            self.assertTrue(ol.answering())
            self.assertEqual(ol.active_url(), f"http://{host}")
            # The app's Ollama client tries it first
            from core.ai.llm import LLMEngine
            from core.app.config import Config
            llm = LLMEngine(Config())
            self.assertEqual(llm._candidate_urls()[0], f"http://{host}")
            self.assertTrue(llm.is_available())
            self.assertEqual(llm.base_url, f"http://{host}")
            ol.stop()
            time.sleep(0.3)
            self.assertFalse(ol.answering())

    def test_old_server_with_other_models_is_left_alone(self):
        # Owner, after moving the folder into app/: an Ollama still running on
        # 11435 from the old place said the models weren't there
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "serve").write_text(FAKE_SERVE)
        models = root / "models"
        _model(models, ol.DEFAULT_MODEL, [b"c"])
        ports = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                ports.append(s.getsockname()[1])
        old = subprocess.Popen([sys.executable, str(root / "serve")],
                               env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{ports[0]}",
                                    "OLLAMA_MODELS": "elsewhere", "FAKE_NAMES": ""})
        self.addCleanup(old.kill)
        for _ in range(40):
            if ol.answering(f"http://127.0.0.1:{ports[0]}"):
                break
            time.sleep(0.1)
        cwd = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, cwd)
        with mock.patch.multiple(ol, MODELS_DIR=models, PORTS=tuple(ports), _proc=None), \
                mock.patch.dict(os.environ, {"FAKE_NAMES": ol.DEFAULT_MODEL}), \
                mock.patch.object(ol, "find_ollama", return_value=sys.executable):
            self.assertTrue(ol.start(wait=10))
            self.assertEqual(ol.active_url(), f"http://127.0.0.1:{ports[1]}")
            self.assertTrue(ol.serves_ours(ol.URL))
            ol.stop()
        ol._use(11435)

    def test_old_ollama_on_our_port_is_stopped(self):
        # It can sit on graphics-card memory (owner: 1.1 GB free of 8 GB)
        import shutil as sh
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "serve").write_text(FAKE_SERVE)
        fake_ollama = root / "ollama"                       # a process named "ollama"
        os.symlink(os.path.realpath(sys.executable), fake_ollama)
        models = root / "models"
        _model(models, ol.DEFAULT_MODEL, [b"c"])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        old = subprocess.Popen([str(fake_ollama), str(root / "serve")],
                               env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}",
                                    "OLLAMA_MODELS": "elsewhere", "FAKE_NAMES": ""})
        self.addCleanup(old.kill)
        for _ in range(40):
            if ol.answering(f"http://127.0.0.1:{port}"):
                break
            time.sleep(0.1)
        with mock.patch.multiple(ol, MODELS_DIR=models, PORTS=(port,)):
            done = ol.clear_stale()
        if not done:
            self.skipTest("can't see which process holds the port here (no lsof)")
        self.assertIn(f"port {port}", done[0])
        old.wait(timeout=5)
        self.assertIsNotNone(old.poll())

    def test_a_server_that_isnt_ollama_is_left_alone(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "serve").write_text(FAKE_SERVE)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        other = subprocess.Popen([sys.executable, str(root / "serve")],
                                 env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}",
                                      "OLLAMA_MODELS": "x", "FAKE_NAMES": ""})
        self.addCleanup(other.kill)
        for _ in range(40):
            if ol.answering(f"http://127.0.0.1:{port}"):
                break
            time.sleep(0.1)
        with mock.patch.multiple(ol, PORTS=(port,)):
            self.assertEqual(ol.clear_stale(), [])
        self.assertIsNone(other.poll())

    def test_not_used_without_local_models(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(ol, "MODELS_DIR", Path(t)):
            self.assertFalse(ol.start())
            self.assertEqual(ol.active_url(), "")


class TestSwapWatch(unittest.TestCase):
    def test_two_swaps_mean_one_model(self):
        from core.ai.llm import LLMEngine
        from core.ai.librarian import Librarian
        from core.app.config import Config
        llm = LLMEngine(Config())
        lib = Librarian(llm)
        llm._note_load("qwen3:1.7b", 1400)       # first loads don't count
        llm._note_load("lfm", 1400)
        self.assertTrue(lib.enabled())
        llm._note_load("qwen3:1.7b", 30)          # stayed loaded
        llm._note_load("lfm", 1700)               # swapped back in
        self.assertTrue(lib.enabled())
        llm._note_load("qwen3:1.7b", 1600)
        self.assertFalse(lib.enabled())           # thrashing: librarian off


if __name__ == "__main__":
    unittest.main()


class TestNoFlashingWindows(unittest.TestCase):
    """Owner, 2026-12-03: "why does a black window popup and close every couple of seconds"."""

    def test_windows_gets_a_hidden_console_for_ollama_and_none_for_tools(self):
        from unittest import mock
        from core.app import quiet
        with mock.patch.object(quiet.os, "name", "nt"):
            if not hasattr(subprocess, "STARTUPINFO"):          # not on Windows: stand-ins
                class _Info:
                    dwFlags = 0
                    wShowWindow = 1
                with mock.patch.object(subprocess, "STARTUPINFO", _Info, create=True):
                    server = quiet.server()
            else:
                server = quiet.server()
            tool = quiet.tool()
        self.assertEqual(server["creationflags"], 0x10)              # CREATE_NEW_CONSOLE …
        self.assertEqual(server["startupinfo"].wShowWindow, 0)       # … hidden
        self.assertEqual(server["startupinfo"].dwFlags & 1, 1)
        self.assertEqual(tool["creationflags"], 0x08000000)          # CREATE_NO_WINDOW
        if os.name != "nt":
            self.assertEqual((quiet.server(), quiet.tool()), ({}, {}))

    def test_every_program_the_app_starts_is_quiet(self):
        """No subprocess call in the app without hidden-window settings."""
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        loud = []
        for path in list((root / "core").rglob("*.py")) + list((root / "ui").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            for m in re.finditer(r"subprocess\.(run|Popen|call|check_output)\(", text):
                call = text[m.start():text.find("\n\n", m.start())]
                depth, end = 0, 0
                for i, ch in enumerate(call):
                    depth += ch == "("
                    depth -= ch == ")"
                    if depth == 0 and ch == ")":
                        end = i
                        break
                call = call[:end]
                if "quiet." in call or "creationflags" in call:
                    continue
                line = text[:m.start()].count("\n") + 1
                # Not Windows-only paths: Linux/mac players, lsof, sysctl, the ollama command typed
                # in a console (pull, ollama.bat)
                if re.search(r'"(aplay|paplay|afplay|mpg123|lsof|sysctl)"|player, path|\[exe, \*args\]', call):
                    continue
                loud.append(f"{path.relative_to(root)}:{line}")
        self.assertEqual(loud, [])


class TestRemovingAModel(unittest.TestCase):
    """Owner, 2026-12-03: "download the better ollama model and delete the old one"."""

    def test_remove_keeps_shared_blobs_and_models_in_use(self):
        from unittest import mock
        from core.ai import ollama_local as ol
        store = Path(tempfile.mkdtemp())

        def model(name, digests):
            rel = ol._manifest_rel(name)
            path = store / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"layers": [{"digest": d} for d in digests],
                                        "config": {"digest": digests[0]}}))
            for d in digests:
                (store / "blobs").mkdir(exist_ok=True)
                (store / "blobs" / d.replace(":", "-")).write_bytes(b"x" * 1000)
        model("qwen3:4b", ["sha256:aaa", "sha256:shared"])
        model("qwen3:4b-instruct", ["sha256:bbb", "sha256:shared"])
        with mock.patch.object(ol, "MODELS_DIR", store), \
                mock.patch.object(ol, "_configured_models", return_value=["qwen3:4b-instruct"]):
            self.assertEqual(ol.remove("qwen3:4b-instruct"), 1)        # Settings uses it: kept
            self.assertEqual(ol.remove("qwen3:4b"), 0)
            self.assertEqual(ol.local_models(), ["qwen3:4b-instruct"])
            self.assertFalse((store / "blobs" / "sha256-aaa").exists())
            self.assertTrue((store / "blobs" / "sha256-shared").exists())   # the other model needs it
            self.assertEqual(ol.remove("qwen3:4b"), 1)                 # already gone


class TestRunnersLeftBehind(unittest.TestCase):
    """Owner's log, 2026-12-03: model runners from a closed Prometheus kept the
    graphics card, so the next session read its prompt at processor speed."""

    def test_only_orphaned_runners_of_a_prometheus_copy(self):
        from core.ai import ollama_local as ol
        procs = [
            # a closed Prometheus's runner (its serve is gone) — Windows path
            {"pid": 11, "ppid": 4, "exe": r"C:\Users\x\prometheus\app\ollama\ollama.exe",
             "cmd": r'"C:\Users\x\prometheus\app\ollama\ollama.exe" runner --model x --port 5000'},
            # the running copy: serve and its runner (parent alive) — kept
            {"pid": 20, "ppid": 3, "exe": r"E:\prometheus\app\ollama\ollama.exe", "cmd": "ollama.exe serve"},
            {"pid": 21, "ppid": 20, "exe": r"E:\prometheus\app\ollama\ollama.exe", "cmd": "ollama.exe runner --model y"},
            # the user's own Ollama install — never touched
            {"pid": 30, "ppid": 1, "exe": r"C:\Program Files\Ollama\ollama.exe", "cmd": "ollama.exe runner --model z"},
            # Linux path, orphaned
            {"pid": 40, "ppid": 1, "exe": "/home/u/prometheus/app/ollama/bin/ollama", "cmd": "ollama runner --model q"},
        ]
        self.assertEqual([p["pid"] for p in ol.orphans(procs)], [11, 40])

    def test_reading_windows_process_list(self):
        from core.ai import ollama_local as ol
        one = json.dumps({"ProcessId": 5, "ParentProcessId": 2, "ExecutablePath": "a", "CommandLine": "b"})
        self.assertEqual(ol.parse_windows_processes(one), [{"pid": 5, "ppid": 2, "exe": "a", "cmd": "b"}])
        many = json.dumps([{"ProcessId": 5, "ParentProcessId": 2, "ExecutablePath": None, "CommandLine": None}] * 2)
        self.assertEqual(len(ol.parse_windows_processes(many)), 2)
        self.assertEqual(ol.parse_windows_processes(""), [])
        self.assertEqual(ol.parse_windows_processes("not json"), [])

    @unittest.skipIf(os.name == "nt", "the real-process check uses /proc")
    def test_a_real_orphan_is_found_and_stopped(self):
        from core.ai import ollama_local as ol
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "prometheus" / "app" / "ollama" / "ollama"
            fake.parent.mkdir(parents=True)
            shutil_copy = __import__("shutil").copy
            shutil_copy(sys.executable, fake)                 # a program called "ollama" in a Prometheus folder
            env = dict(os.environ, PYTHONHOME=sys.base_prefix)    # the copy still finds its library
            proc = subprocess.Popen([str(fake), "-c", "import time; time.sleep(60)", "runner", "--model", "x"],
                                    env=env)
            try:
                time.sleep(0.5)
                mine = [p for p in ol.orphans(ol._ollama_processes()) if p["pid"] == proc.pid]
                self.assertEqual(len(mine), 1)                 # its parent (this test) isn't an ollama
                said = ol.clear_orphans()
                self.assertTrue(any(str(proc.pid) in s for s in said))
                self.assertIsNotNone(proc.wait(timeout=5))
            finally:
                if proc.poll() is None:
                    proc.kill()

    @unittest.skipIf(os.name == "nt", "process groups are the POSIX side")
    def test_stop_ends_the_runners_too(self):
        from core.ai import ollama_local as ol
        # A stand-in serve: starts a "runner", and on SIGTERM leaves without stopping it
        script = ("import signal, subprocess, sys, time\n"
                  "child = subprocess.Popen(['sleep', '60'])\n"
                  "print(child.pid, flush=True)\n"
                  "signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))\n"
                  "time.sleep(60)\n")
        serve = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True,
                                 start_new_session=True)
        runner = int(serve.stdout.readline())
        old = ol._proc
        try:
            ol._proc = serve
            ol.stop()
            time.sleep(0.3)
            alive = os.path.exists(f"/proc/{runner}") and \
                "Z" not in Path(f"/proc/{runner}/stat").read_text().split(")")[1].split()[0]
            self.assertFalse(alive)                            # the runner went with it
        finally:
            ol._proc = old
            try:
                os.kill(runner, 9)
            except OSError:
                pass


class TestOllamaCommand(unittest.TestCase):
    """app\\ollama.bat → `--cli`: the folder's copy, our models and port (owner,
    2026-12-04: "ollama not recognised" — the USB copy isn't on PATH)."""

    def test_cli_runs_the_folder_copy_with_our_models(self):
        import os, stat, subprocess, tempfile
        from pathlib import Path
        from unittest import mock
        from core.ai import ollama_local as ol
        if os.name == "nt":
            self.skipTest("stand-in program is a shell script")
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "ollama"
            out = Path(d) / "out.txt"
            exe.write_text(f'#!/bin/sh\necho "$@|$OLLAMA_MODELS|$OLLAMA_HOST" > "{out}"\n')
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
            with mock.patch.object(ol, "find_ollama", return_value=str(exe)), \
                 mock.patch.object(ol, "MODELS_DIR", Path(d) / "models"):
                self.assertEqual(ol.run_cli(["--version"]), 0)      # no server needed
            args, models, host = out.read_text().strip().split("|")
            self.assertEqual(args, "--version")
            self.assertEqual(models, str(Path(d) / "models"))
            self.assertTrue(host.startswith("127.0.0.1:"))

    def test_a_bat_in_the_current_folder_never_counts_as_ollama(self):
        from unittest import mock
        from core.ai import ollama_local as ol
        with mock.patch.object(ol, "PROJECT_DIR", ol.Path("/nonexistent")), \
             mock.patch("shutil.which", return_value=r"C:\p\app\ollama.BAT"), \
             mock.patch.object(ol.Path, "is_file", return_value=False):
            self.assertIsNone(ol.find_ollama())


class TestGraphicsCardRoute(unittest.TestCase):
    """Owner, 2026-12-04 (USB on a new PC): Ollama found only the processor —
    Vulkan (Intel / many AMD cards) is off unless OLLAMA_VULKAN=1."""

    LOG_CPU = ('time=2026-12-04T21:28:18.897Z level=INFO source=types.go:60 msg="inference compute" id=cpu '
               'library=cpu compute="" name=cpu description=cpu libdirs=ollama driver="" pci_id="" type="" '
               'total="15.2 GiB" available="1.3 GiB"')
    LOG_VULKAN = ('time=2026-12-04T21:30:00.000Z level=INFO source=types.go:131 msg="inference compute" id=0 '
                  'library=Vulkan compute=0.0 name=Vulkan0 description="Intel(R) Iris(R) Xe Graphics" '
                  'libdirs=ollama,vulkan type=iGPU total="7.9 GiB"')

    def test_reads_what_ollama_found(self):
        from core.ai import ollama_local as ol
        self.assertEqual(ol.found_devices(self.LOG_CPU), [{"library": "cpu", "name": "cpu"}])
        self.assertFalse(ol.uses_card(ol.found_devices(self.LOG_CPU)))
        found = ol.found_devices(self.LOG_CPU + "\n" + self.LOG_VULKAN)
        self.assertTrue(ol.uses_card(found))
        self.assertEqual(found[1]["name"], "Intel(R) Iris(R) Xe Graphics")

    def test_never_vulkan_on_an_nvidia_card(self):
        # Owner, 2026-12-08: "it crashed my laptops graphics card" (RTX 5070 Laptop)
        import os, stat, sys, tempfile, textwrap
        from pathlib import Path
        from unittest import mock
        from core.ai import ollama_local as ol
        if os.name == "nt":
            self.skipTest("stand-in program is a script")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            exe = d / "ollama"
            exe.write_text(textwrap.dedent(f"""\
                #!{sys.executable}
                import os, time
                print("VULKAN=" + os.environ.get("OLLAMA_VULKAN", ""), flush=True)
                print({self.LOG_CPU!r}, flush=True)
                time.sleep(30)
            """))
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
            state = d / "gpu.json"
            # An earlier version remembered "vulkan" for this PC
            state.write_text('{"%s": {"how": "vulkan", "checked": "2026-12-04"}}' % ol._machine())
            with mock.patch.multiple(ol, SERVE_LOG=d / "serve.log", GPU_STATE=state, _proc=None,
                                     _vulkan=False, has_local_models=mock.DEFAULT, clear_stale=mock.DEFAULT,
                                     clear_orphans=mock.DEFAULT, _pick_port=mock.DEFAULT,
                                     answering=mock.DEFAULT, find_ollama=mock.DEFAULT,
                                     has_nvidia=mock.DEFAULT) as m:
                m["has_local_models"].return_value = True
                m["_pick_port"].return_value = 11435
                m["answering"].return_value = False
                m["find_ollama"].return_value = str(exe)
                m["has_nvidia"].return_value = True
                self.assertTrue(ol.start())
                self.assertFalse(ol._vulkan)
                for _ in range(40):
                    if "VULKAN=" in (d / "serve.log").read_text():
                        break
                    import time
                    time.sleep(0.05)
                self.assertIn("VULKAN=\n", (d / "serve.log").read_text())    # not switched on
                ol.stop()
                # First check on an NVIDIA PC that finds only the processor: stays there
                state.write_text("{}")
                ol._vulkan = False
                with mock.patch.object(ol, "_launch", wraps=ol._launch) as launch:
                    self.assertTrue(ol.start())
                    self.assertEqual(launch.call_count, 1)                    # no Vulkan restart
                self.assertEqual(ol.gpu_choice()["how"], "cpu")
                self.assertIn("NVIDIA", ol.gpu_choice()["found"])
                ol.stop()

    def test_silent_ollama_is_not_waited_for_every_start(self):
        import os, stat, sys, tempfile
        from pathlib import Path
        from unittest import mock
        from core.ai import ollama_local as ol
        if os.name == "nt":
            self.skipTest("stand-in program is a script")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            exe = d / "ollama"
            exe.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")   # says nothing
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
            with mock.patch.multiple(ol, SERVE_LOG=d / "serve.log", GPU_STATE=d / "gpu.json",
                                     DISCOVERY_WAIT=1, _proc=None, _vulkan=False,
                                     has_local_models=mock.DEFAULT, clear_stale=mock.DEFAULT,
                                     clear_orphans=mock.DEFAULT, _pick_port=mock.DEFAULT,
                                     answering=mock.DEFAULT, find_ollama=mock.DEFAULT) as m:
                m["has_local_models"].return_value = True
                m["_pick_port"].return_value = 11435
                m["answering"].return_value = False
                m["find_ollama"].return_value = str(exe)
                self.assertTrue(ol.start())
                self.assertEqual(ol.gpu_choice()["how"], "unknown")
                self.assertFalse(ol._vulkan)
                ol.stop()
                self.assertFalse(ol.needs_check(ol.gpu_choice()))

    def test_when_to_check_again(self):
        from core.ai import ollama_local as ol
        self.assertTrue(ol.needs_check({}))
        self.assertFalse(ol.needs_check({"how": "vulkan", "checked": "2026-01-01"}, today="2026-12-04"))
        self.assertFalse(ol.needs_check({"how": "cpu", "checked": "2026-12-01"}, today="2026-12-04"))
        self.assertTrue(ol.needs_check({"how": "cpu", "checked": "2026-11-20"}, today="2026-12-04"))

    def test_processor_only_starts_again_with_vulkan_and_remembers(self):
        import os, stat, sys, tempfile, textwrap
        from pathlib import Path
        from unittest import mock
        from core.ai import ollama_local as ol
        if os.name == "nt":
            self.skipTest("stand-in program is a script")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            exe = d / "ollama"
            # Stand-in `ollama serve`: reports a card only when Vulkan is switched on
            exe.write_text(textwrap.dedent(f"""\
                #!{sys.executable}
                import os, sys, time
                print({self.LOG_VULKAN!r} if os.environ.get("OLLAMA_VULKAN") == "1" else {self.LOG_CPU!r}, flush=True)
                time.sleep(30)
            """))
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
            patches = [mock.patch.object(ol, "SERVE_LOG", d / "serve.log"),
                       mock.patch.object(ol, "GPU_STATE", d / "gpu.json"),
                       mock.patch.object(ol, "has_local_models", return_value=True),
                       mock.patch.object(ol, "clear_stale", return_value=None),
                       mock.patch.object(ol, "clear_orphans", return_value=[]),
                       mock.patch.object(ol, "_pick_port", return_value=11435),
                       mock.patch.object(ol, "answering", return_value=False),
                       mock.patch.object(ol, "find_ollama", return_value=str(exe)),
                       mock.patch.object(ol, "_proc", None), mock.patch.object(ol, "_vulkan", False),
                       mock.patch.dict(os.environ, {}, clear=False)]
            patches.append(mock.patch.object(ol, "has_nvidia", return_value=False))
            for p in patches:
                p.start()
            os.environ.pop("OLLAMA_VULKAN", None)
            try:
                self.assertTrue(ol.start())
                self.assertTrue(ol._vulkan)                           # second start had Vulkan on
                self.assertIn("Vulkan", (d / "serve.log").read_text())
                choice = ol.gpu_choice()
                self.assertEqual(choice["how"], "vulkan")
                self.assertIn("Iris", choice["found"])
                ol.stop()
                # Next time on this PC: straight in with Vulkan, no second start
                ol._vulkan = False
                with mock.patch.object(ol, "_launch", wraps=ol._launch) as launch:
                    self.assertTrue(ol.start())
                    self.assertEqual(launch.call_count, 1)
                self.assertTrue(ol._vulkan)
                ol.stop()
            finally:
                for p in reversed(patches):
                    p.stop()


class TestWaitForOurOwn(unittest.TestCase):
    """Owner, 2026-12-04: a busy USB PC switched to the installed Ollama on 11434
    ("isn't reading them") while Prometheus's own was still loading the model."""

    def test_busy_own_server_is_waited_for_not_swapped(self):
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        import requests
        llm = LLMEngine(Config())
        asked = []

        def fake_get(url, timeout=0):
            asked.append((url, timeout))
            raise requests.exceptions.Timeout()

        with mock.patch.object(ol, "active_url", return_value="http://127.0.0.1:11435"), \
             mock.patch.object(ol, "own_running", return_value=True), \
             mock.patch("core.ai.llm.requests.get", side_effect=fake_get):
            self.assertFalse(llm.is_available())
        self.assertEqual([u for u, _ in asked], ["http://127.0.0.1:11435/api/tags"])   # never 11434
        self.assertEqual(asked[0][1], 10)
        self.assertIn("Prometheus's own Ollama is busy", llm.last_error)

    def test_stopped_own_server_says_why(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = Path(tmp.name) / "serve.log"
        log.write_text('time=… level=INFO msg="Listening"\nError: listen tcp 127.0.0.1:11435: bind: '
                       'Only one usage of each socket address is normally permitted.\n')
        dead = mock.Mock()
        dead.poll.return_value = 1
        with mock.patch.object(ol, "_proc", dead), mock.patch.object(ol, "SERVE_LOG", log):
            why = ol.own_problem()
        self.assertIn("stopped (exit code 1)", why)
        self.assertIn("bind", why)
