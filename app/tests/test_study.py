"""
Study a topic while online (owner, 2026-12-09): pages read through the wiki API,
notes that keep only what the page says, linked to each other, an index per topic,
a copy in the vault, carrying on next time, and the code writer using them.
"""
import json
import shutil
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from core.library import study

POINTERS = ("A pointer in C holds the memory address of another variable. " * 12 +
            "\n\n== Declaring pointers ==\nDeclare a pointer with an asterisk: int *p. "
            "Initialise every pointer before use; an uninitialised pointer points anywhere. " * 8 +
            "\n\n== Pointer arithmetic ==\nAdding one to a pointer moves it by the size of the type it points to. " * 6 +
            "\n\n== See also ==\nArrays\n")
ARRAYS = ("An array in C is a block of elements of one type stored next to each other in memory. "
          "The array name decays to a pointer to its first element. " * 14)
GARDEN = "Gardening is growing plants. Soil, water and sun matter. " * 30

PAGES = {
    "wikibooks": {
        "C Programming/Pointers": (POINTERS, ["C Programming/Arrays", "Gardening", "Help:Contents"]),
        "C Programming/Arrays": (ARRAYS, ["C Programming/Pointers"]),
        "C Programming/Stub": ("C pointer stub.", []),
    },
    "wikipedia": {
        "Gardening": (GARDEN, []),
    },
}


def fake_fetch(calls):
    def fetch(url):
        calls.append(url)
        host = urllib.parse.urlparse(url).netloc
        wiki = "wikibooks" if "wikibooks" in host else "wikipedia"
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        if q.get("list") == "search":
            return {"query": {"search": [{"title": t, "snippet": " ".join(PAGES[wiki][t][0].split()[:12])}
                                         for t in PAGES[wiki]]}}
        title = q["titles"]
        if title not in PAGES[wiki]:
            return {"query": {"pages": [{"title": title, "missing": True}]}}
        text, links = PAGES[wiki][title]
        return {"query": {"pages": [{"title": title, "extract": text, "fullurl": f"https://{host}/wiki/{title}",
                                     "links": [{"title": l} for l in links]}]}}
    return fetch


def fake_model(system, prompt):
    page = prompt.split("Page: ", 1)[1].split("\n", 1)[0]
    return (f"IN SHORT: {page} is about pointers and memory addresses in C.\n"
            "KEY IDEAS:\n- A pointer holds the memory address of another variable.\n"
            "- Pointers were invented on Mars in 1802 by squirrels.\n"
            "RULES OF THUMB:\n- Initialise every pointer before use.\n"
            "EXAMPLE:\n```c\nint x = 1;\nint *p = &x;\n```\n"
            "WATCH OUT:\n- An uninitialised pointer points anywhere.\n")


class TestStudyRun(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.calls = []
        study.PAUSE = 0
        self.vault = self.d / "vault"
        self.vault.mkdir()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _run(self, topic="C pointers", **kw):
        s = study.Study(topic, fake_model, minutes=5, fetch=fake_fetch(self.calls), shelf=self.d / "study",
                        state_path=self.d / "state.json", vault=self.vault, run_code=lambda l, c: "",
                        suggested=False, **kw)
        return s.run()

    def test_reads_writes_links_and_indexes(self):
        p = self._run()
        pages = study.topic_dir(self.d / "study", "C pointers")                         # the subject's own folder
        names = sorted(f.name for f in pages.glob("*.md"))
        self.assertEqual(names, ["C Programming - Arrays.md", "C Programming - Pointers.md",
                                 "C pointers (index).md"])
        self.assertEqual(p.read, 2)
        self.assertGreaterEqual(p.skipped, 1)                          # the stub (too short)
        note = (pages / "C Programming - Pointers.md").read_text(encoding="utf-8")
        self.assertIn("A pointer holds the memory address", note)
        self.assertNotIn("Mars", note)                                 # the page doesn't say that
        self.assertIn("```c\nint x = 1;", note)
        self.assertIn("source: https://en.wikibooks.org/wiki/C Programming/Pointers", note)
        self.assertIn("## Related\n[[C Programming - Arrays]]", note)  # linked to each other
        self.assertIn("[[C Programming - Pointers]]", (pages / "C Programming - Arrays.md").read_text())
        index = (pages / "C pointers (index).md").read_text(encoding="utf-8")
        self.assertIn("## C Programming (Wikibooks)\n- [[C Programming - Arrays]]\n- [[C Programming - Pointers]]", index)
        self.assertIn("C-style procedural", index)                     # a coding topic says how code is written
        self.assertTrue((study.topic_dir(self.vault / "Prometheus" / "Study", "C pointers") / "C Programming - Pointers.md").exists())
        self.assertTrue((study.topic_dir(self.vault / "Prometheus" / "Study", "C pointers") / "C pointers (index).md").exists())
        self.assertFalse(any("Help%3AContents" in c or "Help:Contents" in c for c in self.calls))
        self.assertFalse(any("Gardening" in c and "titles=" in c for c in self.calls))   # off topic: never read

    def test_carries_on_and_doesnt_read_twice(self):
        self._run()
        read_before = [c for c in self.calls if "titles=" in c]
        self.calls.clear()
        p = self._run()
        self.assertEqual([c for c in self.calls if "titles=" in c], [])    # nothing new to read
        self.assertEqual(p.read, 0)
        listed = study.topics(self.d / "state.json")
        self.assertEqual(listed[0]["topic"], "C pointers")
        self.assertEqual(listed[0]["pages"], 2)
        self.assertTrue(read_before)

    def test_stops_when_asked(self):
        s = study.Study("C pointers", fake_model, minutes=5, fetch=fake_fetch(self.calls),
                        shelf=self.d / "study", state_path=self.d / "state.json", run_code=lambda l, c: "",
                        suggested=False)
        s.stop()
        self.assertEqual(s.run().read, 0)

    def test_no_connection_says_so(self):
        said = []

        def offline(url):
            raise OSError("no route to host")
        s = study.Study("C pointers", fake_model, minutes=5, fetch=offline, shelf=self.d / "study",
                        state_path=self.d / "state.json", progress=lambda t, p: said.append(t),
                        fetch_text=offline)
        self.assertEqual(s.run().read, 0)
        self.assertTrue(any("Couldn't search" in t for t in said))


BOOK = "https://book.example/physics/"
SITE = {
    "https://book.example/robots.txt": "User-agent: *\nDisallow: /physics/secret.html\n",
    BOOK: ("<html><head><title>Physics - Free Book</title></head><body><nav><a href='/about'>About</a>"
           "menu words here</nav><h1>University Physics</h1><p>" + "Physics studies matter and energy. " * 30 +
           "</p><a href='kinematics.html'>Kinematics</a> <a href='secret.html'>Secret</a> "
           "<a href='https://other.example/x'>Elsewhere</a> <a href='/shop/'>Shop</a></body></html>"),
    BOOK + "kinematics.html": ("<html><body><h1>Kinematics</h1><h2>Velocity</h2><p>" +
                               "Velocity is the rate of change of position with time. " * 25 +
                               "</p><pre>v = d / t\n  units: m/s</pre></body></html>"),
    BOOK + "secret.html": "<html><body><h1>Secret</h1>" + "<p>hidden page</p>" * 50 + "</body></html>",
}


class TestWebsites(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        study.PAUSE = 0
        self.asked = []

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def fetch_text(self, url):
        self.asked.append(url)
        if url not in SITE:
            raise OSError("404")
        return SITE[url]

    def test_a_site_page_as_text(self):
        site = study.Site(BOOK, self.fetch_text)
        page = site.page(BOOK + "kinematics.html")
        self.assertEqual(page["title"], "Kinematics")
        self.assertIn("== Velocity ==", page["text"])
        self.assertIn("v = d / t\n  units: m/s", page["text"])        # code and formulas keep their lines
        start = site.page(BOOK)
        self.assertEqual(start["title"], "University Physics")
        self.assertNotIn("menu words", start["text"])                   # the site's menu isn't the book
        self.assertEqual(start["links"], [BOOK + "kinematics.html", BOOK + "secret.html"])  # only inside the book
        self.assertIsNone(site.page(BOOK + "secret.html"))              # robots.txt says no

    def test_sites_and_wikis_take_turns(self):
        calls = []
        s = study.Study("physics", fake_model, minutes=5, fetch=fake_fetch(calls), fetch_text=self.fetch_text,
                        sites=[BOOK], suggested=False, shelf=self.d / "study", state_path=self.d / "s.json",
                        run_code=lambda l, c: "")
        s.run()
        names = sorted(f.stem for f in (study.topic_dir(self.d / "study", "physics")).glob("*.md"))
        self.assertIn("Kinematics", names)                 # a chapter that never says "physics" is still read
        self.assertIn("University Physics", names)
        self.assertNotIn(BOOK + "secret.html", self.asked)
        note = (study.topic_dir(self.d / "study", "physics") / "University Physics.md").read_text(encoding="utf-8")
        self.assertIn("licence: as on book.example", note)
        self.assertIn("[[Kinematics]]", note)               # linked like the wiki notes
        index = (study.topic_dir(self.d / "study", "physics") / "physics (index).md").read_text(encoding="utf-8")
        self.assertIn("## book.example", index)

    def test_suggested_textbooks_by_subject(self):
        self.assertIn("https://docs.python.org/3/tutorial/index.html", study.suggested_sites("Python"))
        self.assertTrue(any("libretexts" in u for u in study.suggested_sites("university physics")))
        self.assertEqual(study.suggested_sites("tanning hides"), [])


def quiz_model(system, prompt):
    """A stand-in model: writes quizzes, knows nothing alone, answers from the notes it's given."""
    if "exam questions" in system:
        return ("Q: What does a pointer hold?\nA: A pointer holds the memory address of another variable.\n"
                "Q: What should you do before using a pointer?\nA: Initialise every pointer before use.")
    if "from what you know" in system:
        return "I don't know."
    if "study notes below" in system:
        if "memory address" in prompt and "pointer hold" in prompt:
            return "It holds the memory address of another variable."
        return "The notes don't say."
    return fake_model(system, prompt)


class TestSelfTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        study.PAUSE = 0
        study._notes_cache.clear()
        self.calls = []
        self.kw = dict(shelf=self.d / "study", state_path=self.d / "state.json")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _study(self):
        return study.Study("C pointers", quiz_model, minutes=5, fetch=fake_fetch(self.calls), suggested=False,
                           run_code=lambda l, c: "", **self.kw).run()

    def test_quiz_then_test_then_revisit(self):
        self._study()
        state = json.loads((self.d / "state.json").read_text())
        quizzes = [v.get("quiz") for v in state["pages"].values()]
        self.assertTrue(all(len(q) == 2 for q in quizzes))                 # two checked questions per note
        r = study.self_test("C pointers", quiz_model, n=4, **self.kw)
        self.assertEqual(r.asked, 4)
        self.assertEqual(r.alone, 0)                                        # knew nothing by itself
        self.assertEqual(r.with_notes, 2)                                   # the pointer question, twice
        self.assertGreaterEqual(r.revisit, 1)                               # the other one missed
        self.assertIn("Knew 0 of 4 by itself, 2 of 4 with its notes", r.words())
        note = next((study.topic_dir(self.d / "study", "C pointers")).glob("C Programming - Pointers.md")).read_text()
        self.assertIn("## Self-test\n- What should you do before using a pointer? → Initialise", note)
        listed = study.topics(self.d / "state.json")[0]
        self.assertEqual(listed["test"]["with"], 2)
        self.assertGreaterEqual(listed["weak"], 1)
        # Next run: the page it missed is read again first, and keeps its Self-test section
        self.calls.clear()
        self._study()
        read = [c for c in self.calls if "titles=" in c]
        self.assertTrue(read and "Pointers" in read[0])                       # in the order they were missed
        note = (study.topic_dir(self.d / "study", "C pointers") / "C Programming - Pointers.md").read_text()
        self.assertIn("## Self-test", note)
        state = json.loads((self.d / "state.json").read_text())
        self.assertEqual(state["topics"]["C pointers"]["pages"].count("wikibooks:C Programming/Pointers"), 1)

    def test_grading(self):
        self.assertTrue(study.graded("It stores the memory address of another variable",
                                     "A pointer holds the memory address of another variable."))
        self.assertFalse(study.graded("I don't know", "A pointer holds the memory address of another variable."))
        self.assertFalse(study.graded("Boil it for a while", "Boil water for 1 minute."))     # the number matters
        self.assertTrue(study.graded("boil it for 1 minute, a rolling boil", "Boil water for 1 minute."))


class TestNotAboutAShow(unittest.TestCase):
    """Owner, 2026-12-10: "i set it to learn anatomy and its learning greys anatomy"."""

    def test_skips_and_forgets_shows(self):
        d = Path(tempfile.mkdtemp())
        study.PAUSE = 0
        pages = {
            "Anatomy": ("Anatomy is the study of the structure of organisms and their parts. " * 20, []),
            "Grey's Anatomy": ("Grey's Anatomy is an American medical drama television series about surgeons. "
                               "The anatomy of the show's cast changed often. " * 12, ["Anatomy"]),
        }

        def fetch(url):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
            if q.get("list") == "search":
                found = [] if "wikipedia" not in url else list(pages)
                return {"query": {"search": [{"title": t, "snippet": pages[t][0][:120]} for t in found]}}
            text, links = pages.get(q["titles"], ("", []))
            return {"query": {"pages": [{"title": q["titles"], "extract": text, "fullurl": "u",
                                         "links": [{"title": l} for l in links]}]}}
        kw = dict(shelf=d / "study", state_path=d / "state.json", run_code=lambda l, c: "", suggested=False)
        try:
            # An earlier run (before the fix) had made a note from the show
            (d / "study" / "pages").mkdir(parents=True)
            old = d / "study" / "pages" / "Grey's Anatomy.md"
            old.write_text("# Grey's Anatomy\n## In short\nGrey's Anatomy is an American medical drama "
                           "television series.\n", encoding="utf-8")
            (d / "state.json").write_text(json.dumps({"pages": {"wikipedia:Grey's Anatomy": {
                "wiki": "wikipedia", "title": "Grey's Anatomy", "url": "u", "file": str(old), "links": [],
                "topics": ["anatomy"]}}, "topics": {"anatomy": {"pages": ["wikipedia:Grey's Anatomy"],
                                                                 "queue": [], "seconds": 0, "updated": ""}}}))
            said = []
            study.Study("anatomy", fake_model, minutes=5, fetch=fetch, progress=lambda t, p: said.append(t),
                        **kw).run()
            names = [f.name for f in (d / "study").rglob("*.md") if not f.name.endswith("(index).md")]
            self.assertEqual(names, ["Anatomy.md"])                   # the show's old note is gone too
            self.assertTrue(any("about a show, film" in t for t in said))
            state = json.loads((d / "state.json").read_text())
            self.assertNotIn("wikipedia:Grey's Anatomy", state["pages"])
            # Asked for on purpose, a show is fine
            self.assertFalse(study.is_media("Grey's Anatomy", pages["Grey's Anatomy"][0], "TV series about surgeons"))
            self.assertFalse(study.is_media("Gray's Anatomy",
                                            "Gray's Anatomy is a reference book of human anatomy.", "anatomy"))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestNotes(unittest.TestCase):
    def test_parse_and_slug(self):
        got = study.parse_note("**IN SHORT:** Soap is fat and lye.\nKEY IDEAS:\n1. Lye is caustic\n* Wear gloves\n"
                               "RULES OF THUMB: NONE\nEXAMPLE:\nNONE\nWATCH OUT:\n- Splashes burn")
        self.assertEqual(got["short"], "Soap is fat and lye.")
        self.assertEqual(got["ideas"], ["Lye is caustic", "Wear gloves"])
        self.assertEqual(got["rules"], [])
        self.assertEqual(got["example"], "")
        self.assertEqual(study.slug("C Programming/Pointers: a #1 guide?"), "C Programming - Pointers - a - 1 guide")
        self.assertTrue(study.is_coding("learn C programming"))
        self.assertFalse(study.is_coding("tanning hides"))

    def test_university_notes_keep_only_the_pages_formulas(self):
        page = {"title": "Ohm's law", "url": "u", "links": [],
                "text": ("Ohm's law states that the current through a conductor is proportional to the voltage "
                         "across it: {\\displaystyle V=IR} where V is voltage, I is current and R is resistance. "
                         "Resistance is measured in ohms. " * 8)}
        seen = {}

        def model(system, prompt):
            seen["system"], seen["prompt"] = system, prompt
            return ("IN SHORT: Ohm's law relates voltage, current and resistance.\n"
                    "CONCEPTS:\n- Resistance: how much a conductor opposes current, measured in ohms\n"
                    "THEORY:\n- Current through a conductor is proportional to the voltage across it\n"
                    "FORMULAS:\n- V = I R — V voltage, I current, R resistance\n"
                    "- P = I^2 R — power\n"
                    "EXAMPLE:\n12 V across 4 ohms: I = 12 / 4 = 3 A\n"
                    "RULES OF THUMB: NONE\nWATCH OUT: NONE")
        note = study.make_note(page, "electronics", "wikipedia", model, run_code=lambda l, c: "")
        self.assertIn("teaching yourself a university subject", seen["system"])
        self.assertIn("in your own plain words", seen["system"])
        self.assertIn("V=IR", seen["prompt"])                      # {\displaystyle …} cleaned
        self.assertEqual(note.formulas, ["V = I R — V voltage, I current, R resistance"])   # P = I^2 R isn't there
        self.assertEqual(len(note.theory), 1)
        text = study.note_text(note, "electronics")
        self.assertIn("## Concepts\n- Resistance", text)
        self.assertIn("## Theory\n", text)
        self.assertIn("## Formulas\n- V = I R", text)
        self.assertEqual(study.split_topics("C programming, Python; physics, mathematics and electronics"),
                         ["C programming", "Python", "physics", "mathematics", "electronics"])

    def test_python_examples_are_run(self):
        self.assertEqual(study.check_example("python", "print(sum(range(4)))"), "ran without errors")
        self.assertEqual(study.check_example("python", "print(1/0)"), "")
        self.assertEqual(study.check_example("c", "int main(void){return 0;}"), "")

    def test_code_writer_gets_the_fitting_notes(self):
        d = Path(tempfile.mkdtemp())
        try:
            (d / "pages").mkdir()
            (d / "pages" / "Pointers.md").write_text(
                "# Pointers\n## In short\nPointers hold memory addresses.\n## Key ideas\n- pointer arithmetic\n"
                "## Rules of thumb\n- Initialise every pointer\n## Example (written for this note)\n```c\nint *p = 0;\n```\n",
                encoding="utf-8")
            (d / "pages" / "Compost.md").write_text("# Compost\n## Key ideas\n- greens and browns\n", encoding="utf-8")
            got = study.notes_for("walk an array with pointer arithmetic", shelf=d)
            self.assertIn("Initialise every pointer", got)
            self.assertIn("int *p = 0;", got)
            self.assertNotIn("Compost", got)
            self.assertEqual(study.notes_for("bake bread", shelf=d), "")
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestSections(TestStudyRun):
    """Each subject in its own folder; notes from before that are moved there (owner, 2026-12-10)."""

    def _old_layout(self):
        """What a run before subject folders left: study/pages/*.md, <Topic>.md beside it, a vault copy."""
        shelf, vault = self.d / "study", self.vault
        (shelf / "pages").mkdir(parents=True)
        (vault / "Prometheus" / "Study" / "pages").mkdir(parents=True)
        state = {"pages": {}, "topics": {}}
        for topic, titles in (("C pointers", ["Pointers", "Arrays"]), ("physics", ["Kinematics", "Arrays"])):
            t = state["topics"].setdefault(topic, {"pages": [], "queue": [], "seconds": 60, "updated": "x"})
            for title in titles:
                key = f"wikibooks:{title}"
                f = shelf / "pages" / f"{title}.md"
                if key not in state["pages"]:
                    f.write_text(f"# {title}\nnote", encoding="utf-8")
                    (vault / "Prometheus" / "Study" / "pages" / f.name).write_bytes(f.read_bytes())
                    state["pages"][key] = {"wiki": "wikibooks", "title": title, "url": "", "file": str(f),
                                           "links": [], "topics": [topic]}
                t["pages"].append(key)
            (shelf / f"{topic}.md").write_text(f"# {topic}\n", encoding="utf-8")
            (vault / "Prometheus" / "Study" / f"{topic}.md").write_text(f"# {topic}\n", encoding="utf-8")
        study._save_state(state, self.d / "state.json")
        return shelf, vault

    def test_organise_moves_notes_into_subject_folders(self):
        shelf, vault = self._old_layout()
        said = []
        done = study.organise(shelf, self.d / "state.json", vault, said.append)
        self.assertEqual(done["moved"], 3)
        self.assertEqual(done["indexes"], 2)
        self.assertTrue((study.topic_dir(shelf, "C pointers") / "Pointers.md").exists())
        self.assertTrue((study.topic_dir(shelf, "C pointers") / "Arrays.md").exists())        # first subject that read it
        self.assertTrue((study.topic_dir(shelf, "physics") / "Kinematics.md").exists())
        self.assertTrue((study.topic_dir(shelf, "physics") / "physics (index).md").exists())
        self.assertFalse((shelf / "pages").exists())
        state = json.loads((self.d / "state.json").read_text())
        self.assertTrue(all(Path(v["file"]).exists() for v in state["pages"].values()))
        self.assertEqual(study.subject_of_notes(shelf, self.d / "state.json")["kinematics"], "physics")
        study_vault = vault / "Prometheus" / "Study"
        self.assertFalse((study_vault / "pages").exists())
        self.assertFalse((study_vault / "physics.md").exists())
        self.assertTrue((study.topic_dir(study_vault, "C pointers") / "Arrays.md").exists())
        self.assertTrue((study.topic_dir(study_vault, "physics") / "physics (index).md").exists())
        # Twice is harmless
        self.assertEqual(study.organise(shelf, self.d / "state.json", vault, said.append)["moved"], 0)
        self.assertEqual(said, [])

    def test_an_edited_obsidian_copy_is_kept(self):
        shelf, vault = self._old_layout()
        edited = vault / "Prometheus" / "Study" / "pages" / "Pointers.md"
        edited.write_text("my own words", encoding="utf-8")
        said = []
        study.organise(shelf, self.d / "state.json", vault, said.append)
        self.assertEqual(edited.read_text(encoding="utf-8"), "my own words")
        self.assertTrue(any("changed there" in s for s in said))

    def test_mind_map_branch_per_subject(self):
        from core.library import library_map
        shelf, vault = self._old_layout()
        study.organise(shelf, self.d / "state.json", vault, lambda s: None)
        subjects = study.subject_of_notes(shelf, self.d / "state.json")
        counts = {("study", k): 5 for k in subjects}

        class T:
            id, name, domains = "survival", "Survival", ["survival"]
        root = library_map.build([T()], counts, None, cross_tab=["study"], study_subjects=subjects)
        shelf_node = next(n for n in root.walk() if n.id == "f:study")
        self.assertEqual([c.label for c in shelf_node.children], ["Physics", "Software"])   # by field
        physics = shelf_node.children[0].children[0]
        self.assertEqual(physics.id, "f:study/Physics/physics")
        self.assertEqual(physics.children[0].data["source"], "physics_(index)")    # the index first
        self.assertEqual(physics.count, 10)

    def test_forget_a_subject(self):
        """It learned something wrong: the subject's notes go; a note another subject uses stays."""
        shelf, vault = self._old_layout()
        study.organise(shelf, self.d / "state.json", vault, lambda s: None)
        (study.topic_dir(shelf, "physics") / "Kinematics.md").write_text("# Kinematics\n## Related\n[[Arrays]] · [[Pointers]]\n",
                                                        encoding="utf-8")
        done = study.forget("C pointers", shelf, self.d / "state.json", vault)
        self.assertEqual(done, {"deleted": 1, "kept": 1})                # Pointers gone; Arrays physics' too
        self.assertFalse((study.topic_dir(shelf, "C pointers")).exists())
        self.assertFalse((study.topic_dir(vault / "Prometheus" / "Study", "C pointers")).exists())
        self.assertTrue((study.topic_dir(shelf, "physics") / "Arrays.md").exists())       # moved to the subject still using it
        self.assertTrue((study.topic_dir(vault / "Prometheus" / "Study", "physics") / "Arrays.md").exists())
        state = json.loads((self.d / "state.json").read_text())
        self.assertEqual(list(state["topics"]), ["physics"])
        self.assertNotIn("wikibooks:Pointers", state["pages"])
        self.assertEqual(state["pages"]["wikibooks:Arrays"]["topics"], ["physics"])
        related = (study.topic_dir(shelf, "physics") / "Kinematics.md").read_text(encoding="utf-8")
        self.assertIn("[[Arrays]]", related)
        self.assertNotIn("Pointers", related)                              # no link to a deleted note

    def test_forget_everything(self):
        shelf, vault = self._old_layout()
        study.organise(shelf, self.d / "state.json", vault, lambda s: None)
        done = study.forget(None, shelf, self.d / "state.json", vault)
        self.assertEqual(done, {"deleted": 3, "kept": 0})
        self.assertEqual(list(shelf.rglob("*.md")), [])
        self.assertEqual(list((vault / "Prometheus" / "Study").rglob("*.md")), [])
        self.assertEqual(study.topics(self.d / "state.json"), [])

    def test_a_note_thrown_away_elsewhere_leaves_the_records(self):
        shelf, vault = self._old_layout()
        study.organise(shelf, self.d / "state.json", vault, lambda s: None)
        (study.topic_dir(shelf, "physics") / "Kinematics.md").unlink()                   # the Library's Trash, emptied
        self.assertEqual(study.forget_missing(self.d / "state.json"), 1)
        listed = {t["topic"]: t["pages"] for t in study.topics(self.d / "state.json")}
        self.assertEqual(listed, {"C pointers": 2, "physics": 1})

    def test_notes_are_found_in_subject_folders(self):
        shelf, vault = self._old_layout()
        study.organise(shelf, self.d / "state.json", vault, lambda s: None)
        study._notes_cache.clear()
        found = study._study_notes(shelf)
        self.assertEqual(sorted(Path(p).stem for p in found), ["Arrays", "Kinematics", "Pointers"])


PYTHON_DISAMBIG = """Python may refer to:
Snakes
Pythonidae, a family of nonvenomous snakes found in Africa, Asia, and Australia
Python (genus), a genus of Pythonidae found in Africa and Asia
Arts and entertainment
Python (film), a 2000 horror film by Richard Clabaugh
Monty Python or the Pythons, a British comedy group
Computing
Python (programming language), a widely used high-level programming language
Python, a native code compiler for CMU Common Lisp
People
Python Lee Jackson, a musician
Roller coasters
Python (Efteling), in the Netherlands, a steel roller coaster"""
JAVA_DISAMBIG = """Java is an island of Indonesia.
Java may also refer to:
Computing
Java (programming language), an object-oriented high-level programming language
Java (software platform), software and specifications developed by Sun
Food and drink
Java coffee, a variety of coffee grown on the island of Java"""
PHYSICS_DISAMBIG = """Physics is a natural science that studies matter.
Physics may also refer to:
Journals and magazines
Physics (magazine), published by the American Physical Society
Other uses
Physics (band), an American rock music group"""


def wiki_with(pages):
    """A stand-in Wikipedia: {title: (text, is it a disambiguation page)}."""
    def fetch(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        title = q["titles"]
        if title not in pages:
            return {"query": {"pages": [{"title": title, "missing": True}]}}
        text, disambig = pages[title]
        return {"query": {"pages": [{"title": title, "extract": text,
                                     "pageprops": {"disambiguation": ""} if disambig else {}}]}}
    return study.Wiki("wikipedia", "en.wikipedia.org", fetch)


class TestMeanings(unittest.TestCase):
    """Owner, 2026-12-10: "learn python … choose the programming language, the snake, monty python"."""

    def test_a_word_with_many_meanings(self):
        got = study.meanings("python", wiki_with({"python": (PYTHON_DISAMBIG, True)}))
        self.assertEqual([m["topic"] for m in got],
                         ["Pythonidae", "Python (genus)", "Monty Python", "Python (programming language)"])
        self.assertIn("British comedy group", got[2]["about"])

    def test_a_main_article_with_a_clashing_language(self):
        got = study.meanings("java", wiki_with({"java": ("Java is an island.", False),
                                                "java (disambiguation)": (JAVA_DISAMBIG, True)}))
        self.assertEqual([m["topic"] for m in got],
                         ["java (island of Indonesia)", "Java (programming language)", "Java (software platform)"])

    def test_no_question_when_the_others_are_journals_and_bands(self):
        self.assertEqual(study.meanings("physics", wiki_with({"physics": ("Physics is…", False),
                                                              "physics (disambiguation)": (PHYSICS_DISAMBIG, True)})),
                         [])
        self.assertEqual(study.meanings("Ohm's law", wiki_with({})), [])

    def test_offline_means_no_question(self):
        def broken(url):
            raise OSError("no network")
        self.assertEqual(study.meanings("python", study.Wiki("wikipedia", "en.wikipedia.org", broken)), [])


class TestSubjects(TestStudyRun):
    def test_fields(self):
        self.assertEqual(study.field_of("Python (programming language)"), "Software")
        self.assertEqual(study.field_of("software architecture"), "Software")
        self.assertEqual(study.field_of("C programming"), "Software")
        self.assertEqual(study.field_of("Python (genus)"), "Biology")
        self.assertEqual(study.field_of("Monty Python"), "")
        self.assertEqual(study.field_of("quantum physics"), "Physics")
        self.assertEqual(study.field_of("anatomy"), "Medicine")
        self.assertEqual(study.topic_dir(Path("s"), "C pointers"), Path("s/Software/C pointers"))

    def test_same_subject(self):
        self.assertTrue(study.same_subject("python programming", "Python (programming language)"))
        self.assertTrue(study.same_subject("C", "C programming"))
        self.assertFalse(study.same_subject("physics", "quantum physics"))
        self.assertFalse(study.same_subject("Python (genus)", "Python (programming language)"))

    def test_two_names_for_one_subject_are_merged(self):
        self._run("C pointers")
        state = json.loads((self.d / "state.json").read_text())
        state["topics"]["pointers in C programming"] = {"pages": [], "queue": [], "seconds": 30, "updated": ""}
        study._save_state(state, self.d / "state.json")
        self.assertTrue(study.same_subject("pointers in C programming", "C pointers"))
        done = study.consolidate(self.d / "study", self.d / "state.json", self.vault)
        self.assertEqual(done, [("C pointers", "pointers in C programming")])
        listed = study.topics(self.d / "state.json")
        self.assertEqual([t["topic"] for t in listed], ["C pointers"])

    def test_notes_already_there_are_not_read_again(self):
        self._run("C pointers")
        self.calls.clear()
        # Another subject meets the same pages (another spelling of the title)
        state = json.loads((self.d / "state.json").read_text())
        state["topics"]["memory addresses"] = {"pages": [], "seconds": 0, "updated": "", "queue": [
            {"wiki": "wikibooks", "title": "C_Programming/Pointers", "score": 2.0, "in_book": True}]}
        study._save_state(state, self.d / "state.json")
        p = study.Study("memory addresses", fake_model, minutes=5, fetch=fake_fetch(self.calls),
                        shelf=self.d / "study", state_path=self.d / "state.json", run_code=lambda l, c: "",
                        suggested=False).run()
        self.assertGreaterEqual(p.known, 1)
        self.assertFalse(any("C_Programming%2FPointers" in c or "C_Programming/Pointers" in c
                             for c in self.calls if "titles=" in c))
        state = json.loads((self.d / "state.json").read_text())
        self.assertIn("wikibooks:C Programming/Pointers", state["topics"]["memory addresses"]["pages"])

    def test_subject_folders_move_into_their_field(self):
        """The layout the one-time move left (study/<Subject>/) → field folders, by itself."""
        self._run("C pointers")
        shelf = self.d / "study"
        state = json.loads((self.d / "state.json").read_text())
        # put everything back the way the .bat left it: study/<Subject>/
        old = shelf / "C pointers"
        old.mkdir()
        for f in list(study.topic_dir(shelf, "C pointers").glob("*.md")):
            f.rename(old / f.name)
        for v in state["pages"].values():
            v["file"] = str(old / Path(v["file"]).name)
        study._save_state(state, self.d / "state.json")
        study.organise(shelf, self.d / "state.json", self.vault, lambda s: None)
        self.assertFalse(old.exists())
        self.assertTrue((shelf / "Software" / "C pointers" / "C pointers (index).md").exists())
        self.assertTrue((shelf / "Software" / "C pointers" / "C Programming - Pointers.md").exists())


if __name__ == "__main__":
    unittest.main()
