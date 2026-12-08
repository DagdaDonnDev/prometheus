"""
Speech that can't be heard (owner, 2026-12-04, USB on a new PC): Windows'
PlaySound said "Failed to play sound" whatever the default output was. Replies
now fall back to sounddevice, can go to chosen speakers, and say when they
can't be played.
"""
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from core.voice import tts


def _wav(path, rate=22050, seconds=0.2):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.sin(np.arange(int(rate * seconds)) / 5) * 8000).astype(np.int16).tobytes())


class FakeSD(types.ModuleType):
    """sounddevice stand-in: two speakers; one only takes 48 kHz."""
    def __init__(self, refuse_rate=None):
        super().__init__("sounddevice")
        self.played = []
        self.refuse_rate = refuse_rate
        self.devices = [
            {"name": "Microphone (Realtek)", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 0,
             "default_samplerate": 48000},
            {"name": "Speakers (Realtek(R) Audio)", "max_input_channels": 0, "max_output_channels": 2,
             "hostapi": 0, "default_samplerate": 48000},
            {"name": "Speakers (Realtek(R) Audio)", "max_input_channels": 0, "max_output_channels": 2,
             "hostapi": 1, "default_samplerate": 48000},
            {"name": "Headset (WH-CH720N)", "max_input_channels": 0, "max_output_channels": 2,
             "hostapi": 0, "default_samplerate": 44100},
        ]

    def query_hostapis(self):
        return [{"name": "MME"}, {"name": "Windows WASAPI"}]

    def query_devices(self, index=None, kind=None):
        if index is None and kind is None:
            return self.devices
        return self.devices[index if index is not None else 1]

    def play(self, data, rate, device=None):
        if self.refuse_rate and rate != self.refuse_rate:
            raise RuntimeError("Invalid sample rate")
        self.played.append((len(data), rate, device))

    def get_stream(self):
        return types.SimpleNamespace(active=False)

    def stop(self):
        pass


class TestSpeechOutput(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wav = Path(self.tmp.name) / "t.wav"
        _wav(self.wav)

    def test_speakers_listed_once(self):
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSD()}):
            self.assertEqual(tts.output_devices(), ["Speakers (Realtek(R) Audio)", "Headset (WH-CH720N)"])

    def test_plays_on_chosen_speakers_converting_the_rate(self):
        sd = FakeSD(refuse_rate=44100)
        with mock.patch.dict(sys.modules, {"sounddevice": sd}):
            self.assertEqual(tts.play_with_sounddevice(str(self.wav), "Headset (WH-CH720N)"), "")
        frames, rate, device = sd.played[0]
        self.assertEqual((rate, device), (44100, 3))
        self.assertAlmostEqual(frames / rate, 0.2, places=2)        # same length, new rate

    def test_speakers_that_are_gone_are_named(self):
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSD()}):
            why = tts.play_with_sounddevice(str(self.wav), "Old speakers")
        self.assertIn("Old speakers", why)

    def test_windows_player_failing_falls_back(self):
        sd = FakeSD()
        winsound = types.SimpleNamespace(SND_FILENAME=0x20000, SND_ASYNC=1,
                                         PlaySound=mock.Mock(side_effect=RuntimeError("Failed to play sound")))
        with mock.patch.dict(sys.modules, {"sounddevice": sd, "winsound": winsound}), \
             mock.patch.object(tts.sys, "platform", "win32"):
            self.assertEqual(tts.play_now(str(self.wav)), "")
        self.assertEqual(len(sd.played), 1)

    def test_reply_that_cant_be_played_is_told_once(self):
        engine = tts.TTSEngine.__new__(tts.TTSEngine)
        engine.config = types.SimpleNamespace(tts_output="Old speakers")
        engine._generation = 0
        engine._told = set()
        said = []
        engine.on_problem = said.append
        with mock.patch.dict(sys.modules, {"sounddevice": FakeSD()}):
            engine._play(str(self.wav), 0)
            engine._play(str(self.wav), 0)
        self.assertEqual(len(said), 1)
        self.assertIn("Old speakers", said[0])


if __name__ == "__main__":
    unittest.main()
