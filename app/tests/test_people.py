"""
People cards (roadmap item 4): one markdown file per person, mirrored to Obsidian
both ways, read by medical answers and by any answer that names someone.
"""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from core.you.people import People, Person, sync_vault


class TestCards(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.people = People(self.dir / "people")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_card_round_trip_as_markdown(self):
        p = self.people.add("John", "brother")
        p.fields.update({"allergies": ["penicillin"], "blood type": "O+", "carrying capacity": "80 kg"})
        p.notes = "Bad knee — no long downhill walks."
        self.people.save(p)
        text = (self.dir / "people" / "John.md").read_text()
        self.assertTrue(text.startswith("---\nname: John\nrelation: brother\n"))
        self.assertIn("allergies:\n  - penicillin", text)
        self.assertIn("blood type: O+", text)
        self.assertTrue(text.rstrip().endswith("Bad knee — no long downhill walks."))
        back = self.people.get("john")                         # any case
        self.assertEqual(back.get("allergies"), ["penicillin"])
        self.assertEqual(back.get("carrying capacity"), "80 kg")
        self.assertEqual(back.notes, p.notes)

    def test_rename_moves_the_file_and_names_stay_unique(self):
        p = self.people.add("Jon")
        p.name = "John"
        self.people.save(p, old_name="Jon")
        self.assertEqual([x.name for x in self.people.all()], ["John"])
        self.assertFalse((self.dir / "people" / "Jon.md").exists())
        self.people.add("Mary")
        with self.assertRaises(ValueError):
            self.people.add("mary")
        m = self.people.get("Mary")
        m.name = "John"
        with self.assertRaises(ValueError):
            self.people.save(m, old_name="Mary")

    def test_set_field_is_what_the_ai_will_use(self):
        self.people.add("John")
        self.people.set_field("john", "carrying_capacity", "80 kg")
        self.people.set_field("John", "skills", "carpentry")
        self.people.set_field("John", "skills", "Carpentry")          # once only
        self.people.set_field("John", "notes", "Snores.")
        p = self.people.get("John")
        self.assertEqual((p.get("carrying capacity"), p.get("skills"), p.notes),
                         ("80 kg", ["carpentry"], "Snores."))
        with self.assertRaises(KeyError):
            self.people.set_field("Nobody", "skills", "x")

    def test_what_answers_get(self):
        j = self.people.add("John", "brother")
        j.fields.update({"allergies": ["penicillin"], "skills": ["carpentry"]})
        self.people.save(j)
        self.people.add("Mary", "sister")
        k = self.people.add("Kate")
        k.fields["medications"] = ["insulin"]
        self.people.save(k)
        medical = self.people.for_prompt("what can I give for an infected cut?", medical=True)
        self.assertIn("John — allergic to penicillin", medical)
        self.assertIn("Kate — takes insulin", medical)
        self.assertNotIn("Mary", medical)                              # nothing medical on her card
        named = self.people.for_prompt("can john build a shelter?", medical=False)
        self.assertIn("John (brother) — allergic to penicillin; skills: carpentry", named)
        self.assertNotIn("Kate", named)
        self.assertEqual(self.people.for_prompt("how do I make soap?", medical=False), "")
        self.assertEqual([p.name for p in self.people.named_in("Johnny and Mary")], ["Mary"])

    def test_obsidian_mirror_both_ways(self):
        vault = self.dir / "vault" / "Prometheus"
        self.people.add("John", "brother")
        self.assertEqual(sync_vault(vault, self.people), [])
        vfile = vault / "People" / "John.md"
        self.assertTrue(vfile.is_file())
        # Edited in Obsidian → comes back
        time.sleep(0.01)
        vfile.write_text(vfile.read_text().replace("relation: brother", "relation: cousin"))
        self.assertEqual(sync_vault(vault, self.people), ["John read back"])
        self.assertEqual(self.people.get("John").get("relation"), "cousin")
        # Made in Obsidian → added; deleted in the app → deleted there too
        (vault / "People" / "Ann.md").write_text("---\nname: Ann\n---\n")
        self.assertIn("Ann added from Obsidian", sync_vault(vault, self.people))
        self.people.delete("Ann")
        sync_vault(vault, self.people)
        self.assertFalse((vault / "People" / "Ann.md").exists())
        # Deleted in Obsidian → removed from the app
        vfile.unlink()
        self.assertIn("John removed (deleted in Obsidian)", sync_vault(vault, self.people))
        self.assertIsNone(self.people.get("John"))

    def test_hand_written_card_is_read(self):
        (self.dir / "people").mkdir(parents=True, exist_ok=True)
        (self.dir / "people" / "Bob.md").write_text("---\nname: Bob\nallergies: nuts, latex\n---\nNotes here")
        bob = self.people.get("Bob")
        self.assertEqual(bob.get("allergies"), ["nuts", "latex"])
        self.assertEqual(bob.notes, "Notes here")


class TestPage(unittest.TestCase):
    def test_edits_save_to_the_file(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from ui.panels.people_page import PeoplePage
        d = Path(tempfile.mkdtemp())
        people = People(d / "people")
        page = PeoplePage(people)
        self.assertTrue(page._card.isHidden())                         # nobody yet
        people.add("John")
        page.refresh()
        page._fields["allergies"].setText("penicillin, nuts")
        page._fields["blood type"].setCurrentText("O-")
        page._save()
        john = people.get("John")
        self.assertEqual(john.get("allergies"), ["penicillin", "nuts"])
        self.assertEqual(john.get("blood type"), "O-")
        page._name.setText("Johnny")
        page._save()
        self.assertEqual([p.name for p in people.all()], ["Johnny"])
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class TestInAnswers(unittest.TestCase):
    """The cards reach the prompt: medical questions and anyone named."""

    def test_medical_answer_and_companion_read_the_cards(self):
        from unittest import mock
        from tests.test_librarian import FakeLLM
        from core.you.memory import Memory
        from core.library.rag import KnowledgeBase
        from core.answers.pipeline import QueryPipeline
        from core.you.tabs import TabManager
        import core.you.people as people_mod
        d = Path(tempfile.mkdtemp())
        people = People(d / "people")
        j = people.add("John", "brother")
        j.fields["allergies"] = ["penicillin"]
        people.save(j)
        with mock.patch.object(people_mod, "FOLDER", d / "people"):
            pipe = QueryPipeline(Memory(), KnowledgeBase(), FakeLLM())
            q = "what antibiotic for an infected cut?"
            out = pipe.prepare_knowledge(TabManager().get_tab("medical"), q, pipe.route(q, "medical"))
            self.assertIn("John — allergic to penicillin", out.full_prompt)
            q = "is john good at building?"
            out = pipe.prepare_knowledge(TabManager().get_tab("prometheus"), q, pipe.route(q, "prometheus"))
            self.assertIn("John (brother)", out.full_prompt)
            q = "how do I make soap?"
            out = pipe.prepare_knowledge(TabManager().get_tab("chemistry"), q, pipe.route(q, "chemistry"))
            self.assertNotIn("John", out.full_prompt)
        shutil.rmtree(d, ignore_errors=True)
