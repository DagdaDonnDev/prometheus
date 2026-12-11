"""
The AI using the app (roadmap item 6): plain commands caught by fixed patterns —
reading tools answer at once, writing tools save with Undo, and ordinary
messages are left alone.
"""
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from core.ai import app_tools as at
from core.you.journal import Journal
from core.you.people import People


class _Loc:
    def __init__(self, name, lat, lon):
        self.name, self.lat, self.lon = name, lat, lon


class _Engine:
    def search_locations(self, name, limit=1, near=None):
        return [_Loc("Errigal", 55.0337, -8.1133)] if "errigal" in name.lower() else []

    def nearby_landmarks(self, lat, lon, km, limit):
        return [{"name": "Peak", "kind": "summit", "what": "peak", "km": 1.0, "toward": "north"},
                {"name": "Tobar Spring", "kind": "water", "what": "spring", "km": 0.4, "toward": "south-west"}]


class _Spots:
    def __init__(self):
        self.saved = {}

    def add(self, name, lat, lon, kind="flag", note=""):
        self.saved[len(self.saved) + 1] = (name, lat, lon)
        return len(self.saved)

    def delete(self, wid):
        self.saved.pop(wid, None)


class TestTools(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.people = People(self.dir / "people")
        self.journal = Journal(self.dir / "journal.sqlite")
        self.spots = _Spots()
        self.ctx = at.AppContext(where=lambda: (55.0, -8.0), map_engine=_Engine(), people=self.people,
                                 journal=self.journal, waypoints=self.spots, day=lambda: 7,
                                 place=lambda: "Camp", weather=lambda: "dry",
                                 now=lambda: datetime(2026, 12, 8, 13, 0, tzinfo=timezone.utc))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def say(self, text):
        r = at.handle(text, self.ctx)
        return r.reply if r else None

    def test_sums_and_units(self):
        self.assertEqual(self.say("what's 12 x 7"), "12 x 7 = 84")
        self.assertEqual(self.say("15% of 200"), "15% of 200 = 30")
        self.assertEqual(self.say("(3+4)*2?"), "(3+4)×2 = 14")
        self.assertEqual(self.say("convert 5 miles to km"), "5 mile = 8.0467 km")
        self.assertEqual(self.say("how many cups in a litre?"), "1 l = 4.2268 cup")
        self.assertEqual(self.say("convert 100 f to c"), "100 °F = 37.7778 °C")

    def test_sky_and_map(self):
        self.assertIn("Sunrise", self.say("when's sunset?"))
        self.assertIn("lit", self.say("what's the moon phase tonight"))
        self.assertIn("Errigal:", self.say("how far is Errigal?"))
        self.assertIn("bearing", self.say("which way is errigal"))
        self.assertEqual(self.say("how far is Atlantis?"), "I can't find \"Atlantis\" on the map.")
        self.assertEqual(self.say("where's the nearest water"),
                         "The nearest water on the map: Tobar Spring (spring), 400 m south-west.")
        self.ctx.where = lambda: None
        self.assertEqual(self.say("how far is Errigal?"), at.NO_PLACE)

    def test_stars(self):
        self.ctx.now = lambda: datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
        self.assertTrue(self.say("what's in the sky?").startswith("Up now:"))
        self.assertIn("North Star", self.say("how do I find north by the stars"))
        self.assertIsNotNone(self.say("which planets are up?"))

    def test_people_notes_with_undo(self):
        self.people.add("John", "brother")
        r = at.handle("take note that John's carrying capacity is 80 kg", self.ctx)
        self.assertEqual(r.reply, "Saved to John's card: carrying capacity — 80 kg.")
        self.assertTrue(r.wrote)
        self.assertEqual(self.people.get("John").get("carrying capacity"), "80 kg")
        self.assertEqual(r.undo(), "Undone — John's card is as it was.")
        self.assertEqual(self.people.get("John").get("carrying capacity"), "")
        at.handle("note that john is allergic to penicillin", self.ctx)
        at.handle("remember that John has a bad knee", self.ctx)
        john = self.people.get("John")
        self.assertEqual(john.get("allergies"), ["penicillin"])
        self.assertIn("has a bad knee", john.notes)

    def test_no_card_offers_to_make_one(self):
        r = at.handle("note that Mary's blood type is O+", self.ctx)
        self.assertEqual(r.reply, "There's no card for Mary yet.")
        self.assertIsNone(self.people.get("Mary"))
        label, make = r.offer
        done = make()
        self.assertEqual(done.reply, "Made Mary's card. Saved: blood type — O+.")
        self.assertEqual(self.people.get("Mary").get("blood type"), "O+")
        done.undo()
        self.assertIsNone(self.people.get("Mary"))                     # the card made for it goes too

    def test_journal_and_waypoint_with_undo(self):
        r = at.handle("log that we found a spring by the old mill", self.ctx)
        self.assertTrue(r.reply.startswith("Logged in your journal"))
        e = self.journal.newest()
        self.assertEqual((e.text, e.day, e.place, e.weather), ("We found a spring by the old mill.", 7, "Camp", "dry"))
        r.undo()
        self.assertEqual(self.journal.count(), 0)
        r = at.handle("save this spot as camp", self.ctx)
        self.assertEqual(self.spots.saved[1], ("Camp", 55.0, -8.0))
        r.undo()
        self.assertEqual(self.spots.saved, {})

    def test_ordinary_messages_are_left_alone(self):
        for text in ("how do I purify water?", "we're 2-3 people here", "tell me about the moon landing",
                     "remember that time we went fishing", "note that the water is boiling",
                     "I'd like to log some firewood", "what's the story of it?", "hello", "12",
                     "calculate the voltage drop over 15 m of wire"):
            self.assertIsNone(at.handle(text, self.ctx), text)


if __name__ == "__main__":
    unittest.main()


class TestSayThis(unittest.TestCase):
    """Owner, 2026-12-11: the PDA asked to say a game line added its own and looped."""

    def test_quoted_lines_are_said_exactly(self):
        from core.ai.app_tools import handle, AppContext
        r = handle('say ""Emergency, starvation imminent. Seek calorie intake immediately." "', AppContext())
        self.assertEqual((r.kind, r.reply), ("say", "Emergency, starvation imminent. Seek calorie intake immediately."))
        r = handle('say "Hello there" and "Insufficient data."', AppContext())
        self.assertEqual(r.reply, "Hello there\nInsufficient data.")
        self.assertEqual(handle("can you say 'Welcome back, pilot'", AppContext()).reply, "Welcome back, pilot")

    def test_say_without_quotes_is_a_normal_message(self):
        from core.ai.app_tools import handle, AppContext
        for text in ("say hello to my mum", 'say what you think about "Halo"', "say it's fine",
                     'what does "lye" mean'):
            self.assertIsNone(handle(text, AppContext()), text)
