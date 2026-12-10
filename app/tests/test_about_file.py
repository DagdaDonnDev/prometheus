"""About you, filled in from a file you already have (core/you/about_file)."""

import tempfile
import unittest
from pathlib import Path

from core.you import about_file

NOTE = """---
name: Sam Byrne
location: Tuam, Co. Galway
interests: [hiking, radio, sourdough]
---
# About me

- Job: electronics technician
- Skills: soldering, first aid

I live with my sister Kate and our dog Max. I can't stand horror films.
"""


class _Mem:
    def __init__(self):
        self.data = {"user": {"name": None, "likes": ["hiking"]}}
        self.saved = 0

    def save(self):
        self.saved += 1


class TestAboutFile(unittest.TestCase):
    def test_properties_and_lines(self):
        got = {(p.field, p.value) for p in about_file.proposals(NOTE)}
        self.assertIn(("name", "Sam Byrne"), got)
        self.assertIn(("location_estimate", "Tuam, Co. Galway"), got)
        self.assertIn(("likes", "sourdough"), got)
        self.assertIn(("work", "electronics technician"), got)
        self.assertIn(("known_skills", "first aid"), got)

    def test_the_model_reads_the_sentences_but_only_what_they_say(self):
        def model(system, text):
            return "person: Kate (sister)\nperson: Max (dog)\ndislike: horror films\nwork: astronaut"
        got = {(p.field, p.value, p.how) for p in about_file.proposals(NOTE, model)}
        self.assertIn(("mentioned_people", "Kate (sister)", "model"), got)
        self.assertIn(("dislikes", "horror films", "model"), got)
        self.assertNotIn("astronaut", " ".join(v for _, v, _ in got))        # not in the file

    def test_apply_only_what_was_ticked(self):
        mem = _Mem()
        found = about_file.proposals(NOTE)
        n = about_file.apply(mem, [p for p in found if p.field in ("name", "likes")])
        self.assertEqual(mem.data["user"]["name"], "Sam Byrne")
        self.assertEqual(mem.data["user"]["likes"], ["hiking", "radio", "sourdough"])   # hiking not twice
        self.assertEqual(n, 3)
        self.assertNotIn("work", mem.data["user"])

    def test_found_in_the_vault(self):
        with tempfile.TemporaryDirectory() as d:
            v = Path(d)
            (v / "People").mkdir()
            (v / "Prometheus").mkdir()
            (v / "About me.md").write_text(NOTE, encoding="utf-8")
            (v / "Prometheus" / "Me.md").write_text("ours", encoding="utf-8")      # the app's own: not this
            (v / "People" / "Kate.md").write_text("Kate", encoding="utf-8")
            self.assertEqual([p.name for p in about_file.find_in_vault(v)], ["About me.md"])


if __name__ == "__main__":
    unittest.main()
