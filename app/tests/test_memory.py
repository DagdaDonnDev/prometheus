"""
Owner (2026-11-27): "it has a very hard time being able to remember things it
previously said". What the model gets of the chat, turn after turn.
"""

import os
import unittest
from unittest import mock


def _engine():
    from core.ai.llm import LLMEngine
    from core.app.config import Config
    return LLMEngine(Config())


def _tab():
    from core.you.tabs import Tab
    return Tab(id="survival", name="Survival", icon="", domains=[], system_prompt="")


class TestBiggerWindow(unittest.TestCase):
    """Twice the chat in the same video memory, on our own Ollama only."""

    def test_speaker_gets_8192_on_our_own_server(self):
        llm = _engine()
        with mock.patch("core.ai.ollama_local.compact_cache", return_value=True):
            self.assertEqual(llm.context_for(llm.config.speaker_model), 8192)
            self.assertEqual(llm.context_for(llm.config.librarian_model), 4096)   # its prompts are short
            llm.config.low_power_active = True
            self.assertEqual(llm.context_for(llm.config.speaker_model), 4096)     # a processor: keep it small
        llm.config.low_power_active = False
        with mock.patch("core.ai.ollama_local.compact_cache", return_value=False):
            self.assertEqual(llm.context_for(llm.config.speaker_model), 4096)     # someone else's Ollama

    def test_our_server_halves_the_conversation_memory(self):
        from core.ai import ollama_local
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OLLAMA_KV_CACHE_TYPE", None)
            self.assertEqual(ollama_local._env()["OLLAMA_KV_CACHE_TYPE"], "q8_0")
            os.environ["OLLAMA_KV_CACHE_TYPE"] = "f16"                           # their own choice wins
            self.assertEqual(ollama_local._env()["OLLAMA_KV_CACHE_TYPE"], "f16")

    def test_every_request_to_one_model_uses_one_window(self):
        # A different num_ctx makes Ollama reload the model
        import json
        llm = _engine()
        seen = []

        class Resp:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_lines(self):
                return [json.dumps({"message": {"content": "ok"}, "done": True}).encode()]
            def json(self): return {"message": {"content": "ok"}}
            def raise_for_status(self): return None

        def post(url, json=None, **k):
            seen.append((json["model"], json["options"]["num_ctx"]))
            return Resp()
        with mock.patch("core.ai.ollama_local.compact_cache", return_value=True), \
                mock.patch("core.ai.llm.requests.post", post):
            speaker = llm.config.speaker_model
            llm.stream([{"role": "user", "content": "q"}], "s", lambda t: None, lambda f: None,
                       lambda e: None, intent="procedure", model=speaker)
            llm.complete("system", "q", model=speaker)
        self.assertEqual({ctx for m, ctx in seen if m == speaker}, {8192})


class TestTheChatStays(unittest.TestCase):
    def test_summary_keeps_what_it_told_them_and_fits_the_librarian(self):
        llm = _engine()
        sent = {}

        class Resp:
            status_code = 200
            def json(self): return {"message": {"content": "notes"}}

        def post(url, json=None, **k):
            sent.update(json)
            return Resp()
        with mock.patch("core.ai.llm.requests.post", post):
            llm.summarize("THEM: how do I purify water\nYOU: 5 drops of iodine…")
        prompt = sent["messages"][0]["content"]
        self.assertIn("what YOU told them", prompt)
        self.assertEqual(sent["options"]["num_ctx"], 4096)          # the librarian's window

    def test_summarised_chat_keeps_every_message(self):
        from core.ai.context_manager import ContextManager
        cm = ContextManager(_engine())
        tab = _tab()
        for i in range(30):
            tab.add_message("user" if i % 2 == 0 else "assistant", f"m{i} " + "x" * 900)
        cm.messages_for(tab, 3000, 650)
        job, _ = cm.summarise_job(tab)
        self.assertTrue(cm.apply_summary(tab, job, "notes"))
        self.assertEqual(len(tab.history), 30)                      # nothing deleted
        self.assertEqual(tab.summary_upto, job[1])
        # Saved and loaded with the chat
        from core.you.tabs import Tab
        again = Tab.from_dict(tab.to_dict())
        self.assertEqual((again.summary, again.summary_upto), ("notes", job[1]))

    def test_editing_an_early_message_drops_a_summary_of_it(self):
        tab = _tab()
        for i in range(6):
            tab.add_message("user" if i % 2 == 0 else "assistant", f"m{i}")
        tab.summary, tab.summary_upto = "notes", 4
        tab.forget_summary_from(5)
        self.assertEqual(tab.summary, "notes")
        tab.forget_summary_from(2)
        self.assertEqual((tab.summary, tab.summary_upto), ("", 0))


class TestRecall(unittest.TestCase):
    """Earlier lines on the same subject, once they've left the model's view."""

    def setUp(self):
        from core.ai.context_manager import ContextManager
        self.cm = ContextManager(_engine())
        self.tab = _tab()
        self.tab.add_message("user", "how do I purify water")
        self.tab.add_message("assistant", "Place 5 drops of 2 percent tincture of iodine in a canteen of "
                                          "clear water, 10 if it's cloudy, and wait 30 minutes.")
        for q in ("how do I make lye", "how do I find north", "how do I treat a burn"):
            self.tab.add_message("user", q)
            self.tab.add_message("assistant", "Steps from the books, in order. " * 80)
        self.tab.add_message("user", "what did you tell me about the iodine?")

    def test_what_it_said_comes_back(self):
        self.cm.messages_for(self.tab, 4500, 650)
        self.assertGreater(self.tab._first_sent, 1)                 # the iodine reply is out of view
        note = self.cm.recall(self.tab, "what did you tell me about the iodine?")
        self.assertIn('You said: "Place 5 drops of 2 percent tincture of iodine', note)

    def test_nothing_when_it_is_still_in_view_or_off_the_subject(self):
        self.cm.messages_for(self.tab, 0, 300)
        if self.tab._first_sent == 0:
            self.assertEqual(self.cm.recall(self.tab, "the iodine"), "")
        self.cm.messages_for(self.tab, 4500, 650)
        self.assertEqual(self.cm.recall(self.tab, "how do I tan a hide"), "")

    def test_asking_what_was_said_is_answered_from_the_chat(self):
        from core.answers.pipeline import QueryPipeline, wants_recall
        from core.library.rag import KnowledgeBase
        from core.you.memory import Memory
        for q in ("what did you tell me about the iodine?", "remind me what you said about the shadow stick",
                  "what did I tell you about my sister", "do you remember my dog's name"):
            self.assertTrue(wants_recall(q), q)
        self.assertFalse(wants_recall("how do I purify water"))
        from core.ai.llm import LLMEngine
        from core.app.config import Config

        class Fake(LLMEngine):
            def complete(self, *a, **k):
                return "NOT FOUND"
        pipe = QueryPipeline(Memory(), KnowledgeBase(), Fake(Config()))
        q = "what did you tell me about the iodine?"
        out = pipe.prepare_knowledge(self.tab, q, pipe.route(q, "survival", tab=self.tab))
        self.assertIn("something said earlier in THIS chat", out.turn_context)
        self.assertEqual(out.topic, q)


if __name__ == "__main__":
    unittest.main()
