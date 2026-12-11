"""
The thinking guide (owner, 2026-12-10): one template for many AIs, merged by what
most of them agree on, and the right part of it given with each kind of question.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from tools import merge_guides as mg
from core.answers import methods

A = """## Working out a number
In short: Write the units down, do one step at a time, then check the size.
1. Write every number with its unit before using it.
2. Do the arithmetic one step per line.
3. Always draw a little picture of the problem.

## Finding what's wrong
In short: Check the simple things first.
1. Check power and connections first.
"""
B = """# My guide
## 2. Working out numbers
**In short:** Put units on every number and go step by step.
- Put the unit next to every number before you use it.
- Show each arithmetic step on its own line.
- Compare the result with something familiar.

## Finding whats wrong
In short — Start with the easy checks.
1. Check the power and the connections before anything else.
"""
C = """## Working out a number
In short: Units on everything; one step at a time.
1. Write each number together with its unit.
2. Compare the answer with something you know, like a bucket.
"""


class TestMerge(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_reads_answers_written_differently(self):
        b = mg.read_answer(B)
        self.assertEqual(set(b), {"Working out a number", "Finding what's wrong"})
        self.assertEqual(len(b["Working out a number"]["rules"]), 3)
        self.assertTrue(b["Finding what's wrong"]["short"].startswith("Start with"))

    def test_keeps_what_most_agree_on(self):
        merged = mg.merge({"a": mg.read_answer(A), "b": mg.read_answer(B), "c": mg.read_answer(C)})
        rules = [r for r, _, _ in merged["Working out a number"]["rules"]]
        agreed = {r: a for r, a, _ in merged["Working out a number"]["rules"]}
        self.assertEqual(len(rules), 4, rules)                    # units, steps, compare + one to fill
        self.assertTrue(any("unit" in r for r in rules))
        self.assertEqual(max(agreed.values()), 3)                  # the units rule: all three
        self.assertEqual(rules[-1], "Always draw a little picture of the problem.")   # only one said it: last
        self.assertEqual(agreed[rules[-1]], 1)
        self.assertEqual(merged["Working out a number"]["rules"][0][1], 3)   # most agreed first
        text = mg.write(merged, ["a", "b", "c"], self.d / "guide.md")
        self.assertIn("## Working out a number\nIn short:", text)
        self.assertIn("<!-- 3/3 -->", text)

    def test_the_first_answer_is_complete(self):
        ours = mg.read_answer((mg.ANSWERS.parent / "drafts" / "claude_code_first_answer.md").read_text(encoding="utf-8"))
        self.assertEqual(set(ours), set(mg.HEADINGS))
        for h, a in ours.items():
            self.assertTrue(a["short"], h)
            self.assertTrue(4 <= len(a["rules"]) <= 8, h)
            self.assertTrue(all(len(r.split()) <= 25 for r in a["rules"]), h)


class TestOwnersFile(unittest.TestCase):
    def test_one_file_with_several_answers_in_different_formats(self):
        text = '''AI GUIDANCE

Gemini
{

Working out a number

In short: Do math one step at a time.

    Write the units next to every number before calculating.

    Convert all measurements to the same unit first.

}

GROK

{
Working out a numberIn short: Write every unit first.
Write the units of every number before any math starts.
Put each calculation step on its own new line.
}
'''
        parts = mg.split_answers(text)
        self.assertEqual(sorted(parts), ["gemini", "grok"])
        g = mg.read_answer(parts["grok"])["Working out a number"]
        self.assertEqual(g["short"], "Write every unit first.")
        self.assertEqual(len(g["rules"]), 2)
        self.assertEqual(len(mg.read_answer(parts["gemini"])["Working out a number"]["rules"]), 2)

    def test_the_owners_answers_all_read(self):
        answers = mg.read_all()
        self.assertGreaterEqual(len(answers), 5)
        for name, a in answers.items():
            self.assertEqual(set(a), set(mg.HEADINGS), name)
        merged = mg.merge(answers)
        self.assertTrue(all(len(merged[h]["rules"]) >= 4 for h in mg.HEADINGS))


class TestMethods(unittest.TestCase):
    def test_the_right_method_for_the_question(self):
        cases = {"we have 40 litres of water and 3 people, how many days will it last?": "Working out a number",
                 "my solar panel won't charge the battery": "Finding what's wrong",
                 "should we stay put or walk out to find help?": "Making a decision",
                 "I heard pine needle tea has vitamin C, is it true?": "Weighing sources",
                 "why does salt preserve meat": "Explaining clearly",
                 "how do I purify water": "", "hey how are you": "", "tell me about halo": ""}
        for q, want in cases.items():
            self.assertEqual(methods.shape(q), want, q)
        self.assertEqual(methods.shape("he is not breathing, why won't he wake", "emergency"), "")
        self.assertEqual(methods.shape("make a snake game", "code"), "Writing code")

    def test_note_is_short_and_from_the_guide(self):
        note = methods.method_note("my solar panel won't charge the battery")
        self.assertIn("finding what's wrong", note)
        self.assertLessEqual(len(note.split()), 110)
        self.assertNotIn("<!--", note)

    def test_goes_with_the_question(self):
        from core.app.config import Config
        from core.ai.llm import LLMEngine
        from core.answers.pipeline import QueryPipeline
        from core.library.rag import KnowledgeBase
        from core.you.memory import Memory
        from core.you.tabs import TabManager
        pipe = QueryPipeline(Memory(), KnowledgeBase(), LLMEngine(Config()))
        tabs = TabManager()
        q = "my solar panel won't charge the battery"
        out = pipe.prepare_knowledge(tabs.get_tab("electronics"), q, pipe.route(q, "electronics"))
        self.assertIn("Think it through this way", out.full_prompt)
        q = "should we stay put or walk out to find help?"
        out = pipe.prepare_knowledge(tabs.get_tab("prometheus"), q, pipe.route(q, "prometheus"))
        self.assertIn("making a decision", out.full_prompt)
        q = "what are the signs of shock"
        out = pipe.prepare_knowledge(tabs.get_tab("medical"), q, pipe.route(q, "medical"))
        self.assertNotIn("Think it through this way", out.full_prompt)


if __name__ == "__main__":
    unittest.main()
