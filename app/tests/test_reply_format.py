"""
Code in replies (owner, 2026-12-10, "big error here"): a snake script without ```
marks, cut off half way; "continue" drew each "# comment" as a giant heading.
"""
import unittest

from core.ai import reply_format as rf

SNAKE = """Here's a simple Python script to make a very basic snake game:
import random
import os

# Set up the game grid
WIDTH = 10
GRID = [[' ' for _ in range(WIDTH)] for _ in range(10)]

# Game loop
while True:
    # Clear screen and redraw grid
    os.system('cls' if os.name == 'nt' else 'clear')

# Check if food eaten
if new_head == FOOD"""


class TestReplyFormat(unittest.TestCase):
    def test_unfenced_code_is_fenced_and_comments_stay_comments(self):
        shown = rf.for_display(SNAKE)
        self.assertTrue(shown.startswith("Here's a simple"))
        self.assertIn("```python\nimport random", shown)
        self.assertIn("# Check if food eaten\nif new_head == FOOD\n```", shown)
        self.assertNotIn("**Check", shown)               # not turned into a heading
        self.assertEqual(shown.count("```"), 2)

    def test_headings_outside_code_are_bold_not_huge(self):
        self.assertEqual(rf.for_display("# Water\nBoil it.\n## Then\nCool it."),
                         "**Water**\nBoil it.\n**Then**\nCool it.")
        fenced = "```python\n# a comment\nx = 1\n```"
        self.assertEqual(rf.for_display(fenced), fenced)

    def test_ordinary_replies_untouched(self):
        for text in ("If you boil it, it is safe.\nFor example: wait 30 minutes.",
                     "1. Fill the pot.\n2. Boil it for one minute.",
                     "Mix 1 part lime to 3 parts sand."):
            self.assertEqual(rf.for_display(text), text)

    def test_stopped_inside_a_program(self):
        self.assertTrue(rf.ends_in_code(SNAKE))
        self.assertTrue(rf.ends_in_code("Here:\n```python\nx = 1\ny = 2"))
        self.assertFalse(rf.ends_in_code("Here:\n```python\nx = 1\n```\nRun it with python."))
        self.assertFalse(rf.ends_in_code("Boil it for a minute. Then let it cool."))

    def test_go_on_continues_the_program(self):
        from core.answers.pipeline import continue_note
        note = continue_note(SNAKE)
        self.assertIn("REST of the program", note)
        self.assertIn("if new_head == FOOD", note)
        self.assertIn("```python", note)
        self.assertIn("CONTINUE your last reply", continue_note("1. Boil it.\n2. Let it cool down for an hour."))

    def test_asks_for_code_gets_room(self):
        self.assertTrue(rf.writes_code("Make a script to to make a very simple snake game"))
        self.assertTrue(rf.writes_code("write a function in python that sorts names"))
        self.assertFalse(rf.writes_code("how do I make soap from fat"))
        from core.app.config import Config
        from core.ai.llm import LLMEngine, CODE_TOKENS
        self.assertEqual(LLMEngine(Config()).reply_tokens("code"), CODE_TOKENS)


if __name__ == "__main__":
    unittest.main()
