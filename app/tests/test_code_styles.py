"""
Coding styles (owner, 2026-12-09: "write code in certain different style types, well
known ones like c style procedural"): each style's rules + example, asked for in a
message, checked from the code, one retry when the code slips.
"""
import unittest

from core import code_styles as cs


class TestStyles(unittest.TestCase):
    def test_each_example_follows_its_own_style(self):
        for key, style in cs.STYLES.items():
            if style.example:
                self.assertEqual(cs.check(style.example, key), [], key)

    def test_the_checks_tell_them_apart(self):
        oop = cs.STYLES["object_oriented"].example
        self.assertTrue(cs.check(oop, "procedural"))                       # a class
        self.assertTrue(cs.check(cs.STYLES["procedural"].example, "functional"))   # += in a loop
        self.assertTrue(cs.check(cs.STYLES["procedural"].example, "object_oriented"))
        self.assertTrue(cs.check("def f(n):\n    return f(n - 1) if n else 0\n", "defensive"))
        self.assertTrue(cs.check("for i in range(len(xs)):\n    print(xs[i])\n", "pythonic"))
        self.assertTrue(cs.check("x = 1\ny = 2\nz = 3\nprint(x + y + z)\n", "literate"))
        self.assertEqual(cs.check("not python (", "functional"), [])      # the sandbox reports syntax itself

    def test_a_flat_script_shows_no_style(self):
        # qwen3:4b wrote the same five-line script for "functional" and "defensive"
        flat = "water = 40\nper_day = 7.5\nprint(water / per_day)\n"
        for key in ("procedural", "functional", "defensive", "data_oriented"):
            self.assertTrue(cs.check(flat, key), key)
        self.assertEqual(cs.check(flat, "pythonic"), [])          # nothing un-Pythonic in it

    def test_asked_in_the_message(self):
        self.assertEqual(cs.from_message("can you do it functional style"), "functional")
        self.assertEqual(cs.from_message("write it with classes please"), "object_oriented")
        self.assertEqual(cs.from_message("make it pythonic"), "pythonic")
        self.assertEqual(cs.from_message("NASA power of 10 rules"), "defensive")
        self.assertEqual(cs.from_message("explain every step of it"), "literate")
        self.assertEqual(cs.from_message("C-style please"), "procedural")
        self.assertIsNone(cs.from_message("is my radio still functional after the rain"))
        self.assertIsNone(cs.from_message("calculate the water for 3 people"))

    def test_the_prompt_has_rules_and_example(self):
        from core import sandbox
        text = sandbox.code_system("functional")
        self.assertIn("Functional", text)
        self.assertIn("no while loops", text)
        self.assertIn("def present(readings)", text)
        self.assertIn("C-style procedural", sandbox.code_system(None))


class TestWriterRetries(unittest.TestCase):
    def test_one_rewrite_when_the_style_slips(self):
        from core.app.config import Config
        from ui.workers import CodeWriter
        replies = ["REASONING: sums\n```python\ntotal = 0\nfor x in [1, 2]:\n    total += x\nprint(total)\n```",
                   "REASONING: sums\n```python\ndef add(xs):\n    return sum(xs)\n\nprint(add([1, 2]))\n```"]
        seen = []

        class FakeLLM:
            config = Config()

            def complete(self, system, prompt, **kw):
                seen.append((system, prompt))
                return replies[len(seen) - 1]
        FakeLLM.config.code_style = "procedural"
        w = CodeWriter(FakeLLM(), "add 1 and 2, functional style please")
        got = []
        w.written.connect(lambda why, code: got.append(code))
        w.run()
        self.assertEqual(w.style_used, "functional")            # the message's ask wins for this answer
        self.assertTrue(w.style_asked)
        self.assertEqual(len(seen), 2)                           # += broke it → one rewrite
        self.assertIn("isn't in the Functional style", seen[1][1])
        self.assertEqual(got, ["def add(xs):\n    return sum(xs)\n\nprint(add([1, 2]))"])
        self.assertEqual(w.style_problems, [])


if __name__ == "__main__":
    unittest.main()
