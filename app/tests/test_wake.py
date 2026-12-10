"""
Hands-free (owner, 2026-12-10: "hands free voice but its not just prometheus its whatever
its name is currently set to"): only words said TO the assistant, by its current name, act.
"""
import os
import unittest
from types import SimpleNamespace

from core.voice import wake

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class TestAddressed(unittest.TestCase):
    def test_said_to_it(self):
        self.assertEqual(wake.addressed("Data, how do I purify water?", "Data"), "how do I purify water?")
        self.assertEqual(wake.addressed("hey data", "Data"), "")
        self.assertEqual(wake.addressed("Okay Promethius, what's the weather like?", "Prometheus"),
                         "what's the weather like?")                      # Whisper's spelling
        self.assertEqual(wake.addressed("Prome theus where is north", "Prometheus"), "where is north")
        self.assertEqual(wake.addressed("what's the time, Data?", "Data"), "what's the time")
        self.assertEqual(wake.addressed("Hey Ada Lovelace, add 2 and 2", "Ada Lovelace"), "add 2 and 2")

    def test_not_said_to_it(self):
        self.assertIsNone(wake.addressed("I named it Data because it sounded cool", "Data"))
        self.assertIsNone(wake.addressed("the data is wrong", "Data"))
        self.assertIsNone(wake.addressed("I like Prometheus", "Prometheus"))
        self.assertIsNone(wake.addressed("Vasco, how far is it?", "Data"))   # another name

    def test_stop_and_echo(self):
        self.assertTrue(wake.is_stop("stop"))
        self.assertTrue(wake.is_stop("be quiet please"))
        self.assertFalse(wake.is_stop("how do I stop bleeding fast with a cloth"))
        self.assertTrue(wake.echo_of("boil the water for one minute",
                                     "Boil the water for at least one minute, then let it cool."))


class TestWindowHandsFree(unittest.TestCase):
    """MainWindow._on_wake_heard on a stand-in window: what gets sent, said, stopped."""

    def _window(self, name="Data", speaking=False, generating=False):
        from ui.main_window import MainWindow
        sent, said, stopped = [], [], []
        tts = SimpleNamespace(is_speaking=lambda: speaking, begin_reply=lambda: None,
                              on_token=said.append, flush=lambda: None)
        w = SimpleNamespace(config=SimpleNamespace(wake_listen=True, assistant_name=name), tts=tts,
                            _voice_mode=False, _generating=generating, _wake_until=0.0, _reply_text="",
                            _on_send=sent.append, _say=lambda *a: None,
                            _stop_speaking=lambda: stopped.append("voice"),
                            _force_stop=lambda: stopped.append("reply"))
        w.handle = lambda text: MainWindow._on_wake_heard(w, text)
        return w, sent, said, stopped

    def test_flow(self):
        w, sent, said, _ = self._window()
        w.handle("we were talking about data earlier")
        self.assertEqual(sent, [])                       # not said to it
        w.handle("Data, where's the nearest water?")
        self.assertEqual(sent, ["where's the nearest water?"])
        w.handle("hey Data")
        self.assertEqual(said, ["Yes?"])                 # just the name → "Yes?"
        w.handle("how cold will it get tonight")
        self.assertEqual(sent[-1], "how cold will it get tonight")   # the next thing is the question

    def test_the_name_follows_settings(self):
        w, sent, _, _ = self._window(name="Vasco")
        w.handle("Data, where's north?")
        self.assertEqual(sent, [])
        w.handle("Vasco, where's north?")
        self.assertEqual(sent, ["where's north?"])

    def test_while_it_talks(self):
        w, sent, _, stopped = self._window(speaking=True)
        w._reply_text = "Data here. Boil the water for at least one minute, then let it cool."
        w.handle("Data here boil the water for at least one minute")      # its own voice
        self.assertEqual((sent, stopped), ([], []))
        w.handle("Data, stop")
        self.assertEqual((sent, stopped), ([], ["voice"]))
        w.handle("Data, actually how do I light a fire?")
        self.assertEqual(sent, ["actually how do I light a fire?"])


if __name__ == "__main__":
    unittest.main()
