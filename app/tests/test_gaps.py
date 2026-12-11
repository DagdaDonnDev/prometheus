"""
Gaps in the library (owner, 2026-12-10: "do 1"): questions it couldn't answer
are kept, read up on when online (Study, with a stand-in wiki here), and checked
against the new notes; the pipeline marks them, the window records them.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from core.library import gaps, study
from tests.test_study import fake_fetch, fake_model


class Found:
    """A stand-in for the librarian's Facts."""
    def __init__(self, found, cited=(1,), failed=False):
        self.found, self._cited, self.failed = found, set(cited), failed

    def cited(self):
        return self._cited


class TestGapList(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.g = gaps.Gaps(self.d / "gaps.json")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_topic_from_the_question(self):
        self.assertEqual(gaps.topic_for("How do I make charcoal from wood?"), "make charcoal from wood")
        self.assertEqual(gaps.topic_for("ok so tell me about the battle of Clontarf"), "battle of Clontarf")
        self.assertEqual(gaps.topic_for("who was Brian Boru"), "Brian Boru")

    def test_same_subject_counts_up(self):
        self.g.add("how do I make charcoal", "survival", "nothing")
        self.g.add("How do I make charcoal?", "build", "nothing")
        self.assertEqual(len(self.g.all()), 1)
        self.assertEqual(self.g.all()[0].asked, 2)
        self.assertIsNone(self.g.add("tell me something", "prometheus", "nothing"))   # nothing to study
        self.assertIsNone(self.g.add("charcoal", "survival", "made up reason"))

    def test_tries_then_gives_up(self):
        self.g.add("how do I make charcoal", "survival", "nothing")
        for day in ("2026-12-01", "2026-12-02"):
            self.g.finished("make charcoal", False, [], today=day)
            self.assertEqual(self.g.open()[0].status, "open")
        self.assertEqual(self.g.due(today="2026-12-02"), [])          # once a day
        self.g.finished("make charcoal", False, [], today="2026-12-03")
        self.assertEqual(self.g.open(), [])
        self.assertEqual(self.g.all()[0].status, "not online")


class TestFill(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        study.PAUSE = 0
        self.g = gaps.Gaps(self.d / "gaps.json")
        self.calls = []
        self.args = {"fetch": fake_fetch(self.calls), "shelf": self.d / "study", "state_path": self.d / "state.json",
                     "run_code": lambda l, c: "", "suggested": False}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_reads_up_and_checks_the_notes_answer_it(self):
        self.g.add("how do pointers work in C", "coding", "nothing")
        asked = []

        def extract(question, passages):
            asked.append((question, [label for label, _ in passages]))
            return Found(True)
        out = gaps.fill(fake_model, extract, self.g, study_args=self.args)
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].answered)
        self.assertGreater(out[0].read, 0)
        self.assertEqual(asked[0][0], "how do pointers work in C")      # the question itself, re-asked
        self.assertTrue(asked[0][1])                                     # over the new notes
        g = self.g.all()[0]
        self.assertEqual(g.status, "filled")
        self.assertTrue(g.notes)
        self.assertEqual(self.g.open(), [])

    def test_not_answered_stays_open(self):
        self.g.add("how do pointers work in C", "coding", "nothing")
        out = gaps.fill(fake_model, lambda q, p: Found(False), self.g, study_args=self.args)
        self.assertFalse(out[0].answered)
        g = self.g.all()[0]
        self.assertEqual((g.status, g.tries), ("open", 1))
        self.assertEqual(self.g.due(), [])                               # tried today

    def test_nothing_on_the_subject_is_not_an_answer(self):
        # The wiki has nothing about tanning: notes about pointers don't answer it
        self.g.add("how do I tan a deer hide", "survival", "nothing")
        out = gaps.fill(fake_model, None, self.g, study_args=self.args)
        self.assertFalse(out[0].answered)

    def test_stopped_is_not_a_try(self):
        self.g.add("how do pointers work in C", "coding", "nothing")
        out = gaps.fill(fake_model, None, self.g, stopped=lambda: True, study_args=self.args)
        self.assertEqual(out, [])
        self.assertEqual(self.g.all()[0].tries, 0)


class TestPipelineMarksGaps(unittest.TestCase):
    """The knowledge path says when nothing in the library was on the subject."""

    def test_nothing_on_the_subject(self):
        from core.app.config import Config
        from core.ai.llm import LLMEngine
        from core.answers.pipeline import QueryPipeline
        from core.library.rag import KnowledgeBase
        from core.you.memory import Memory
        from core.you.tabs import TabManager
        pipe = QueryPipeline(Memory(), KnowledgeBase(), LLMEngine(Config()))
        tab = TabManager().get_tab("survival")
        q = "how do I make a zorbleflux"
        prepared = pipe.prepare_knowledge(tab, q, pipe.route(q, "survival"))
        self.assertEqual(prepared.gap, "nothing")
        self.assertIn("zorbleflux", prepared.gap_topic)
        q = "how do i purify water"
        prepared = pipe.prepare_knowledge(tab, q, pipe.route(q, "survival"))
        self.assertEqual(prepared.gap, "")

if __name__ == "__main__":
    unittest.main()
