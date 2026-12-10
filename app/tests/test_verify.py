"""High-risk answers checked against the passages they came from (core/answers/verify)."""

import unittest
from fractions import Fraction

from core.answers import verify

BOOK = ("Purify water: add 2 drops of unscented household bleach per litre of clear water, stir and wait "
        "30 minutes. Double the dose if the water is cloudy. Bring water to a rolling boil for 1 minute; "
        "above 2,000 m boil for 3 minutes.")
ANSWER = """To make water safe:
1. Add 2 drops of bleach per litre and wait 30 minutes.
2. Boil it for at least 10 minutes to be safe.
3. Iodine tablets work too: one tablet per litre for 15 minutes.
Stay calm and keep warm."""


class TestVerify(unittest.TestCase):
    def test_who_gets_checked(self):
        self.assertTrue(verify.high_risk("medical", "explain", "what is a fever"))
        self.assertTrue(verify.high_risk("survival", "emergency", "help"))
        self.assertTrue(verify.high_risk("survival", "procedure", "how do I purify water"))
        self.assertTrue(verify.high_risk("prometheus", "chat_neutral", "can I eat these mushrooms?"))
        self.assertFalse(verify.high_risk("build", "procedure", "how do I build a log shelter"))
        self.assertFalse(verify.high_risk("prometheus", "chat_neutral", "tell me about Halo"))

    def test_numbers(self):
        self.assertEqual(set(verify.numbers("½ cup, 1/2 cup, 0.5 l")), {Fraction(1, 2)})
        self.assertEqual(verify.numbers("above 2,000 m"), [Fraction(2000)])

    def test_word_check(self):
        risky = verify.claims(ANSWER)
        self.assertNotIn("Stay calm and keep warm.", risky)        # nothing that could hurt
        got = verify.check(ANSWER, [BOOK])
        self.assertEqual(got.unsupported, ["Boil it for at least 10 minutes to be safe.",
                                           "Iodine tablets work too: one tablet per litre for 15 minutes."])
        self.assertIn("Not in your books", got.note())

    def test_librarian_clears_a_fair_rewording(self):
        asked = []

        def librarian(system, prompt):
            asked.append(prompt)
            return "1 NO\n2 YES"
        got = verify.check(ANSWER, [BOOK], librarian)
        self.assertEqual(len(asked), 1)                               # one call for all of them
        self.assertEqual(got.unsupported, ["Boil it for at least 10 minutes to be safe."])
        self.assertEqual(got.confirmed_by_model, 1)

    def test_numbers_in_words(self):
        risky = verify.claims("Add two drops per litre and leave it half an hour. Keep one person on watch.")
        self.assertEqual(risky, ["Add two drops per litre and leave it half an hour."])
        self.assertTrue(verify.supported("Add two drops of bleach per litre of water.", [BOOK]))

    def test_no_passages(self):
        got = verify.check("Take 400 mg of ibuprofen every 4 hours.", [])
        self.assertTrue(got.no_sources)
        self.assertIn("own memory", got.note())
        self.assertEqual(verify.check("I hope you feel better soon.", []).note(), "")

    def test_all_backed_up(self):
        good = "Add 2 drops of bleach per litre of water and wait 30 minutes. Boil water for 1 minute."
        self.assertEqual(verify.check(good, [BOOK]).note(), "")


if __name__ == "__main__":
    unittest.main()
