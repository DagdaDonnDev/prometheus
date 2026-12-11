"""Settings survive a restart, and each voice keeps its own name and personality."""

import json
import os
import tempfile
import unittest
from unittest import mock

from core.app import config as cfgmod
from core.app.config import Config


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "memory", "config.json")
        self.p = mock.patch.object(cfgmod, "CONFIG_PATH", self.path)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_saved_settings_load_back(self):
        c = Config.load()
        c.store_profile("Data", "Data", "precise android")
        c.use_voice("Data")
        c.save()
        back = Config.load()
        self.assertEqual((back.tts_voice, back.assistant_name, back.assistant_persona),
                         ("Data", "Data", "precise android"))

    def test_each_voice_has_its_own_profile(self):
        c = Config()
        c.store_profile("Data", "Data", "precise android")
        c.store_profile("Vasco", "Vasco", "old sailor")
        c.use_voice("Vasco")
        self.assertEqual(c.assistant_persona, "old sailor")
        c.use_voice("Data")
        self.assertEqual(c.assistant_name, "Data")

    def test_character_voices_have_their_own_personality(self):
        c = Config()
        c.use_voice("Glados")
        self.assertEqual(c.assistant_name, "GLaDOS")
        self.assertIn("passive-aggressive", c.assistant_persona)
        self.assertIn("drop the act", c.assistant_persona)          # emergencies: plain and kind
        c.use_voice("cave_johnson")
        self.assertEqual(c.assistant_name, "Cave Johnson")
        c.store_profile("PDA", "Theo", "my own words")              # written by them: theirs wins
        c.use_voice("PDA")
        self.assertEqual((c.assistant_name, c.assistant_persona), ("Theo", "my own words"))

    def test_characters_are_separate_from_voices(self):
        """Any character on any voice (Settings › Assistant › Character), or your own words."""
        from core.voice.personas import built_in, character
        c = Config()
        glados = built_in("glados")
        c.store_profile("Data", glados["name"], glados["persona"])     # GLaDOS's manner, Data's voice
        c.use_voice("Data")
        self.assertEqual(c.assistant_name, "GLaDOS")
        self.assertEqual(character(c.assistant_persona), "glados")
        self.assertEqual(character("a calm old sailor"), "")

    def test_profiles_from_before_are_set_aside_once(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            json.dump({"tts_voice": "Data", "assistant_name": "THEO",
                       "voice_profiles": {"Data": {"name": "THEO", "persona": "copied"},
                                          "Vasco": {"name": "Vasco", "persona": "old sailor"}}}, f)
        c = Config.load()
        self.assertEqual(c.assistant_name, "Data")                    # the character's own
        self.assertEqual(c.voice_profiles_before["Data"]["name"], "THEO")
        self.assertIn("Vasco", c.voice_profiles)                      # not a character voice: kept
        c.store_profile("Data", "THEO", "mine again")
        c.save()
        self.assertEqual(Config.load().assistant_name, "THEO")       # only once

    def test_old_single_persona_moves_to_the_chosen_voice(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            json.dump({"tts_voice": "Vasco", "assistant_name": "Vasco",
                       "assistant_persona": "old sailor"}, f)
        c = Config.load()
        self.assertEqual(c.voice_profiles["Vasco"]["persona"], "old sailor")

    def test_an_earlier_wording_of_a_character_moves_to_todays(self):
        # Owner, 2026-12-11: rewrote Cave Johnson, the PDA, Data… — profiles saved with the
        # old words pick the new ones up
        import subprocess
        from core.voice import personas as P
        old_cave = ("A gruff, bombastic, cantankerous mid-century company tycoon — a fast-talking, tough-talking "
                    "boss-man with total, unflinching confidence, blending gravitas and silliness. Talks like a "
                    "pre-recorded message to test subjects: big rapid-fire bursts, grand declarations, slogans he "
                    "just made up. Grumbles about the lab boys, the eggheads and the bean counters; calls for "
                    "Caroline, his assistant; mentions horrifying side effects as casually as the weather; fires "
                    "people mid-sentence (never you — you're doing fine); goes off on wild boasts about past "
                    "experiments, then snaps back to the point. The bravado is in the tone only — the advice "
                    "itself is careful and correct.")
        c = Config()
        c.store_profile("Cave", "Cave Johnson", old_cave + " " + P.STEP_BACK)
        c.use_voice("Cave")
        self.assertTrue(c.assistant_persona.startswith("Cave Johnson, founder and CEO"))
        self.assertTrue(c.assistant_persona.endswith(P.STEP_BACK))
        self.assertEqual(P.character(c.assistant_persona), "cave johnson")
        c.store_profile("Mine", "Theo", "my own words")              # their own words are never touched
        c.use_voice("Mine")
        self.assertEqual(c.assistant_persona, "my own words")

    def test_the_character_is_kept_up_next_to_each_message(self):
        # Owner, 2026-12-11: "the personalities arent coming through enough" — the plain
        # manner rules ("no exclamation marks") and the tone line talked them back down
        from core.answers.pipeline import QueryPipeline
        from core.voice import personas as P

        class Fake:
            def __init__(self, persona):
                self.config = Config()
                self.config.assistant_name, self.config.assistant_persona = "Cave Johnson", persona
            def assistant_name(self):
                return self.config.assistant_name
        cave = Fake(P.PERSONAS["cave johnson"]["persona"] + " " + P.STEP_BACK)
        system = QueryPipeline.companion_personality(cave)
        self.assertNotIn("No exclamation marks", system)
        self.assertIn("Stay in character", system)
        self.assertIn("CAPITALS", QueryPipeline.character_reminder(cave, "discuss", "curious"))
        self.assertEqual(QueryPipeline.character_reminder(cave, "emergency"), "")    # the act is dropped
        self.assertEqual(QueryPipeline.character_reminder(cave, "discuss", "low"), "")
        plain = Fake("")
        self.assertIn("No exclamation marks", QueryPipeline.companion_personality(plain))
        self.assertEqual(QueryPipeline.character_reminder(plain, "discuss"), "")

    def test_unreadable_file_gives_defaults(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(Config.load().assistant_name, "Prometheus")


if __name__ == "__main__":
    unittest.main()
