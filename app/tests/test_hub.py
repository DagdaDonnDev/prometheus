"""
Phone and Hub (core/hub): a real server on a spare port, the phone's client talking to it.
No Ollama — the speaker is a stand-in; everything else (route, library, gates) is real.
"""

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from core.hub.client import HubClient, HubError
from core.hub.server import HubServer, HubState
from core.hub.store import HubLog, Walkie


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Answer:
    def __init__(self, reply, chat_id, section):
        self.reply, self.chat_id, self.section = reply, chat_id, section
        self.sources, self.path, self.seconds = ["Water manual"], "knowledge", 0.1


class FakeBrain:
    """Streams a fixed answer in three pieces."""

    def __init__(self):
        self.asked = []

    def sections(self):
        return [{"id": "prometheus", "name": "Companion", "icon": ""}]

    def busy(self):
        return False

    def answer(self, message, section="prometheus", chat_id="", on_token=None, on_note=None):
        self.asked.append((message, section, chat_id))
        on_note("Searching the library")
        for piece in ("Boil it ", "for one ", "minute."):
            on_token(piece)
        return _Answer("Boil it for one minute.", chat_id or "new-chat", section)


class HubCase(unittest.TestCase):
    def start(self, brain=None, ai=True):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.state = HubState("secret-token", brain, ai=ai, walkie=Walkie(self.tmp / "walkie.json"),
                              log=HubLog(self.tmp / "hub_logs.json"))
        self.port = _free_port()
        self.server = HubServer(self.state, "127.0.0.1", self.port)
        self.assertTrue(self.server.start(), self.server.error)
        self.addCleanup(self.server.stop)
        return HubClient("127.0.0.1", self.port, "secret-token")


class TestProtocol(HubCase):
    def test_chat_streams_and_is_logged(self):
        brain = FakeBrain()
        phone = self.start(brain)
        self.assertTrue(phone.ping()["hub"])
        self.assertTrue(phone.status()["ai"])
        events = []
        done = phone.chat("how long do I boil water?", "survival", "chat-1", events.append)
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "start")
        self.assertIn("note", kinds)
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "token"), "Boil it for one minute.")
        self.assertEqual((done["reply"], done["chat_id"], done["section"]),
                         ("Boil it for one minute.", "chat-1", "survival"))
        self.assertEqual(brain.asked, [("how long do I boil water?", "survival", "chat-1")])
        log = self.state.log.all()
        self.assertEqual([e["kind"] for e in log], ["connected", "chat"])
        self.assertEqual(log[1]["reply"], "Boil it for one minute.")

    def test_wrong_token_is_401_and_says_check_the_token(self):
        self.start(FakeBrain())
        bad = HubClient("127.0.0.1", self.port, "nope")
        with self.assertRaises(HubError) as e:
            bad.status()
        self.assertEqual(e.exception.kind, "auth")
        self.assertEqual(str(e.exception), "Auth failed. Check the token in Settings.")
        self.assertEqual(bad.ping()["app"], "prometheus")      # (ping needs no token)

    def test_hub_offline(self):
        phone = HubClient("127.0.0.1", _free_port(), "x", timeout=1)
        with self.assertRaises(HubError) as e:
            phone.status()
        self.assertEqual((e.exception.kind, str(e.exception)), ("offline", "Hub offline. Working locally."))

    def test_ai_off_is_walkie_talkie_only(self):
        phone = self.start(FakeBrain(), ai=False)
        with self.assertRaises(HubError) as e:
            phone.chat("hello")
        self.assertEqual(e.exception.kind, "ai_off")
        self.assertTrue(phone.send("Found the well.")["ok"])

    def test_walkie_both_ways_and_presence(self):
        phone = self.start(None, ai=False)
        heard, presence = [], []
        self.state.on_message = heard.append
        self.state.on_presence = lambda on, who: presence.append(on)
        ack = phone.send("Found the well.")
        self.assertEqual(heard[0]["text"], "Found the well.")
        self.state.walkie.add("hub", "Great — bring water back.")       # typed on the laptop
        got = phone.messages(after=ack["id"])["messages"]
        self.assertEqual([(m["from"], m["text"]) for m in got], [("hub", "Great — bring water back.")])
        self.assertEqual(len(phone.messages(0)["messages"]), 2)
        self.assertEqual(presence, [True])
        self.state.last_seen -= 60                                       # the phone went quiet
        self.assertTrue(self.state.check_gone())
        self.assertEqual(presence, [True, False])
        self.assertEqual([e["kind"] for e in self.state.log.all()][-1], "disconnected")
        # the messages are kept on disk
        self.assertEqual(len(json.loads((self.tmp / "walkie.json").read_text())), 2)

    def test_address_typed_with_the_port(self):
        c = HubClient("http://192.168.1.100:9000/", 8080, "t")
        self.assertEqual((c.host, c.port, c.address), ("192.168.1.100", 9000, "192.168.1.100:9000"))


class StandInLLM:
    """The speaker, without Ollama: streams a short reply; the librarian finds nothing."""

    def __init__(self):
        from core.app.config import Config
        from core.ai.llm import LLMEngine
        self._real = LLMEngine(Config())
        self.config = self._real.config

    def __getattr__(self, name):
        return getattr(self._real, name)

    def complete(self, *a, **k):
        return "NOT FOUND"

    def stream(self, messages, system_prompt, on_token, on_done, on_error, **kw):
        for piece in ("Bring it ", "to a rolling ", "boil."):
            on_token(piece)
        on_done("Bring it to a rolling boil.")


class TestBrainWithTheRealPipeline(unittest.TestCase):
    """The Brain answers through route → prepare_knowledge → stream and keeps the chat."""

    def setUp(self):
        from core.ai.context_manager import ContextManager
        from core.answers.pipeline import QueryPipeline
        from core.hub.brain import Brain
        from core.library.rag import KnowledgeBase
        from core.you import tabs as tabs_mod
        from core.you.memory import Memory
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        for name, value in (("TABS_PATH", os.path.join(self.tmp, "tabs.json")),
                            ("CHATS_DIR", os.path.join(self.tmp, "chats"))):
            p = mock.patch.object(tabs_mod, name, value)
            p.start()
            self.addCleanup(p.stop)
        llm = StandInLLM()
        self.tabs = tabs_mod.TabManager()
        self.brain = Brain(llm.config, Memory(), KnowledgeBase(), llm,
                           QueryPipeline(Memory(), KnowledgeBase(), llm), ContextManager(llm), self.tabs)

    def test_a_phone_question_lands_in_its_chat_without_moving_the_hubs_screen(self):
        tab = self.tabs.get_tab("survival")
        tab.add_message("user", "what's on the laptop screen")          # the Hub's own open chat
        open_id = tab.chat_id
        tokens, seen = [], []

        class Watch:
            def question(self, section, chat_id, text): seen.append(("q", section, chat_id, text))
            def token(self, t): seen.append(("t", t))
            def note(self, t): pass
            def done(self, answer): seen.append(("done", answer.reply))
        self.brain.watch = Watch()
        a = self.brain.answer("how do I purify water?", "survival", "phone-chat-1", on_token=tokens.append)
        self.assertEqual(a.reply, "Bring it to a rolling boil.")
        self.assertEqual("".join(tokens), "Bring it to a rolling boil.")
        self.assertEqual((a.chat_id, a.section, a.path), ("phone-chat-1", "survival", "knowledge"))
        self.assertEqual(tab.chat_id, open_id)                        # the laptop's chat stays open
        record = next(c for c in tab.chats if c["id"] == "phone-chat-1")
        self.assertEqual([m["role"] for m in record["history"]], ["user", "assistant"])
        self.assertEqual(record["history"][0]["from"], "phone")
        self.assertEqual(seen[0], ("q", "survival", "phone-chat-1", "how do I purify water?"))
        self.assertEqual(seen[-1], ("done", "Bring it to a rolling boil."))
        # The next question in the same chat carries on from it
        self.brain.answer("and how long?", "survival", "phone-chat-1")
        record = next(c for c in tab.chats if c["id"] == "phone-chat-1")
        self.assertEqual(len(record["history"]), 4)
        self.assertEqual(sum(1 for c in tab.chats if c["id"] == "phone-chat-1"), 1)

    def test_the_open_chat_is_answered_in_place(self):
        tab = self.tabs.get_tab("prometheus")
        tab.add_message("user", "hi")
        self.brain.answer("how far is the river?", "prometheus", tab.chat_id)
        self.assertEqual(tab.history[-1]["role"], "assistant")
        self.assertEqual(tab.history[-2]["content"], "how far is the river?")

    def test_an_app_command_needs_no_model(self):
        a = self.brain.answer("what's 12 x 7", "prometheus", "c2")
        self.assertEqual(a.path, "tool")
        self.assertIn("84", a.reply)

    def test_waits_for_the_window(self):
        free = {"now": False}
        self.brain.idle = lambda: free["now"]
        threading.Timer(0.5, lambda: free.update(now=True)).start()
        notes = []
        started = time.time()
        self.brain.answer("hello there", "prometheus", "c3", on_note=notes.append)
        self.assertGreaterEqual(time.time() - started, 0.4)
        self.assertIn("Waiting for the Hub to finish what it's doing", notes)


if __name__ == "__main__":
    unittest.main()


class TestWalkieTerminal(HubCase):
    """Owner, 2026-12-11: like a terminal — "[name]> text" — and | / - \\ while someone types."""

    def test_names_typing_both_ways(self):
        phone = self.start(None, ai=False)
        typing = []
        self.state.on_typing = typing.append
        phone.typing("sam")
        self.assertEqual(typing, ["sam"])
        self.assertEqual(phone.messages(0)["typing"], "")             # the laptop isn't typing
        self.state.hub_name, self.state.hub_typing_at = "ethan", time.time()
        self.assertEqual(phone.messages(0)["typing"], "ethan")
        phone.send("Found the well.", "sam")
        self.assertEqual(self.state.walkie.after(0)[-1]["name"], "sam")
        self.assertEqual(self.state.log.all()[-1]["name"], "sam")

    def test_the_terminal_view_and_its_spinner(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui.chat.walkie_view import WalkieView, line_for
        from core.hub import spinners
        self.assertEqual(line_for({"name": "sam", "text": "one\ntwo"}), "[sam]> one\n       two")
        v = WalkieView("hub", "ethan")
        self.assertEqual(v.prompt.text(), "[ethan]> ")
        v.show_messages([{"id": 1, "from": "phone", "name": "sam", "text": "Found the well.", "time": time.time()},
                         {"id": 2, "from": "hub", "name": "ethan", "text": "Great.", "time": time.time()}])
        self.assertTrue(v.text().endswith("[sam]> Found the well.\n[ethan]> Great."))
        v.show_messages([{"id": 2, "from": "hub", "name": "ethan", "text": "Great.", "time": time.time()}])
        self.assertEqual(v.text().count("Great."), 1)                  # each shown once
        v.spinner_style = "classic"
        seen = set()
        v.they_are_typing("sam")
        for _ in range(16):
            v._turn_spinner()
            seen.add(v.spinner.text()[-1])
        self.assertEqual(seen, set("|/-\\"))                          # | / - \ all turn up
        v.spinner_style = "loop"
        v._turn_spinner()
        self.assertEqual(len(v.spinner.text()) - len("[sam]> "), 3)     # loop: three quarter-blocks
        self.assertTrue(v.spinner.text().startswith("[sam]> "))
        v.show_messages([{"id": 3, "from": "phone", "name": "sam", "text": "Back soon.", "time": time.time()}])
        self.assertTrue(v.spinner.isHidden())                          # their message came: it stops
        # Their new message types itself out; yours (or a later one) finishes it first
        v.show_messages([{"id": 4, "from": "phone", "name": "sam", "text": "Heading back now with water.",
                          "time": time.time()}], animate=True)
        self.assertTrue(v.typing_out())
        for _ in range(4):
            v._type_tick()
        part = v.text().split("\n")[-1]
        self.assertTrue(part.startswith("[sam]> ") and part != "[sam]> Heading back now with water.", part)
        v.show_messages([{"id": 5, "from": "hub", "name": "ethan", "text": "OK.", "time": time.time()}])
        self.assertTrue(v.text().endswith("[sam]> Heading back now with water.\n[ethan]> OK."))
        self.assertFalse(v.typing_out())
        told = []
        v.typing.connect(lambda: told.append(1))
        v._typed("a"); v._typed("ab")
        self.assertEqual(len(told), 1)                                 # at most once a second


class TestSpinners(unittest.TestCase):
    def test_each_turns_and_stays_one_width(self):
        from core.hub import spinners
        for name in spinners.SPINNERS:
            frames = [spinners.frame(name, i) for i in range(24)]
            self.assertGreater(len(set(frames)), 2, name)              # it moves
            self.assertEqual(len({len(f) for f in frames}), 1, name)   # and doesn't jiggle
        self.assertEqual(spinners.frame("loop", 0), "\u2580\u2580 ")
        self.assertEqual(spinners.frame("nope", 0), spinners.frame("loop", 0))


class TestThemedAppIcon(unittest.TestCase):
    def test_plain_on_dark_redrawn_on_the_retro_themes(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui import app_icon, theme
        try:
            theme.apply(app, "dark", 100, False)
            plain = app_icon.pixmap(64, 1.0).toImage()
            theme.apply(app, "terminal", 100, False)
            wire = app_icon.pixmap(64, 1.0).toImage()
            self.assertNotEqual(plain, wire)
            # the hand is solid in the theme's main colour
            from PySide6.QtGui import QColor
            want = QColor(theme.color("accent_fill"))
            img = app_icon.wire_image({k: theme.color(k) for k in ("bg", "text", "accent_fill", "line_strong")},
                                      glow=False)
            flame, hand, frame = app_icon.parts()
            ys, xs = hand.nonzero()
            px = QColor(img.pixel(int(xs[len(xs) // 2]), int(ys[len(ys) // 2])))
            self.assertEqual((px.red(), px.green(), px.blue()), (want.red(), want.green(), want.blue()))
        finally:
            theme.apply(app, "dark", 100, False)
