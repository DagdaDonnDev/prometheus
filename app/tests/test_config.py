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

    def test_a_saved_wording_moves_to_the_current_one(self):
        # Owner, 2026-12-11: the day's rewritten characters were reverted ("its just bullshit"); a profile
        # saved with one of them goes back to the current wording, and Jarvis never says to ignore advice
        from core.voice import personas as P
        todays_cave = ("Cave Johnson, founder and CEO of Aperture Science. Talk exactly like him: fast, loud, "
                       "aggressive enthusiasm and zero chill.")
        self.assertEqual(P.updated(todays_cave), todays_cave)          # not a saved wording: left alone
        for key, p in P.PERSONAS.items():
            c = Config()
            c.store_profile("V", p["name"], p["persona"] + " " + P.STEP_BACK)
            c.use_voice("V")
            self.assertEqual(P.character(c.assistant_persona), key)
        self.assertNotIn("ignore", P.PERSONAS["jarvis"]["persona"])
        self.assertIn("no sensors", P.PERSONAS["jarvis"]["persona"])
        c = Config()
        c.store_profile("Mine", "Theo", "my own words")              # their own words are never touched
        c.use_voice("Mine")
        self.assertEqual(c.assistant_persona, "my own words")

    def test_the_character_is_kept_up_next_to_each_message(self):
        # Owner, 2026-12-11: "the personalities arent coming through enough" — the plain manner rules
        # ("no exclamation marks") and the tone line talked them back down. Then: "the personalities did
        # mostly work" — kept, with no example lines (they were copied word for word)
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
        for key, p in P.PERSONAS.items():
            self.assertNotIn("for example", p["persona"], key)

    def test_unreadable_file_gives_defaults(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            f.write("{not json")
        self.assertEqual(Config.load().assistant_name, "Prometheus")


if __name__ == "__main__":
    unittest.main()
