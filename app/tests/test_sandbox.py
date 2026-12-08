"""
The sandboxed code interpreter (owner's spec, 2026-12-04): every failure mode the
spec names, the ways code tries to get out, and the by-request trigger.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from core import sandbox as sb


class TestRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp())
        cls.csv = cls.base / "soil.csv"
        cls.csv.write_text("field,ph\nnorth,6.5\nsouth,5.2\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def run_code(self, code, how=None, **kw):
        return sb.run(code, how=how, folder=self.base / "box", keep_dir=self.base / "kept", **kw)

    def test_maths_prints_and_folder_is_emptied(self):
        r = self.run_code("I = 50/12\nR = 2*15*0.0175/2.5\nprint(f'{I*R:.2f} V')")
        self.assertTrue(r.ok, r.error)
        self.assertEqual(r.output.strip(), "0.88 V")
        self.assertEqual(list((self.base / "box").iterdir()), [])           # wiped after

    def test_spec_failure_modes(self):
        self.assertEqual(self.run_code("while True: pass", time_limit=1.5).kind, "timeout")
        self.assertEqual(self.run_code("x = bytearray(900 * 2**20)").kind, "memory")
        self.assertEqual(self.run_code("import socket").kind, "network")
        r = self.run_code("import os\nos.system('echo hi')")
        self.assertEqual(r.kind, "blocked")
        self.assertIn("'os' isn't available", r.error)
        r = self.run_code("print(1/0)")
        self.assertEqual(r.kind, "error")
        self.assertIn("ZeroDivisionError", r.error)

    def test_ways_out_are_shut(self):
        tricks = {
            "subclasses → os.system": "w=[c for c in ().__class__.__base__.__subclasses__() "
                                      "if c.__name__=='_wrap_close'][0]\nw.__init__.__globals__['system']('echo x')",
            "read outside": "print(open('/etc/hostname').read())",
            "write outside": "open('../escape.txt','w').write('x')",
            "write its own runner": "open('sandbox_runner.py','w').write('x')",
            "eval": "eval('1')",
            "relative import": "from . import x",
        }
        for name, code in tricks.items():
            with self.subTest(name):
                self.assertFalse(self.run_code(code).ok)
        self.assertFalse((self.base / "escape.txt").exists())

    def test_without_a_network_namespace_the_audit_hook_still_stops_it(self):
        # (what Windows gets: no unshare)
        r = self.run_code("import json\nprint(json.dumps([1]))", how="process")
        self.assertTrue(r.ok)
        try:
            import pandas  # noqa: F401
        except ImportError:
            return
        r = self.run_code("import pandas as pd\npd.read_csv('http://example.com/x.csv')", how="process")
        self.assertEqual(r.kind, "network")

    def test_input_file_in_output_file_back(self):
        try:
            import pandas  # noqa: F401
            code = ("import pandas as pd\nd = pd.read_csv('input.csv')\nprint(d[d.ph > 6].field.tolist())\n"
                    "d.to_csv('output.csv', index=False)")
        except ImportError:
            code = ("import csv\nrows = list(csv.DictReader(open('input.csv')))\n"
                    "print([r['field'] for r in rows if float(r['ph']) > 6])\n"
                    "open('output.csv', 'w').write('done')")
        r = self.run_code(code, inputs={"input.csv": str(self.csv)})
        self.assertTrue(r.ok, r.error)
        self.assertIn("north", r.output)
        self.assertTrue(Path(r.files["output.csv"]).is_file())                # kept for them


class TestTalking(unittest.TestCase):
    def test_reply_parsed(self):
        why, code = sb.parse_reply("REASONING: adds them.\n```python\nprint(1+1)\n```\nDone.")
        self.assertEqual((why, code), ("adds them.", "print(1+1)"))
        self.assertEqual(sb.parse_reply("I think it's 2.")[1], "")              # no program → ""
        self.assertEqual(sb.parse_reply("x = 2\nprint(x)")[1], "x = 2\nprint(x)")   # no fence

    def test_only_when_asked(self):
        for text in ("calculate the voltage drop over 15 m", "write a script to sort these",
                     "parse my water_log.csv", "simulate the battery over a week"):
            self.assertTrue(sb.wants_code(text), text)
        for text in ("how do I purify water?", "we're 2-3 people", "what's the story of it?",
                     "make soap step by step"):
            self.assertFalse(sb.wants_code(text), text)

    def test_named_file_found(self):
        root = Path(tempfile.mkdtemp())
        (root / "docs").mkdir()
        (root / "docs" / "water_log.csv").write_text("day,litres\n1,12\n")
        path, head = sb.find_input("analyse water_log.csv please", roots=[root])
        self.assertEqual(path.name, "water_log.csv")
        self.assertIn("day,litres", head)
        self.assertEqual(sb.find_input("no file here", roots=[root]), (None, ""))
        shutil.rmtree(root)

    def test_container_commands(self):
        docker = sb.command(Path("/w"), "docker")
        for part in ("--network", "none", "--memory=512m", "--pids-limit", "64"):
            self.assertIn(part, docker)
        self.assertIn("--net=none", sb.command(Path("/w"), "firejail"))
        self.assertEqual(sb.command(Path("/w"), "process, no network")[:2], ["unshare", "-rn"])


if __name__ == "__main__":
    unittest.main()


class TestRetracing(unittest.TestCase):
    """Owner, 2026-12-08: "retrace its steps easier" — the program and its output
    go back to the model with the reply in later turns."""

    def test_reply_carries_its_program_to_the_model(self):
        from core.ai.context_manager import ContextManager
        from core.app.config import Config
        from core.you.tabs import Tab
        record = {"reasoning": "drop", "code": "I = 50/12\nprint(I)", "output": "4.1666"}
        tab = Tab(id="electronics", name="Electronics", icon="zap", domains=["electronics"], system_prompt="")
        tab.history = [{"role": "user", "content": "calculate the current"},
                       {"role": "assistant", "content": "About 4.2 A.", "code": record},
                       {"role": "user", "content": "now for 24 V"}]
        llm = type("L", (), {"config": Config(), "context_for": lambda self, m: 4096})()
        sent = ContextManager(llm).messages_for(tab)
        reply = [m for m in sent if m["role"] == "assistant"][0]["content"]
        self.assertIn("About 4.2 A.", reply)
        self.assertIn("I = 50/12", reply)
        self.assertIn("It printed: 4.1666", reply)
        self.assertEqual(tab.history[1]["content"], "About 4.2 A.")          # saved chat unchanged
        self.assertEqual(sb.last_program(tab.history)["code"], record["code"])
        self.assertEqual(sb.code_note({}), "")
