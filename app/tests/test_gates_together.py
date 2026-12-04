"""
The answer checks working together, and the how-to steps routes — from a
review (2026-12-04): "four gates in sequence and no single test that exercises
all four together", and "on a how-to question where the heading match fails
but the line match succeeds, does the speaker get the line-matched steps or
the 'not found' message?"

Step 1: every combination of confidence × sufficiency × contradiction through
        QueryPipeline.decide — DIRECT only when all three are good
Step 2: the same through prepare_knowledge with real detection (a stand-in
        library: no Ollama, no Qt)
Step 3: how-to questions — heading / lines / mention, checked in the prompt
        and in trace.steps_from
"""

import unittest

from core.ai.llm import LLMEngine
from core.ai.librarian import NO_STEPS_LEAD, STEPS_LEAD, gives_steps, steps_part
from core.answers.confidence import ConfidenceScorer
from core.answers.decision_gate import DecisionGate, ResponseMode
from core.answers.intent_router import Intent
from core.answers.pipeline import QueryPipeline
from core.answers.sufficiency_gate import SourceSufficiencyGate, Sufficiency, SufficiencyResult
from core.answers.tracer import QueryTrace
from core.app.config import Config
from core.you.memory import Memory
from core.you.tabs import TabManager


class StubLibrary:
    """Hands the pipeline exactly these passages, scored as given."""

    def __init__(self, chunks, top):
        self.chunks, self.top = chunks, top
        self.scorer = ConfidenceScorer()
        self._last_raw_chunks = self._last_used_chunks = chunks
        self.prompt_passages = 3

    def search(self, query, routing_plan):
        return "\n\n".join(c["content"] for c in self.chunks), ""

    def get_last_scores(self):
        return {"has_sources": bool(self.chunks), "conflict": False, "top_score": self.top,
                "sources_found": len(self.chunks)}

    def word_weights(self, text):
        return {}

    def on_page(self, *a):
        return []


def passage(text, source, score, domain="survival"):
    return {"content": text, "source": source, "domain": domain, "confidence": {"score": score},
            "relevance": 0.9}


def run(chunks, top, question, tab_id="survival"):
    """prepare_knowledge on these passages → (trace, PreparedAnswer)."""
    config = Config()
    config.two_models = False
    pipe = QueryPipeline(Memory(), StubLibrary(chunks, top), LLMEngine(config))
    tab = TabManager().get_tab(tab_id)
    plan = pipe.route(question, tab_id, tab=tab)
    trace = QueryTrace(query_preview=question, tab_id=tab_id, timestamp=0)
    return trace, pipe.prepare_knowledge(tab, question, plan, trace=trace)


class TestEveryCombination(unittest.TestCase):
    """Step 1: the decision alone, all 32 combinations."""

    def decide(self, verdict, score, contradiction, query="how do I make stream water safe to drink",
               intent=Intent.PROCEDURE):
        pipe = QueryPipeline.__new__(QueryPipeline)          # decide() needs only the two gates
        pipe.gate, pipe.sufficiency = DecisionGate(), SourceSufficiencyGate()
        suff = SufficiencyResult(verdict, "", 0 if verdict == Sufficiency.NONE else 3, score, 3, False, False)
        return pipe.decide(query, "survival", score, suff, contradiction, intent).mode

    def test_direct_only_when_everything_is_good(self):
        for verdict in Sufficiency:
            for score in (30, 55, 70, 88):
                for contradiction in (False, True):
                    mode = self.decide(verdict, score, contradiction)
                    good = verdict == Sufficiency.SUFFICIENT and score >= 85 and not contradiction
                    with self.subTest(verdict=verdict.value, score=score, contradiction=contradiction):
                        self.assertEqual(mode == ResponseMode.DIRECT, good, mode)

    def test_all_three_bad_is_safe_mode(self):
        # The review's case: low confidence, contradicting, insufficient
        for verdict in (Sufficiency.WEAK, Sufficiency.NONE, Sufficiency.CONFLICTING):
            self.assertEqual(self.decide(verdict, 40, True), ResponseMode.SAFE_MODE)

    def test_good_sources_that_disagree_are_cautious(self):
        # Before 2026-12-04 this was DIRECT: the gate only heard about conflict
        # from a spread in scores, never from the contradiction check
        self.assertEqual(self.decide(Sufficiency.SUFFICIENT, 88, True), ResponseMode.CAUTIOUS)

    def test_emergency_is_never_downgraded(self):
        for verdict in Sufficiency:
            mode = self.decide(verdict, 30, True, query="someone is bleeding badly, emergency help",
                               intent=Intent.EMERGENCY)
            self.assertEqual(mode, ResponseMode.EMERGENCY, verdict)


BOIL = "To make stream water safe, boil it for one minute at a rolling boil before drinking."
DONT = "Do not boil stream water to make it safe; filter it through cloth and charcoal instead before drinking."
WATER_Q = "how do I make stream water safe to drink by boiling it"


class TestThroughThePipeline(unittest.TestCase):
    """Step 2: real detection, the mode, and what the speaker is told."""

    def test_low_contradicting_and_insufficient(self):
        trace, out = run([passage(BOIL, "a", 52), passage(DONT, "b", 55)], 55, WATER_Q)
        self.assertEqual(trace.sufficiency.verdict, "WEAK")
        self.assertTrue(trace.contradiction)                            # the detector saw it
        self.assertNotEqual(out.mode, ResponseMode.DIRECT)
        self.assertEqual(out.mode, ResponseMode.SAFE_MODE)

    def test_good_but_contradicting(self):
        chunks = [passage(BOIL, "a", 88), passage(DONT, "b", 86), passage(BOIL + " Let it cool.", "c", 87),
                  passage("Boil stream water before drinking it, always.", "d", 85)]
        trace, out = run(chunks, 88, WATER_Q)
        self.assertEqual(trace.sufficiency.verdict, "SUFFICIENT")
        self.assertTrue(trace.contradiction)
        self.assertEqual(out.mode, ResponseMode.CAUTIOUS)
        self.assertIn("disagree", out.full_prompt.lower())

    def test_good_and_agreeing_stays_direct(self):
        chunks = [passage(BOIL, "a", 88), passage(BOIL + " Let it cool.", "c", 87),
                  passage("Boil stream water before drinking it, always.", "d", 85)]
        trace, out = run(chunks, 88, WATER_Q)
        self.assertFalse(trace.contradiction)
        self.assertEqual(out.mode, ResponseMode.DIRECT)

    def test_detector_reads_do_not_as_the_opposite(self):
        # "Do not boil" contains "boil": it used to count as saying both
        from core.answers.contradiction import ContradictionDetector
        found, _ = ContradictionDetector().detect([passage(BOIL, "a", 88), passage(DONT, "b", 86)],
                                                  tab_id="survival", query=WATER_Q)
        self.assertTrue(found)


BOW_Q = "how do I make a bow drill fire"
HEADING = ("Fire craft takes practice. ## Making a Bow Drill Fire 1. Carve a straight spindle from dry "
           "wood. 2. Cut a notch in the hearth board. 3. Bow back and forth until an ember forms. "
           "## Carrying Embers Wrap the ember in dry grass and blow gently.")
LINES = ("Fires can be lit in many ways and each takes practice. To light a bow drill fire, carve a "
         "spindle and a hearth board: 1. Cut a notch in the board beside a small hollow. 2. Loop the bow "
         "string once round the spindle. 3. Bow steadily until smoke rises and an ember drops.")
MENTION = ("Early peoples made fire with the bow drill, with flint and steel, and later with matches, "
           "and fire changed how they cooked and kept warm.")


class TestHowToSteps(unittest.TestCase):
    """Step 3: which part of a book a how-to reads, and what the speaker is told."""

    def test_parts(self):
        self.assertEqual(steps_part(HEADING, BOW_Q, 170)[1], "heading")
        part, how = steps_part(LINES, BOW_Q, 170)
        self.assertEqual(how, "lines")                     # no heading — the matching line onward
        self.assertIn("Bow steadily until smoke rises", part)
        self.assertEqual(steps_part(MENTION, BOW_Q, 170)[1], "mention")
        self.assertTrue(gives_steps("First soak it, then drain it, then dry it."))
        self.assertFalse(gives_steps(MENTION))

    def test_heading_match(self):
        trace, out = run([passage(HEADING, "fire_book", 88)], 88, BOW_Q)
        self.assertIn("heading", trace.steps_from)
        self.assertIn(STEPS_LEAD.strip(), out.full_prompt)
        self.assertIn("Cut a notch in the hearth board", out.full_prompt)
        self.assertNotIn("Wrap the ember", out.full_prompt)            # stops at the next section

    def test_heading_fails_line_match_gives_the_steps(self):
        # The review's question: the speaker gets the line-matched steps, not "not found"
        trace, out = run([passage(LINES, "fire_book", 88)], 88, BOW_Q)
        self.assertIn("lines", trace.steps_from)
        self.assertNotIn("don't give the steps", trace.steps_from)
        self.assertIn(STEPS_LEAD.strip(), out.full_prompt)
        self.assertNotIn(NO_STEPS_LEAD.strip(), out.full_prompt)
        self.assertIn("Bow steadily until smoke rises", out.full_prompt)

    def test_only_a_mention_is_said_plainly(self):
        trace, out = run([passage(MENTION, "history_book", 88)], 88, BOW_Q)
        self.assertIn("mention", trace.steps_from)
        self.assertIn("told the books don't give the steps", trace.steps_from)
        self.assertIn(NO_STEPS_LEAD.strip(), out.full_prompt)
        self.assertNotIn(STEPS_LEAD.strip(), out.full_prompt)

    def test_steps_beat_a_mention(self):
        trace, out = run([passage(LINES, "fire_book", 88), passage(MENTION, "history_book", 86)], 88, BOW_Q)
        self.assertIn(STEPS_LEAD.strip(), out.full_prompt)

    def test_nothing_on_the_subject_is_traced(self):
        trace, out = run([passage("Knots: the bowline makes a fixed loop.", "knots", 88)], 88, BOW_Q)
        self.assertTrue(trace.steps_from.startswith("no book passage on the subject"))
        self.assertNotIn(STEPS_LEAD.strip(), out.full_prompt)


if __name__ == "__main__":
    unittest.main()
