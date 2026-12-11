"""tools/bench.py — the real-model question run (tested here with stand-in models)."""

import os
import unittest
from pathlib import Path
from unittest import mock


class TestBench(unittest.TestCase):
    def test_checks(self):
        from tools import bench
        ok = {"reply": "Boil it for a full minute.", "pictures": []}
        self.assertEqual(bench.check(ok, ["boil"], [], False, "Prometheus", ""), [])
        bad = {"reply": "Source: fm_3-05.70 says [1] see https://example.com", "pictures": []}
        problems = bench.check(bad, ["boil"], [], True, "Prometheus", "")
        self.assertTrue(any("mentions none of" in p for p in problems))
        self.assertTrue(any('"Source:" line' in p for p in problems))
        # A step that happens to end in "source:" is fine
        step = {"reply": "3. Collect a clean rainwater source: soft water is best.", "pictures": []}
        self.assertEqual(bench.check(step, ["water"], [], False, "Prometheus", ""), [])
        self.assertTrue(any("no picture" in p for p in problems))
        name = {"reply": "I'm Confuscious, an offline companion.", "pictures": []}
        self.assertEqual(bench.check(name, ["{name}"], [], False, "Confuscious", ""), [])

    def test_go_on_that_goes_over_it_again(self):
        # Real-model bench: the second "go on" gave steps 3–5 again as 9–11
        from tools import bench
        before = ("3. Pour the soap into a mold lined with a damp cloth and cover it to keep it warm.\n"
                  "4. Test the soap with red cabbage juice: blue-green means it is mild and safe to use.\n")
        again = ("9. Pour the soap into a mold lined with a damp cloth and cover it to keep it warm.\n"
                 "10. Test the soap with red cabbage juice: blue-green means it is mild and safe to use.\n")
        self.assertTrue(bench.repeats_last(again, before))
        self.assertFalse(bench.repeats_last("11. Cut the soap into bars once it is firm and has cured.", before))

    def test_fresh_tabs_never_touch_your_chats(self):
        from tools import bench
        from core.you.tabs import DEFAULT_TABS
        tab = bench.fresh_tab("survival")
        tab.add_message("user", "hi")
        self.assertNotIn({"role": "user", "content": "hi"},
                         [m for t in DEFAULT_TABS if t.id == "survival" for m in t.history])
        self.assertTrue(bench.fresh_tab("entertainment").custom)

    def test_quick_run_writes_a_report(self):
        import core.ai.llm as L
        from core.ai import ollama_local
        from tools import bench

        def stream(self, messages, system_prompt, on_token, on_done, on_error, **k):
            on_token("Boil water for one minute.")
            on_done("Boil water for one minute.")
        before = set(Path("logs").glob("bench_*.md")) if Path("logs").exists() else set()
        with mock.patch.object(ollama_local, "start", lambda wait=0: False), \
                mock.patch.object(ollama_local, "stop", lambda: None), \
                mock.patch.multiple(L.LLMEngine, is_available=lambda self: True,
                                    missing_models=lambda self: [], warm_up=lambda self, *a, **k: True,
                                    complete=lambda self, *a, **k: "NOT FOUND", stream=stream), \
                mock.patch("builtins.print"):
            self.assertEqual(bench.main(["--quick"]), 0)
        new = set(Path("logs").glob("bench_*.md")) - before
        self.assertEqual(len(new), 1)
        report = new.pop()
        text = report.read_text(encoding="utf-8")
        self.addCleanup(lambda: [p.unlink() for p in set(Path("logs").glob("bench_*.md")) - before])
        self.addCleanup(lambda: report.with_suffix(".json").unlink(missing_ok=True))
        self.assertIn("replies passed", text)
        self.assertIn("how do I purify water", text)
        self.assertIn("By section:", text)
        self.assertIn("High-risk answers checked", text)
        self.assertTrue(report.with_suffix(".json").exists())          # what the next run compares with

    def test_risky_figures_not_in_the_sources(self):
        from tools import bench
        r = {"reply": "Add 2 drops of bleach per litre and wait 30 minutes. Boil it for 10 minutes.",
             "pictures": [], "high_risk": True,
             "passages": ["Add 2 drops of household bleach per litre of water and wait 30 minutes."]}
        problems = bench.check(r, ["bleach"], [], False, "P", "")
        self.assertEqual(len(problems), 1)
        self.assertIn("not in its sources", problems[0])
        self.assertIn("10 minutes", problems[0])
        self.assertEqual(len(r["unchecked"]), 1)

    def test_compared_with_the_last_run(self):
        from tools import bench
        then = {"rows": [{"case": "A", "tab": "s", "question": "q1", "problems": ["x"], "first_ms": 900},
                         {"case": "B", "tab": "s", "question": "q2", "problems": [], "first_ms": 700},
                         {"case": "C", "tab": "s", "question": "gone", "problems": [], "first_ms": 1}]}
        now = [{"case": "A", "tab": "s", "question": "q1", "problems": [], "first_ms": 500},
               {"case": "B", "tab": "s", "question": "q2", "problems": ["mentions none of: y"], "first_ms": 600},
               {"case": "D", "tab": "s", "question": "new", "problems": [], "first_ms": 1}]
        c = bench.compare(now, then)
        self.assertEqual((c["both"], c["passed_now"], c["passed_then"]), (2, 1, 1))
        self.assertEqual([r["question"] for r in c["better"]], ["q1"])
        self.assertEqual([r["question"] for r in c["worse"]], ["q2"])
        lines = "\n".join(bench.comparison_lines(c, "yesterday", "speaker x then"))
        self.assertIn("Fail now", lines)
        self.assertIn("q2 — mentions none of: y", lines)
        self.assertIn("Not the same setup: speaker x then", lines)

    def test_about_a_hundred_questions_from_every_section(self):
        from tools.bench_cases import CASES
        self.assertGreaterEqual(sum(len(c[3]) for c in CASES), 100)
        self.assertTrue({"survival", "medical", "chemistry", "build", "farming", "navigation", "electronics",
                         "coding", "prometheus"} <= {c[1] for c in CASES})
        quick = sum(len(c[3]) for c in CASES if c[2])
        self.assertTrue(15 <= quick <= 30, quick)


if __name__ == "__main__":
    unittest.main()
