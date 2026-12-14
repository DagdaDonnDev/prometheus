"""
Less robotic speech with the same Piper voices (owner, 2026-12-09): units and
symbols written out, every piece trimmed / levelled / faded / followed by an even
pause, the harsh top end softened, longer pieces after the first.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np

from core.voice import polish

RATE = 22050


def tone(seconds, freq=220.0, amp=0.3):
    t = np.arange(int(RATE * seconds)) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


class TestSpeechText(unittest.TestCase):
    def test_written_out(self):
        self.assertEqual(polish.speech_text("Carve it 20-25 cm long (about a hand)."),
                         "Carve it 20 to 25 centimetres long, about a hand.")
        self.assertEqual(polish.speech_text("Heat to 60°C, e.g. on embers 🔥"),
                         "Heat to 60 degrees Celsius, for example on embers")
        self.assertEqual(polish.speech_text("Use ~2 L & 5 kg"), "Use about 2 litres and 5 kilograms")
        self.assertEqual(polish.speech_text("a 3x4 m tarp, 50% shade"), "a 3 by 4 m tarp, 50 percent shade")
        self.assertEqual(polish.speech_text("Leave at 10:30 vs 11:00"), "Leave at 10:30 versus 11:00")

    def test_how_a_piece_ends(self):
        self.assertEqual(polish.end_kind("That's your ember!"), "sentence")
        self.assertEqual(polish.end_kind("Right, so the drill needs three parts:"), "comma")
        self.assertEqual(polish.end_kind("and then"), "none")


class TestPolish(unittest.TestCase):
    def test_trim_level_fade_pause(self):
        quiet = np.zeros(int(RATE * 0.4), np.float32)
        x = np.concatenate([quiet, tone(1.0, amp=0.05), quiet])            # a quiet piece with dead air
        out = polish.polish(x, RATE, smooth=False, ends="sentence")
        speech = out[:len(out) - int(RATE * polish.PAUSE_AFTER["sentence"])]
        self.assertLess(len(speech), int(RATE * 1.1))                      # the dead air trimmed
        self.assertAlmostEqual(polish.loudness(speech, RATE), polish.TARGET_LUFS, delta=1.0)   # −16 LUFS
        self.assertLess(abs(speech[0]), 1e-3)                              # soft edges
        self.assertLess(abs(speech[-1]), 1e-3)
        self.assertTrue(np.all(out[len(speech):] == 0))                     # then the pause
        loud = polish.polish(tone(1.0, amp=0.9), RATE, smooth=False)
        self.assertLessEqual(float(np.max(np.abs(loud))), polish.PEAK + 1e-3)   # never past the peak

    def test_soften_top_only(self):
        mix = tone(1.0, 300) + tone(1.0, 9000, 0.1)
        out = polish.soften(mix, RATE)
        spec_in, spec_out = np.abs(np.fft.rfft(mix)), np.abs(np.fft.rfft(out))
        at = lambda f: int(f * len(mix) / RATE)
        self.assertAlmostEqual(spec_out[at(300)] / spec_in[at(300)], 1.0, delta=0.02)   # speech kept
        self.assertLess(spec_out[at(9000)] / spec_in[at(9000)], 0.7)                    # buzz down ~4 dB

    def test_file_in_place(self):
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            polish.write_wav(path, np.concatenate([np.zeros(5000, np.float32), tone(0.5)]), RATE)
            self.assertTrue(polish.polish_file(path, ends="comma"))
            x, rate = polish.read_wav(path)
            self.assertEqual(rate, RATE)
            self.assertLess(len(x), 5000 + int(RATE * 0.5))
            Path(path).write_bytes(b"not a wav")
            self.assertFalse(polish.polish_file(path))                     # left as it is
        finally:
            os.unlink(path)


class TestVocalChain(unittest.TestCase):
    """EQ, de-esser, compression, room (owner, 2026-12-09: "sound engineering techniques")."""

    def test_eq_bells(self):
        mix = tone(1.0, 300) + tone(1.0, 3500) + tone(1.0, 1000)
        out = polish.eq(mix, RATE, polish.STUDIO_EQ)
        spec_in, spec_out = np.abs(np.fft.rfft(mix)), np.abs(np.fft.rfft(out))
        at = lambda f: int(f * len(mix) / RATE)
        ratio = lambda f: 20 * np.log10(spec_out[at(f)] / spec_in[at(f)])
        self.assertAlmostEqual(ratio(300), -2.5, delta=0.4)           # less mud
        self.assertAlmostEqual(ratio(3500), 2.0, delta=0.4)           # more presence
        self.assertLess(abs(ratio(1000)), 1.0)                        # the middle hardly touched

    def test_de_ess_only_when_harsh(self):
        voice = tone(0.5, 200, 0.3)
        ess = tone(0.5, 7000, 0.3)
        both = np.concatenate([voice, ess + 0.05 * voice])
        out = polish.de_ess(both, RATE)
        half = len(voice)
        self.assertAlmostEqual(float(np.abs(out[1000:half - 1000]).max()), 0.3, delta=0.02)   # voice untouched
        self.assertLess(float(np.abs(out[half + 1000:-1000]).max()), 0.25)                     # the "s" softer

    def test_compress_evens_loud_and_soft(self):
        x = np.concatenate([tone(0.5, 200, 0.05), tone(0.5, 200, 0.6)])
        out = polish.compress(x, RATE)
        before = 20 * np.log10(0.6 / 0.05)
        after = 20 * np.log10(np.abs(out[-3000:]).max() / np.abs(out[3000:8000]).max())
        self.assertLess(after, before - 6)

    def test_every_sound_works(self):
        for sound in polish.SOUNDS:
            out = polish.polish(tone(0.4), RATE, sound=sound)
            self.assertTrue(np.isfinite(out).all(), sound)
            self.assertLessEqual(float(np.abs(out).max()), polish.PEAK + 1e-3, sound)


class TestCleanupAndLoudness(unittest.TestCase):
    def test_high_pass_80(self):
        x = tone(1.0, 40) + tone(1.0, 400)
        out = polish.high_pass(x, RATE)
        spec_in, spec_out = np.abs(np.fft.rfft(x)), np.abs(np.fft.rfft(out))
        at = lambda f: int(f * len(x) / RATE)
        self.assertLess(spec_out[at(40)] / spec_in[at(40)], 0.15)          # rumble gone
        self.assertGreater(spec_out[at(400)] / spec_in[at(400)], 0.98)     # voice kept

    def test_gate_quietens_only_the_gaps(self):
        x = np.concatenate([tone(0.3, 300, 0.3), tone(0.3, 300, 0.001), tone(0.3, 300, 0.3)])
        out = polish.gate(x, RATE)
        n = int(RATE * 0.3)
        self.assertAlmostEqual(float(np.abs(out[2000:n - 2000]).max()), 0.3, delta=0.01)
        self.assertLess(float(np.abs(out[n + 2000:2 * n - 2000]).max()), 0.0005)

    def test_lufs_matches_a_known_tone(self):
        # BS.1770: a 1 kHz sine at −20 dBFS peak reads about −23 LUFS (K-weighting ≈ +0.7 dB at 1 kHz)
        x = tone(3.0, 1000, 10 ** (-20 / 20))
        self.assertAlmostEqual(polish.loudness(x, RATE), -23.0, delta=1.0)

    def test_limiter_ceiling(self):
        x = tone(0.5, 200, 0.5)
        x[5000] = 1.0                                                      # one spike
        out = polish.limit(x, RATE)
        self.assertLessEqual(float(np.abs(out).max()), polish.PEAK + 1e-6)
        self.assertAlmostEqual(float(np.abs(out[8000:9000]).max()), 0.5, delta=0.02)   # the rest kept


class TestExpression(unittest.TestCase):
    def test_from_the_voices_own(self):
        self.assertEqual(polish.expression("steady", {"noise_scale": 0.6, "noise_w": 0.9}), (0.6, 0.9))
        self.assertEqual(polish.expression("steady", {}), polish.PIPER_DEFAULTS)
        scale, w = polish.expression("livelier", {"noise_scale": 0.95, "noise_w": 1.2})
        self.assertLessEqual(scale, 1.0)                                    # capped: past it words blur
        self.assertLessEqual(w, 1.3)


class TestEngine(unittest.TestCase):
    def _engine(self, speaking):
        from core.voice.tts import TTSEngine
        e = TTSEngine.__new__(TTSEngine)
        e._pieces_this_reply = 1
        e.is_speaking = lambda: speaking
        return e

    def test_longer_pieces_after_the_first(self):
        e = self._engine(speaking=True)
        self.assertFalse(e._should_speak("Cut a notch in the board. "))     # waits for a second sentence
        self.assertTrue(e._should_speak("Cut a notch in the board. Then saw the bow. "))
        e._pieces_this_reply = 0
        self.assertTrue(e._should_speak("Right. "))                         # the first goes at once
        quiet = self._engine(speaking=False)
        self.assertTrue(quiet._should_speak("Cut a notch in the board. "))  # nothing playing: no gap

    def test_piper_gets_the_settings(self):
        from core.voice import tts
        from core.voice.voice_manager import PiperVoice
        d = Path(tempfile.mkdtemp())
        (d / "v.onnx").write_bytes(b"")
        (d / "v.onnx.json").write_text(json.dumps({"inference": {"noise_scale": 0.5, "noise_w": 0.7}}))
        seen = {}

        class FakeVM:
            def find_piper(self):
                return str(d / "piper")

        class FakePopen:
            def __init__(self, cmd, **kw):
                seen["cmd"] = cmd

        old = tts.subprocess.Popen
        tts.subprocess.Popen = FakePopen
        try:
            tts._PiperProcess(FakeVM())._start(PiperVoice("v", d / "v.onnx", d / "v.onnx.json", d), 1.0, "steady")
        finally:
            tts.subprocess.Popen = old
        cmd = seen["cmd"]
        self.assertEqual(cmd[cmd.index("--noise_scale") + 1], "0.5")
        self.assertEqual(cmd[cmd.index("--noise_w") + 1], "0.7")
        self.assertEqual(cmd[cmd.index("--sentence_silence") + 1], f"{polish.PAUSE_AFTER['sentence']:.2f}")


class TestYears(unittest.TestCase):
    """Owner, 2026-12-10: "years turn into 19 hundred and 63"."""

    def test_said_like_people_say_them(self):
        from core.voice.polish import speech_text, year_words
        self.assertEqual(year_words(1963), "nineteen sixty-three")
        self.assertEqual(year_words(1905), "nineteen oh five")
        self.assertEqual(year_words(1900), "nineteen hundred")
        self.assertEqual(year_words(2005), "two thousand and five")
        self.assertEqual(year_words(2026), "twenty twenty-six")
        self.assertEqual(speech_text("It was founded in 1963."), "It was founded in nineteen sixty-three.")
        self.assertIn("nineteen sixties", speech_text("music of the 1960s"))
        self.assertIn("December 10, twenty twenty-six", speech_text("On December 10, 2026 we left."))
        self.assertIn("nineteen thirty-nine to nineteen forty-five", speech_text("from 1939–1945"))
        # amounts aren't years
        self.assertIn("1963 metres", speech_text("We walked 1963 metres."))
        self.assertIn("1500", speech_text("There were 1500 people."))


if __name__ == "__main__":
    unittest.main()


class TestCharactersSpeakTheirOwnWay(unittest.TestCase):
    """Owner, 2026-12-11: delivery notes per character — pace, pauses, how even."""

    def _synth_args(self, persona, on=True):
        from core.app.config import Config
        from core.voice import tts as T
        c = Config()
        c.voice_enabled, c.tts_rate, c.assistant_persona = False, 1.0, persona
        c.tts_character_delivery = on
        e = T.TTSEngine(c)
        e._active_voice = object()
        seen = {}

        class Piper:
            def synth(self, text, voice, rate, path, expression, silence=None):
                seen.update(rate=rate, expression=expression, silence=silence)
                return False
        e._piper = Piper()
        e._synth("Warning: the ice is thin.")
        return seen

    def test_each_character_has_its_pace_and_evenness(self):
        from core.voice import personas as P
        cave = self._synth_args(P.PERSONAS["cave johnson"]["persona"] + " " + P.STEP_BACK)
        prime = self._synth_args(P.PERSONAS["prime"]["persona"])
        data = self._synth_args(P.PERSONAS["data"]["persona"])
        plain = self._synth_args("")
        self.assertGreater(cave["rate"], plain["rate"])          # fast
        self.assertLess(prime["rate"], plain["rate"])            # slow, with weight
        self.assertLess(data["expression"][0], 1.0)              # level, minimal inflection
        self.assertGreater(prime["silence"], cave["silence"])    # longer pauses
        self.assertEqual(plain["expression"], "steady")          # no character: Settings as they are
        self.assertEqual(self._synth_args(P.PERSONAS["data"]["persona"], on=False)["expression"], "steady")

    def test_the_pda_pauses_before_a_warning(self):
        import numpy as np
        from core.voice import polish
        x = (0.3 * np.sin(np.arange(22050) / 10)).astype(np.float32)
        y = polish.polish(x, 22050, lead=0.35)
        self.assertGreater(int(np.argmax(np.abs(y) > 0.01)), int(22050 * 0.3))


class TestShouting(unittest.TestCase):
    """Owner, 2026-12-11: "IT and LAB get spelled and it doesn't shout or raise volume"."""

    def test_words_in_capitals_are_said_as_words_abbreviations_spelled(self):
        from core.voice.polish import speech_text
        self.assertEqual(speech_text("THE LAB BOYS SAID IT WORKS!"), "The lab boys said it works!")
        self.assertEqual(speech_text("Use the GPS, do CPR, check the DNA."), "Use the GPS, do CPR, check the DNA.")

    def test_it_and_us_by_what_is_around_them(self):
        # Owner: "the movie IT or the show IT crowd" — the film is said "it"; information technology is spelled
        from core.voice.polish import speech_text
        self.assertEqual(speech_text("Have you watched IT? It scared me."), "Have you watched it? It scared me.")
        self.assertEqual(speech_text("I love The IT Crowd."), "I love The I T Crowd.")
        self.assertEqual(speech_text("She works in IT."), "She works in I T.")
        self.assertEqual(speech_text("Ask the IT department."), "Ask the I T department.")
        self.assertEqual(speech_text("Made in the US."), "Made in the U S.")
        self.assertEqual(speech_text("TELL US NOW!"), "Tell us now!")

    def test_a_shout_is_louder_and_a_calm_line_is_not(self):
        import numpy as np
        from core.voice import polish
        self.assertGreater(polish.shout_level("ALRIGHT, LISTEN UP! That's SCIENCE!"), 0.5)
        self.assertEqual(polish.shout_level("Boil it for one minute."), 0.0)
        rate = 22050
        t = np.arange(rate * 2) / rate
        x = (0.2 * np.sin(2 * np.pi * 200 * t) * (1 + np.sin(2 * np.pi * 3 * t))).astype(np.float32)
        calm = polish.polish(x, rate, sound="plain", ends="none")
        loud = polish.polish(x, rate, sound="plain", ends="none", loud=1.0)
        self.assertGreater(polish.loudness(loud, rate) - polish.loudness(calm, rate), 3.0)
        self.assertLess(len(loud), len(calm))                    # a little quicker too


class TestRepliesNotShoutedThroughout(unittest.TestCase):
    """Owner, 2026-12-11: Cave Johnson wrote whole replies in capitals, ended "NOW, WHAT DO YOU THINK?",
    and answered "what?" with something new."""

    def test_long_sentences_back_to_normal_case_short_shouts_kept(self):
        from core.ai.reply_format import tame_caps
        t = ("ALRIGHT, LISTEN UP! SCIENCE! THE MEAT OF A SHEEP IS CALLED MUTTON WHEN IT'S OLDER. "
             "USE THE GPS. GET MAD!")
        self.assertEqual(tame_caps(t), "ALRIGHT, LISTEN UP! SCIENCE! The meat of a sheep is called mutton when "
                                       "it's older. Use the GPS. GET MAD!")
        self.assertEqual(tame_caps("Boil it for one minute. That is SCIENCE!"),
                         "Boil it for one minute. That is SCIENCE!")            # a normal reply is left alone

    def test_a_stock_ending_after_now_is_dropped(self):
        from core.ai.llm_bounds import drop_stock_ending
        self.assertEqual(drop_stock_ending("Get mad! Now, what do you think?"), "Get mad!")

    def test_what_asks_for_the_same_again_simpler(self):
        from core.answers.pipeline import wants_clarify, clarify_note
        for text in ("what?", "huh", "what do you mean?", "I don't get it", "wait what"):
            self.assertTrue(wants_clarify(text), text)
        for text in ("what is a sheep?", "what should I pack", "whatever"):
            self.assertFalse(wants_clarify(text), text)
        note = clarify_note("The meat of a sheep is mutton.")
        self.assertIn("The meat of a sheep is mutton.", note)
        self.assertIn("nothing new", note)
