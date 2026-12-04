"""Low-power mode: picked from the hardware, applied, and kept out of the saved settings."""

import json
import os
import tempfile
import unittest
from unittest import mock

from core.app import hardware, config as cfgmod
from core.app.config import Config
from core.app.hardware import Hardware, recommend


class TestRecommend(unittest.TestCase):
    def test_choices(self):
        pc = Hardware(ram_gb=16, cores=8, arch="AMD64", gpu_name="NVIDIA GeForce RTX 3060", gpu_vram_gb=12)
        self.assertEqual(recommend(pc, True)[0], "full")
        self.assertEqual(recommend(pc, False)[0], "low")          # Ollama isn't using the card
        pi = Hardware(ram_gb=15.6, cores=8, arch="aarch64")
        self.assertEqual(recommend(pi, None), ("low", "Ollama didn't say whether it uses a graphics card; "
                                                      "there's none and the processor is an ARM chip"))
        self.assertEqual(recommend(Hardware(ram_gb=4, cores=8, arch="x86_64"), True)[0], "low")
        self.assertEqual(recommend(Hardware(ram_gb=32, cores=12, arch="x86_64"), None)[0], "full")

    def test_ollama_cant_say(self):
        # Review, 2026-12-04: the probe's failure was silent. Now the reason
        # says it's a judgement, and slow replies seen before decide it
        pc = Hardware(ram_gb=32, cores=12, arch="x86_64", gpu_name="NVIDIA GeForce RTX 5070")
        mode, why = recommend(pc, None)
        self.assertEqual(mode, "full")
        self.assertIn("Ollama didn't say", why)
        self.assertIn("own speed", why)
        mode, why = recommend(pc, None, slow_seen=True)
        self.assertEqual(mode, "low")
        self.assertIn("processor speed last time", why)
        self.assertEqual(recommend(pc, True, slow_seen=True)[0], "full")   # Ollama says: that wins


class TestSpeedVerdict(unittest.TestCase):
    """The replies' own speed — works whatever Ollama says about the card."""

    def test_card_speeds_are_fine(self):
        # Owner's RTX 5070: 1,314 tokens read in 0.19 s, ~100 written a second
        slow, how = hardware.speed_verdict({"prompt_tokens": 1314, "prompt_eval_ms": 190,
                                            "gen_tokens": 200, "gen_ms": 2000})
        self.assertIs(slow, False)
        self.assertIn("reading 6,916 tokens a second", how)

    def test_processor_speeds_are_slow(self):
        # Same PC once the card was full: 1,100 tokens in 6.3 s
        self.assertIs(hardware.speed_verdict({"prompt_tokens": 1100, "prompt_eval_ms": 6300})[0], True)
        self.assertIs(hardware.speed_verdict({"gen_tokens": 452, "gen_ms": 26000})[0], True)
        # either one slow is enough
        self.assertIs(hardware.speed_verdict({"prompt_tokens": 1100, "prompt_eval_ms": 150,
                                              "gen_tokens": 100, "gen_ms": 20000})[0], True)

    def test_too_short_to_judge(self):
        self.assertEqual(hardware.speed_verdict(None), (None, ""))
        self.assertEqual(hardware.speed_verdict({"prompt_tokens": 120, "prompt_eval_ms": 900,
                                                 "gen_tokens": 8, "gen_ms": 2000}), (None, ""))


class TestFullPowerOnAGuessIsSaid(unittest.TestCase):
    def test_status_line(self):
        from types import SimpleNamespace
        from ui.main_window import MainWindow
        said = []
        w = SimpleNamespace(_say=lambda t, ms=0: said.append(t), _apply_power_limits=lambda: None,
                            chat_view=SimpleNamespace(add_note=said.append))
        w.config = SimpleNamespace(power_mode="auto", power_last="full", save=lambda: None)
        pc = Hardware(ram_gb=32, cores=12, arch="x86_64", gpu_name="RTX")
        MainWindow._apply_power(w, *recommend(pc, None), "12 cores")
        self.assertEqual(len(said), 1)
        self.assertIn("Full power — Ollama didn't say", said[0])
        said.clear()
        MainWindow._apply_power(w, *recommend(pc, True), "12 cores")   # Ollama says: nothing to add
        self.assertEqual(said, [])


class TestSlowRepliesAreSaid(unittest.TestCase):
    """MainWindow._gpu_measured on a stand-in window (no Qt needed for its logic)."""

    def window(self, mode="auto", low=False):
        from types import SimpleNamespace
        w = SimpleNamespace(said=[], applied=[])
        w.config = SimpleNamespace(power_mode=mode, low_power_active=low, power_slow_seen=False,
                                   hardware_summary="12 cores")
        w._say = lambda text, ms=0: w.said.append(text)
        w._apply_power = lambda choice, why, summary, tell=True: w.applied.append((choice, why))
        return w

    def measure(self, w, share, slow, how="reading 180 tokens a second"):
        from ui.main_window import MainWindow
        MainWindow._gpu_measured(w, share, slow, how)

    def test_ollama_silent_two_slow_replies_go_low_power(self):
        w = self.window()
        self.measure(w, -1.0, 1)
        self.assertEqual(w.applied, [])                     # one could be a fluke
        self.measure(w, -1.0, 1)
        self.assertEqual(w.applied[0][0], "low")
        self.assertIn("processor speed (reading 180 tokens a second)", w.applied[0][1])
        self.assertTrue(w.config.power_slow_seen)           # remembered for the next start
        self.measure(w, -1.0, 1)
        self.assertEqual(len(w.applied), 1)                 # said once

    def test_a_quick_reply_resets_the_count(self):
        w = self.window()
        for slow in (1, 0, 1):
            self.measure(w, -1.0, slow)
        self.assertEqual(w.applied, [])

    def test_chosen_full_power_is_told_not_changed(self):
        w = self.window(mode="full")
        self.measure(w, -1.0, 1)
        self.measure(w, -1.0, 1)
        self.assertEqual(w.applied, [])
        self.assertTrue(any("Low power" in s for s in w.said))

    def test_all_on_the_card_is_never_called_slow(self):
        w = self.window()
        self.measure(w, 1.0, 1)
        self.measure(w, 1.0, 1)
        self.assertEqual((w.applied, w.said), ([], []))

    def test_partly_off_the_card_is_said_once(self):
        w = self.window()
        self.measure(w, 0.6, -1)
        self.measure(w, 0.6, -1)
        self.assertEqual(len(w.said), 1)
        self.assertIn("Only 60%", w.said[0])
        self.measure(w, 1.0, -1)
        self.assertIn("back on the graphics card", w.said[-1])

    def test_summary_reads_plainly(self):
        self.assertEqual(Hardware(16, 8, "aarch64").summary(), "8 cores · 16 GB memory · ARM processor · no graphics card found")

    def test_detect_runs_here(self):
        hw = hardware.detect()
        self.assertGreater(hw.cores, 0)


class TestLowPowerEffects(unittest.TestCase):
    def test_runtime_flag_is_not_saved(self):
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(cfgmod, "CONFIG_PATH", os.path.join(t, "config.json")):
            c = Config()
            c.low_power_active = True
            c.power_last = "low"
            c.save()
            data = json.load(open(os.path.join(t, "config.json")))
            self.assertNotIn("low_power_active", data)
            back = Config.load()
            self.assertTrue(back.low_power_active)               # last time's choice until re-checked
            back.power_mode = "full"
            back.__post_init__()
            self.assertFalse(back.low_power_active)

    def test_low_power_skips_the_request_step_and_trims(self):
        from tests.test_librarian import FakeLLM
        from core.you.memory import Memory
        from core.library.rag import KnowledgeBase
        from core.answers.pipeline import QueryPipeline
        from core.you.tabs import TabManager
        llm = FakeLLM()
        llm.config.low_power_active = True
        pipe = QueryPipeline(Memory(), KnowledgeBase(), llm)
        tab = TabManager().get_tab("survival")
        q = "why does boiling make water safe"          # an explaining question uses the librarian
        pipe.prepare_knowledge(tab, q, pipe.route(q, "survival"))
        models = [m for m, _, _ in llm.calls]
        self.assertEqual(models, [llm.config.librarian_model])     # no speaker request step
        self.assertLess(len(llm.calls[0][2].split()), 330)         # librarian reads less


if __name__ == "__main__":
    unittest.main()
