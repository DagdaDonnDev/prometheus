"""
People cards → skills bank (owner's spec, 2026-12-11): certifications, languages, tools,
clearance, emergency contact, availability on each card; "who knows X?"; team skills at
a glance; old cards still read; Obsidian frontmatter lists and plain values.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from core.you.people import People, Person, sync_vault, wants_skills, skill_asked

OLD_CARD = """---
name: John
relation: brother
skills:
  - carpentry
allergies:
  - penicillin
carrying capacity: 80 kg
---
Bad knee.
"""


class TestCards(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.people = People(self.d / "people")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_an_old_card_still_reads_and_gains_the_new_fields(self):
        p = Person.from_text(OLD_CARD)
        self.assertEqual((p.get("certifications"), p.get("languages"), p.get("tools")), ([], [], []))
        self.assertEqual((p.get("clearance"), p.get("availability"), p.get("emergency contact")), ("", "", ""))
        self.assertEqual(p.get("skills"), ["carpentry"])
        text = p.to_text()
        self.assertIn("certifications: []", text)             # there to fill in, in Obsidian
        self.assertIn("emergency contact:", text)
        self.assertIn("Bad knee.", text)

    def test_lists_and_plain_values_in_the_frontmatter(self):
        self.people.add("Mary")
        for key, value in (("certifications", "First Aid Level 2"), ("certifications", "Forklift License"),
                           ("languages", "Spanish (fluent)"), ("languages", "spanish (fluent)"),
                           ("tools", "Table saw"), ("clearance", "Level 1"), ("availability", "Weekdays 9-5"),
                           ("emergency_contact", "Tom 087 123 4567")):
            self.people.set_field("Mary", key, value)
        text = self.people.path_for("Mary").read_text(encoding="utf-8")
        self.assertIn("certifications:\n  - First Aid Level 2\n  - Forklift License", text)
        self.assertIn("languages:\n  - Spanish (fluent)\n", text)              # the same twice: once
        self.assertIn("clearance: Level 1", text)
        self.assertIn("emergency contact: Tom 087 123 4567", text)              # emergency_contact read too
        back = Person.from_text(text)
        self.assertEqual(back.get("tools"), ["Table saw"])
        self.assertEqual(back.get("availability"), "Weekdays 9-5")

    def test_who_knows(self):
        self.people.add("John")
        self.people.set_field("John", "certifications", "First Aid Level 2")
        self.people.set_field("John", "languages", "Spanish (fluent)")
        self.people.add("Mary")
        self.people.set_field("Mary", "certifications", "First Aid")
        self.people.set_field("Mary", "tools", "Forklift")
        self.assertEqual([p.name for p in self.people.search_skills("first aid")], ["John", "Mary"])
        self.assertEqual([p.name for p in self.people.search_skills("who speaks Spanish?")], ["John"])
        self.assertEqual([p.name for p in self.people.search_skills("forklifts")], ["Mary"])
        self.assertEqual(self.people.search_skills("welding"), [])
        self.assertEqual(self.people.team_skills(), [("First Aid", 2), ("Forklift", 1), ("Spanish", 1)])

    def test_the_answer_gets_who_has_it(self):
        self.people.add("John")
        self.people.set_field("John", "languages", "Spanish (fluent)")
        self.people.add("Mary")
        self.people.set_field("Mary", "skills", "welding")
        self.assertTrue(wants_skills("Who speaks Spanish?"))
        self.assertTrue(wants_skills("does anyone know first aid"))
        self.assertFalse(wants_skills("how do I purify water"))
        self.assertEqual(skill_asked("does anyone speak Spanish?"), "Spanish")
        block = self.people.for_prompt("Who speaks Spanish?", False)
        self.assertIn("John — Spanish (fluent)", block)
        self.assertNotIn("Mary", block)
        nobody = self.people.for_prompt("who can drive a truck?", False)
        self.assertIn("Nobody's card lists that", nobody)
        self.assertIn("Mary — skills: welding", nobody)

    def test_obsidian_both_ways(self):
        vault = self.d / "vault"
        self.people.add("John")
        self.people.set_field("John", "languages", "Irish (basic)")
        sync_vault(vault, self.people, self.d / "sync.json")
        copy = vault / "People" / "John.md"
        self.assertIn("languages:\n  - Irish (basic)", copy.read_text(encoding="utf-8"))
        # edited in Obsidian: a language and a contact added
        text = copy.read_text(encoding="utf-8").replace("  - Irish (basic)", "  - Irish (basic)\n  - French")
        text = text.replace("emergency contact:", "emergency contact: Ann 086 000 0000")
        copy.write_text(text, encoding="utf-8")
        sync_vault(vault, self.people, self.d / "sync.json")
        john = self.people.get("John")
        self.assertEqual(john.get("languages"), ["Irish (basic)", "French"])
        self.assertEqual(john.get("emergency contact"), "Ann 086 000 0000")


class TestAppTools(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.people = People(self.d)
        self.people.add("John")
        self.people.add("Mary")
        from core.ai.app_tools import AppContext
        self.ctx = AppContext(people=self.people)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def ask(self, text):
        from core.ai.app_tools import handle
        got = handle(text, self.ctx)
        return got.reply if got else None

    def test_noting_and_asking(self):
        self.assertIn("languages — Spanish (fluent)", self.ask("note that John speaks Spanish (fluent)"))
        self.assertIn("certifications — First Aid", self.ask("note that Mary is certified in First Aid"))
        self.assertIn("tools — table saw", self.ask("note that Mary can use a table saw"))
        self.assertIn("emergency contact — Tom 087", self.ask("note that Mary's emergency contact is Tom 087 123"))
        self.assertEqual(self.ask("who speaks spanish?"), "From the people cards: John (Spanish (fluent)).")
        self.assertIn("Mary (First Aid)", self.ask("does anyone know first aid?"))
        self.assertIn("Nobody's people card lists weld", self.ask("who can weld?"))
        self.assertEqual(self.ask("what is Mary's emergency contact?"), "Mary's emergency contact: Tom 087 123.")
        self.assertEqual(self.ask("what is John's clearance?"), "John's card has no clearance yet.")
        self.assertIsNone(self.ask("how do I make soap"))
        self.assertIsNone(self.ask("who are you"))


class TestScreens(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.d = Path(tempfile.mkdtemp())
        self.people = People(self.d)
        self.people.add("John")
        self.people.set_field("John", "languages", "Spanish (fluent)")
        self.people.set_field("John", "certifications", "First Aid Level 2")
        self.people.add("Mary")
        self.people.set_field("Mary", "certifications", "First Aid")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_people_page_search_and_glance(self):
        from ui.panels.people_page import PeoplePage
        page = PeoplePage(self.people)
        self.assertEqual(page._list.count(), 2)
        page._search.setText("Spanish")
        self.assertEqual(page._list.count(), 1)
        self.assertEqual(page._list.item(0).text(), "John — Spanish (fluent)")
        self.assertIn("Spanish (fluent)", page._glance.text())
        self.assertIn("Certifications", page._glance.text())
        page._search.setText("welding")
        self.assertIn("Nobody's card lists", page._list.item(0).text())
        page._search.setText("")
        self.assertEqual(page._list.count(), 2)
        self.assertIn("certifications", page._fields)

    def test_status_team_card(self):
        import core.you.people as people_mod
        from ui.panels.status_page import StatusPage
        from core.you.memory import Memory
        old = people_mod.FOLDER
        people_mod.FOLDER = self.d
        try:
            page = StatusPage(Memory(), lambda: None)
            page._team()
            text = page.cards["team"].lines.text()
        finally:
            people_mod.FOLDER = old
        self.assertIn("First Aid (2 people)", text)
        self.assertIn("Spanish (1 person)", text)


if __name__ == "__main__":
    unittest.main()
