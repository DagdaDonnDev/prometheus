"""
Speech switched on in Settings works straight away (owner, 2026-12-10: "i have to
close and reopen the app to get tts to work").
"""
import unittest
from pathlib import Path

from core.app.config import Config
from core.voice import tts as T
from core.voice.voice_manager import PiperVoice


class TestRefresh(unittest.TestCase):
    def test_switched_on_in_settings_starts_speaking_without_a_restart(self):
        cfg = Config()
        cfg.voice_enabled = False
        engine = T.TTSEngine(cfg)
        self.addCleanup(engine.shutdown)
        self.assertIsNone(engine._worker_thread)              # off at start: nothing running
        engine.available = True                                # (Piper stood in for)
        engine._active_voice = PiperVoice("Test", Path("x.onnx"), Path("x.onnx.json"), Path("."))
        engine._speak_queue.put = lambda item: None            # no warm-up through a real Piper
        cfg.voice_enabled = True                               # Settings › Voice › on
        engine.refresh()
        self.assertTrue(engine.enabled)
        self.assertTrue(engine._worker_thread and engine._worker_thread.is_alive())
        cfg.voice_enabled = False                              # and off again: quiet now
        engine.refresh()
        self.assertFalse(engine.enabled)
        engine.on_token("Hello there. ")
        self.assertEqual(engine._token_buffer, "")


if __name__ == "__main__":
    unittest.main()
