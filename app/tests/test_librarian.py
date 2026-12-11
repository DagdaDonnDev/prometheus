"""Two models: the speaker briefs the librarian; the librarian extracts; the speaker answers from facts."""

import unittest
from unittest import mock

from core.app.config import Config
from core.ai.librarian import Librarian, facts_block


from core.ai.llm import LLMEngine


class FakeLLM(LLMEngine):
    """Plays both models: records who was asked what, answers from a script."""

    def __init__(self, brief="SEARCH: water boiling time\nQUESTION: How long should water be boiled?",
                 facts="- Boil water for 1 minute [1]\n- At altitude boil 3 minutes [1]", fail=False):
        super().__init__(Config())
        self.calls = []
        self.brief, self.facts, self.fail = brief, facts, fail

    def complete(self, system_prompt, prompt, model="", **kw):
        self.calls.append((model, system_prompt, prompt))
        if self.fail:
            raise ConnectionError("Ollama isn't running")
        return self.brief if "librarian" in system_prompt.lower() and "requests" in system_prompt else self.facts


class TestLibrarian(unittest.TestCase):
    def test_brief_uses_the_speaker_and_parses_two_lines(self):
        llm = FakeLLM()
        b = Librarian(llm).brief("how long do i boil it", "is river water safe", "Not raw, no.")
        self.assertEqual(b.search, "water boiling time")
        self.assertEqual(b.question, "How long should water be boiled?")
        model, _, prompt = llm.calls[0]
        self.assertEqual(model, llm.config.speaker_model)
        self.assertIn("is river water safe", prompt)          # the last exchange goes with it

    def test_extract_uses_the_librarian_and_keeps_only_fact_lines(self):
        llm = FakeLLM(facts="Sure! Here you go:\n- Boil for 1 minute [1]\nHope that helps")
        f = Librarian(llm).extract("How long?", [("Water Manual", "Boil for 1 minute. " * 50)])
        self.assertTrue(f.found)
        self.assertEqual(f.text, "- Boil for 1 minute [1]")
        model, system, prompt = llm.calls[0]
        self.assertEqual(model, llm.config.librarian_model)
        self.assertIn("never answer from memory", system)
        self.assertLess(len(prompt.split()), 450)               # passages are cut to fit

    def test_not_found(self):
        f = Librarian(FakeLLM(facts="NOT FOUND")).extract("Who is BT?", [("x", "unrelated text")])
        self.assertFalse(f.found)
        self.assertFalse(f.failed)
        self.assertIn("Nothing new in the library for this", facts_block(f))

    def test_unreachable_librarian_is_not_not_found(self):
        f = Librarian(FakeLLM(fail=True)).extract("Q", [("x", "text")])
        self.assertTrue(f.failed)
        b = Librarian(FakeLLM(fail=True)).brief("how do i boil water")
        self.assertEqual(b.question, "how do i boil water")    # falls back to the message itself


class TestFromTheLog(unittest.TestCase):
    """Owner's debug log, 2026-11-09 15:24."""

    def test_copied_instructions_are_not_searched(self):
        llm = FakeLLM(brief="SEARCH: 3-8 keywords to look up (names, things, the topic)\n"
                            "QUESTION: the person's question, written out in full on one line")
        b = Librarian(llm).brief("what are some poisonous mushrooms in ireland")
        self.assertEqual(b.search, "what are some poisonous mushrooms in ireland")

    def test_long_keyword_lists_are_cut(self):
        llm = FakeLLM(brief="SEARCH: halo, halo 4, halo infinite, halo: combatants, halo: combatants 2, "
                            "xbox, game, console\nQUESTION: what is halo?")
        self.assertLessEqual(len(Librarian(llm).brief("halo the game").search.split()), 8)

    def test_relevant(self):
        from core.ai.librarian import relevant
        self.assertTrue(relevant("what are some posionous mushrooms in ireland with images",
                                 "Many mushrooms are poisonous; the death cap kills."))
        self.assertTrue(relevant("How do I make lye from wood ash?",
                                 "Fill the container with wood ash and pour water to leach lye."))
        self.assertFalse(relevant("halo the game", "Apply a pressure dressing to the wound."))
        self.assertTrue(relevant("who are you", "anything"))         # nothing to judge by

    def test_cited(self):
        from core.ai.librarian import Facts
        self.assertEqual(Facts("- a [1]\n- b [3]", True).cited(), {1, 3})


class TestLibrarianReadsTheRightPart(unittest.TestCase):
    def test_passage_cut_around_the_question(self):
        # It used to get each passage's FIRST words — the intro, not the steps
        from core.ai.librarian import _numbered
        intro = "Soap has been made for thousands of years in many lands. " * 30
        text = intro + "Making lye from wood ash: pour rainwater slowly through hardwood ash."
        out = _numbered([("Soap guide", text)], 120, "How do I make lye from wood ash?")
        self.assertIn("Making lye from wood ash", out)
        self.assertLess(len(out.split()), 160)


class TestPipelineWithTwoModels(unittest.TestCase):
    def setUp(self):
        from core.you.memory import Memory
        from core.library.rag import KnowledgeBase
        from core.answers.pipeline import QueryPipeline
        from core.you.tabs import TabManager
        self.llm = FakeLLM()
        self.pipe = QueryPipeline(Memory(), KnowledgeBase(), self.llm)
        self.tabs = TabManager()

    def prepare(self, q, tab_id):
        tab = self.tabs.get_tab(tab_id)
        return self.pipe.prepare_knowledge(tab, q, self.pipe.route(q, tab_id))

    def test_knowledge_tab_briefs_then_extracts(self):
        out = self.prepare("why does boiling make water safe", "survival")
        models = [m for m, _, _ in self.llm.calls]
        # It names its subject, so no rewrite step (it turned "log shelter" into
        # "materials construction safety") — straight to the librarian
        self.assertEqual(models, [self.llm.config.librarian_model])
        # The librarian gets their own words, not the speaker's rewrite (it
        # turned "soap from fat" into "soap from coconut oil")
        self.assertIn("QUESTION: why does boiling make water safe", self.llm.calls[-1][2])
        self.assertIn("What the library says", out.full_prompt)
        self.assertIn("Boil water for 1 minute", out.full_prompt)
        self.assertNotIn("Retrieved knowledge — use as primary source:\n[", out.full_prompt)

    def test_emergency_skips_the_librarian(self):
        self.prepare("he's not breathing what do i do", "medical")
        self.assertEqual(self.llm.calls, [])

    def test_small_talk_is_one_call(self):
        with mock.patch("core.library.wiki_lookup.find_articles", return_value=[]):
            out = self.prepare("hey how's it going", "prometheus")
        self.assertEqual(self.llm.calls, [])
        self.assertNotIn("What the library says", out.full_prompt)

    def test_chat_lookup_goes_through_the_librarian(self):
        from pathlib import Path
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        art = Path(d.name) / "Inception_film.txt"
        art.write_text("# Inception (film)\n\nInception is a 2010 film by Christopher Nolan. " * 20)
        with mock.patch("core.library.wiki_lookup.find_articles", return_value=[("Inception (film)", art)]):
            out = self.prepare("have you seen inception", "prometheus")
        self.assertEqual([m for m, _, _ in self.llm.calls], [self.llm.config.librarian_model])
        self.assertIn("What the library says", out.full_prompt)
        self.assertNotIn("Christopher Nolan. Inception", out.full_prompt)     # no raw article text
        self.assertTrue(out.full_prompt.rstrip().split("\n")[-1].startswith("Right now:"))

    def test_how_to_reads_the_steps_directly(self):
        # Bench: the librarian's summary of the soap steps lost the lye. A how-to
        # now gets the book's own steps, with no librarian call
        out = self.prepare("How do I make lye from wood ash?", "chemistry")
        self.assertNotIn(self.llm.config.librarian_model, [m for m, _, _ in self.llm.calls])
        self.assertIn("The steps as the books give them", out.full_prompt)
        self.assertIn("Making Lye from Wood Ash", out.full_prompt)
        self.assertTrue(out.sources)

    def test_not_found_but_on_the_subject_reads_the_passages(self):
        # The librarian said NOT FOUND to the soap guide; on-subject passages go to the speaker
        self.llm.facts = "NOT FOUND"
        out = self.prepare("explain how lye is made from wood ash", "chemistry")
        self.assertIn("FROM THE LIBRARY", out.full_prompt)
        self.assertIn("ash", out.full_prompt.split("FROM THE LIBRARY", 1)[1].lower())
        self.assertNotIn("Nothing new in the library for this", out.full_prompt)
        self.assertTrue(out.sources)

    def test_not_found_and_off_subject_shows_nothing(self):
        # "halo the game" pulled a first-aid manual's cover page in as a picture
        self.llm.facts = "NOT FOUND"
        self.llm.brief = "SEARCH: halo game\nQUESTION: what is the game halo?"
        with mock.patch("core.library.wiki_lookup.find_articles", return_value=[]):
            out = self.prepare("halo the game", "survival")
        self.assertIn("Nothing new in the library for this", out.full_prompt)
        self.assertEqual(out.images, [])
        self.assertEqual(out.sources, [])

    def test_sources_are_the_cited_passages(self):
        self.llm.facts = "- Boil water for 1 minute [1]"
        out = self.prepare("how do i purify water", "survival")
        self.assertEqual(len(out.sources), 1)

    def test_chat_not_found_on_the_subject_reads_the_article(self):
        from pathlib import Path
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        art = Path(d.name) / "Magic_The_Gathering.txt"
        art.write_text("# Magic: The Gathering\n\nMagic: The Gathering is a trading card game "
                       "made by Richard Garfield in 1993. Players are wizards casting spells.")
        self.llm.facts = "NOT FOUND"
        with mock.patch("core.library.wiki_lookup.find_articles",
                        return_value=[("Magic: The Gathering", art)]):
            out = self.prepare("what can you tell me about magic the gathering", "prometheus")
        self.assertIn("Richard Garfield", out.full_prompt)

    def test_who_are_you_does_not_carry_the_last_subject(self):
        from core.answers.pipeline import QueryPipeline
        from types import SimpleNamespace
        tab = SimpleNamespace(history=[{"role": "user", "content": "have you seen Inception"},
                                       {"role": "assistant", "content": "Yes."}])
        with mock.patch("core.library.wiki_lookup.find_articles",
                        side_effect=lambda t, max_articles=2: [("x", None)] if "Inception" in t else []):
            self.assertEqual(QueryPipeline._subject_text(tab, "who are you"), "who are you")

    def test_off_switch_is_the_old_way(self):
        self.llm.config.two_models = False
        self.prepare("how do i purify water", "survival")
        self.assertEqual(self.llm.calls, [])


class TestFromTheLog1110(unittest.TestCase):
    """Owner's debug log, 2026-11-10 08:41 — "it's still quite dumb"."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from core.library import wiki_lookup as w
        from core.you.memory import Memory
        from core.library.rag import KnowledgeBase
        from core.answers.pipeline import QueryPipeline
        from core.you.tabs import TabManager
        self.tmp = tempfile.TemporaryDirectory()
        wiki = Path(self.tmp.name) / "wikipedia"
        wiki.mkdir()
        for stem, title, body in [
                ("Magic_The_Gathering", "Magic: The Gathering",
                 "Magic: The Gathering is a trading card game created by Richard Garfield in 1993."),
                ("Confucius", "Confucius",
                 "Confucius was a Chinese philosopher and teacher who lived from 551 to 479 BC."),
                ("Your_Name", "Your Name", "Your Name is a 2016 Japanese animated film."),
                ("Halo", "Halo", "A halo is a ring of light around the Sun or Moon."),
                ("Halo_series", "Halo (series)",
                 "Halo is a military science fiction video game series made by Bungie. "
                 "The story follows Master Chief fighting the Covenant."),
                ("Titanfall_2", "Titanfall 2",
                 "Titanfall 2 is a 2016 first-person shooter by Respawn Entertainment. "
                 "The rifleman Jack Cooper bonds with the Titan BT-7274."),
                ("The_Game_album", "The Game (album)", "The Game is a 1980 album by the band Queen."),
                ("The_Story", "The Story", "The Story is a 2001 short film about Bruce Lee."),
                ("Alfeld", "Alfeld", "Alfeld is a town in Lower Saxony, Germany."),
                ("Alfred_Hitchcock", "Alfred Hitchcock", "Alfred Hitchcock was an English film director.")]:
            (wiki / f"{stem}.txt").write_text(f"# {title}\n\n" + (body + " ") * 5)
        self.old = (w.WIKI_DIR, w.FULL_DB)
        w.WIKI_DIR, w.FULL_DB = wiki, wiki / "none.sqlite"
        w._cache.update({"mtime": None, "titles": {}})
        w._closest_cache.clear()
        self.llm = FakeLLM()
        self.pipe = QueryPipeline(Memory(), KnowledgeBase(), self.llm)
        self.tabs = TabManager()

    def tearDown(self):
        from core.library import wiki_lookup as w
        w.WIKI_DIR, w.FULL_DB = self.old
        w._cache.update({"mtime": None, "titles": {}})
        w._closest_cache.clear()
        self.pipe.config.assistant_name = "Prometheus"
        self.tmp.cleanup()

    def prepare(self, q, tab):
        tab = self.tabs.get_tab(tab) if isinstance(tab, str) else tab
        return self.pipe.prepare_knowledge(tab, q, self.pipe.route(q, tab.id))

    def test_facts_written_as_numbered_lines_are_kept(self):
        from core.ai.librarian import parse_facts
        raw = ("[1] Pour lye into fat, stirring constantly; saponification takes up to an hour. "
               "[2] Add vegetable oil to sand or pumice; melt it\nNOT FOUND")
        self.assertEqual(parse_facts(raw), [
            "- Pour lye into fat, stirring constantly; saponification takes up to an hour. [1]",
            "- Add vegetable oil to sand or pumice; melt it [2]"])
        self.assertEqual(parse_facts("[2] The passage lists several authors and works"), [])
        self.llm.facts = raw
        out = self.prepare("tell me about soap made from fat", "chemistry")
        self.assertIn("What the library says", out.full_prompt)
        self.assertIn("Pour lye into fat", out.full_prompt)
        self.assertIn("No links, file names", out.full_prompt)

    def test_librarian_gets_their_words_not_the_rewrite(self):
        self.llm.brief = "SEARCH: soap fat lye\nQUESTION: I want to make soap from coconut oil and lye."
        self.prepare("tell me about soap made from fat", "chemistry")
        self.assertNotIn("coconut", self.llm.calls[-1][2])
        self.assertIn("QUESTION: tell me about soap made from fat", self.llm.calls[-1][2])

    def test_entertainment_tab_reads_wikipedia(self):
        from core.you.tabs import Tab
        tab = Tab(id="custom_entertainment_9", name="Entertainment", icon="", domains=["general"],
                  system_prompt="You are Prometheus, focused on: films and games.", custom=True)
        self.llm.facts = "- Magic: The Gathering is a trading card game made in 1993 [1]"
        out = self.prepare("tell me about magic the gathering", tab)
        self.assertIn("Richard Garfield", self.llm.calls[-1][2])            # the article went in
        self.assertIn("Wikipedia — Magic: The Gathering", out.sources)

    def test_asking_about_its_name(self):
        self.pipe.config.assistant_name = "confuscious"
        out = self.prepare("who is confuscious", "prometheus")
        self.assertIn("your name is confuscious, after Confucius", out.full_prompt)
        self.assertIn("Chinese philosopher", out.full_prompt)
        self.assertNotIn("Your Name is a 2016", out.full_prompt)
        out = self.prepare("confucious is based on a real person who is that person", "prometheus")
        self.assertIn("after Confucius", out.full_prompt)
        self.assertIn("never say you don't have one", out.full_prompt)

    def test_picture_request_says_whether_one_is_shown(self):
        self.llm.facts = "NOT FOUND"
        out = self.prepare("can you show me a picture of hemlock for reference", "survival")
        self.assertIn("library has none of this", out.full_prompt)

    def test_follow_up_without_a_subject_still_gets_the_request(self):
        tab = self.tabs.get_tab("survival")
        saved = list(tab.history)
        self.addCleanup(setattr, tab, "history", saved)
        tab.history = [{"role": "user", "content": "how do i purify water"},
                       {"role": "assistant", "content": "Boil it."}]
        self.prepare("do you have some pictures of instructions?", tab)
        self.assertEqual(self.llm.calls[0][0], self.llm.config.speaker_model)    # the request
        self.assertIn("purify water", self.llm.calls[-1][2])                     # librarian: last subject

    def test_noise_and_meta_lines_are_not_facts(self):
        from core.ai.librarian import parse_facts
        raw = ("- (FM 21-10 Field Hygiene Sanitation) pw2PIEIHGwgéÇ2REIIFIh [1]\n"
               "- The guide mentions using a \"compressive method\" for straw. [2]\n"
               "- It references building under a marquee. [3]\n"
               "- Boil water for one full minute to kill germs. [4]")
        self.assertEqual(parse_facts(raw), ["- Boil water for one full minute to kill germs. [4]"])

    def test_no_subject_no_library(self):
        from core.you.tabs import Tab
        tab = Tab(id="custom_entertainment_9", name="Entertainment", icon="", domains=["general"],
                  system_prompt="You are Prometheus, focused on: films.", custom=True)
        out = self.prepare("list 50 movies", tab)
        self.assertNotIn(self.llm.config.librarian_model, [m for m, _, _ in self.llm.calls])
        self.assertNotIn("Nothing new in the library for this", out.full_prompt)
        out = self.prepare("okay what do you know about magic the gathering", tab)
        self.assertIn("Wikipedia — Magic: The Gathering", out.sources)          # "okay" isn't a subject

    def test_something_interesting_comes_from_the_library(self):
        # Bench: "tell me something interesting" → "What's something interesting to you?"
        out = self.prepare("tell me something interesting", "prometheus")
        self.assertIn("Something interesting to tell them, from the Wikipedia in your library", out.full_prompt)
        self.assertTrue(any(src.startswith("Wikipedia — ") for src in out.sources))

    def test_halo_the_game(self):
        from core.library.wiki_lookup import find_articles
        self.assertEqual([t for t, _ in find_articles("halo the game")], ["Halo (series)"])
        self.assertEqual([t for t, _ in find_articles("what do you know about the halo games")],
                         ["Halo (series)"])

    def test_follow_up_remembers_the_last_question(self):
        # Owner: "it doesn't remember the context of the last message at all"
        from core.you.tabs import Tab
        tab = Tab(id="custom_entertainment_9", name="Entertainment", icon="", domains=["general"],
                  system_prompt="You are Prometheus, focused on: games.", custom=True)
        tab.history = [{"role": "user", "content": "tell me about halo the game"},
                       {"role": "assistant", "content": "Halo is a video game series by Bungie."}]
        self.llm.facts = "- The story follows Master Chief fighting the Covenant [1]"
        out = self.prepare("what's the story of it?", tab)
        self.assertIn("Master Chief", self.llm.calls[-1][2])            # the Halo article went in
        self.assertIn("Wikipedia — Halo (series)", out.sources)

    def test_article_found_by_title_counts_without_the_question_words(self):
        # Bench: "what's the story of it?" after Halo → "nothing on the subject"
        # (no "story" in the article's opening), and the speaker made one up
        from core.you.tabs import Tab
        tab = Tab(id="custom_entertainment_9", name="Entertainment", icon="", domains=["general"],
                  system_prompt="You are Prometheus, focused on: games.", custom=True)
        tab.history = [{"role": "user", "content": "tell me about titanfall 2"},
                       {"role": "assistant", "content": "It's a 2016 shooter."}]
        self.llm.facts = "- Jack Cooper bonds with BT-7274 [1]"
        out = self.prepare("what's the story of it?", tab)
        self.assertTrue(self.llm.calls and "BT-7274" in self.llm.calls[-1][2])
        self.assertIn("Wikipedia — Titanfall 2", out.sources)

    def test_the_story_and_the_game_are_not_titles(self):
        # Real-model comparison: "what's the story of it?" after Halo found the
        # Queen album "The Game" and a film called "The Story" — Halo was gone
        from core.library.wiki_lookup import find_articles
        self.assertEqual([t for t, _ in find_articles("tell me about halo the game what's the story of it?")],
                         ["Halo (series)"])
        self.assertEqual([t for t, _ in find_articles('tell me about "the story"')], ["The Story"])

    def test_a_real_name_is_not_a_misspelling(self):
        # Owner: "Alfred" was said to be named after Alfeld, a town in Germany
        from core.library.wiki_lookup import closest_article
        self.assertIsNone(closest_article("Alfred"))
        self.assertEqual(closest_article("confuscious")[0], "Confucius")          # still found

    def test_chat_tab_follow_up_keeps_the_article(self):
        tab = self.tabs.get_tab("prometheus")
        saved = list(tab.history)
        self.addCleanup(setattr, tab, "history", saved)
        tab.history = [{"role": "user", "content": "have you played halo the game"},
                       {"role": "assistant", "content": "A bit."}]
        self.llm.facts = "- The story follows Master Chief [1]"
        out = self.prepare("what's the story of it?", tab)
        self.assertIn("Master Chief", out.full_prompt)

    def test_nothing_on_the_subject_skips_the_librarian(self):
        with mock.patch("core.library.wiki_lookup.find_articles", return_value=[]):
            out = self.prepare("tell me about the xyzzyplugh engine", "build")
        self.assertEqual(self.llm.calls, [])           # names its subject: no brief, no librarian
        self.assertIn("Nothing new in the library for this", out.full_prompt)


class TestFromTheSecondBench(unittest.TestCase):
    """The owner's second bench run (2026-11-12 10:50)."""

    def test_what_they_do_without_is_not_the_subject(self):
        from core.ai.librarian import relevant, subject_words
        self.assertEqual(subject_words("how do I find north without a compass"), ["north"])
        self.assertEqual(subject_words("how to start a fire without matches or a lighter"), ["start", "fire"])
        # The hand-written guide's Polaris passage never says "compass" — it counts
        self.assertTrue(relevant("how do I find north without a compass",
                                 "Method 1: Polaris (North Star). Pointing at Polaris means True North."))

    def test_how_much_they_want_is_not_the_subject(self):
        from core.ai.librarian import subject_words
        self.assertEqual(subject_words("give me every step to make soap from wood ash and fat, in detail"),
                         ["soap", "wood", "ash", "fat"])

    def test_every_step_is_a_how_to(self):
        from core.answers.intent_router import IntentRouter
        r = IntentRouter()
        self.assertEqual(r._classify("give me every step to make soap from wood ash and fat, in detail",
                                     "chemistry").value, "procedure")
        self.assertEqual(r._classify("can you show me a picture of water hemlock", "survival").value,
                         "explain")                               # a picture, not steps

    def test_a_named_thing_must_be_named(self):
        from core.answers.pipeline import _name_phrase
        name = _name_phrase("Magic: The Gathering")
        self.assertIn(name, _name_phrase("Magic: The Gathering is a card game."))
        self.assertNotIn(name, _name_phrase("Gathering firewood was thought to have some magic in it."))

class TestGoOnKeepsTheThread(unittest.TestCase):
    """Owner (2026-11-27): "it keeps losing the context … I ask it to go on, and it
    doesn't know what I'm asking about"."""

    STEPS = "\n".join(f"{i}. Pour the rainwater slowly over the hardwood ash, step {i}." for i in range(1, 9))

    def setUp(self):
        from core.answers.pipeline import QueryPipeline
        from core.library.rag import KnowledgeBase
        from core.you.memory import Memory
        from core.you.tabs import Tab
        self.pipe = QueryPipeline(Memory(), KnowledgeBase(), FakeLLM(facts="NOT FOUND"))
        self.tab = Tab(id="chemistry", name="Chemistry", icon="", domains=["soap_making", "chemistry"],
                       system_prompt="You are Prometheus.")
        from core.ai.llm import CUT_SHORT_NOTE
        self.tab.history = [{"role": "user", "content": "How do I make lye from wood ash?"},
                            {"role": "assistant", "content": self.STEPS + CUT_SHORT_NOTE}]

    def say(self, text):
        self.tab.add_message("user", text)
        plan = self.pipe.route(text, self.tab.id, tab=self.tab)
        out = self.pipe.prepare_knowledge(self.tab, text, plan)
        self.tab.add_message("assistant", self.STEPS)
        return plan, out

    def test_go_on_is_the_same_kind_of_answer(self):
        plan, out = self.say("go on")
        self.assertEqual(plan.intent.value, "procedure")        # was "explain" → "Explain it simply"
        self.assertFalse(plan.use_training_path)                # the Training Path can't see the chat
        self.assertNotIn("Explain the reasoning", out.full_prompt)   # the follow-up note fought it
        # Last thing before their "go on": where the reply stopped, in its own words
        self.assertTrue(out.turn_context.rstrip().endswith(
            'It ended with: "8. Pour the rainwater slowly over the hardwood ash, step 8.". Carry on '
            "from the next step or point — don't start again and don't repeat what you've said. If "
            "you've already given everything the library has on it, say so in a sentence instead of "
            "going over it again under new numbers."))

    def test_a_second_go_on_still_knows_the_subject(self):
        from core.answers.pipeline import previous_question
        self.say("go on")
        self.tab.add_message("user", "go on")
        self.assertEqual(previous_question(self.tab, "go on"), "How do I make lye from wood ash?")

    def test_a_follow_up_takes_its_question_along(self):
        from core.answers.pipeline import previous_question
        self.tab.history += [{"role": "user", "content": "what's the story of it?"},
                             {"role": "assistant", "content": "…"},
                             {"role": "user", "content": "go on"}]
        self.assertEqual(previous_question(self.tab, "go on"),
                         "How do I make lye from wood ash? what's the story of it?")

    def test_follow_ups_skip_the_training_path(self):
        self.tab.history = [{"role": "user", "content": "how do I build a voltage divider"},
                            {"role": "assistant", "content": "Two resistors in a row…"}]
        for q, training in (("why?", False), ("what about step 3", False),
                            ("how long does that take", False), ("go on", False)):
            self.tab.add_message("user", q)
            self.assertEqual(self.pipe.route(q, "electronics", tab=self.tab).use_training_path, training, q)


class TestHistoryRoom(unittest.TestCase):
    def setUp(self):
        from core.ai.context_manager import ContextManager
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        from core.you.tabs import Tab
        self.cm = ContextManager(LLMEngine(Config()))
        self.tab = Tab(id="survival", name="Survival", icon="", domains=[], system_prompt="")

    def test_room_for_a_long_reply_is_kept_free(self):
        # 650-token steps (or thinking first) used to be budgeted as 300: long
        # chats then overflowed the window while the reply was written
        for i in range(10):
            self.tab.history += [{"role": "user", "content": f"question {i} " + "x" * 600},
                                 {"role": "assistant", "content": f"answer {i} " + "y" * 1400}]
        short = sum(len(m["content"]) for m in self.cm.messages_for(self.tab, 3000))
        long = sum(len(m["content"]) for m in self.cm.messages_for(self.tab, 3000, reply_tokens=1850))
        self.assertLess(long, short)
        self.assertLessEqual(long, (4096 - 1850 - 200) * 3.5 - 3000)

    def test_the_last_reply_always_goes_in_and_without_the_go_on_line(self):
        from core.ai.llm import CUT_SHORT_NOTE
        self.tab.history = [{"role": "user", "content": "how do I make soap"},
                            {"role": "assistant", "content": "z" * 20000 + " the end." + CUT_SHORT_NOTE},
                            {"role": "user", "content": "go on"}]
        msgs = self.cm.messages_for(self.tab, 3000, reply_tokens=650)
        self.assertEqual(msgs[-1]["content"], "go on")
        self.assertEqual(msgs[-2]["role"], "assistant")
        self.assertTrue(msgs[-2]["content"].endswith("the end."))     # its end: where to carry on
        self.assertNotIn("say \"go on\"", msgs[-2]["content"])

class TestHeadingsInTheLibrarysPassages(unittest.TestCase):
    """ingest joins each page into one line of words: the heading search only
    looked at line starts, so it never matched a real passage."""

    def flat(self, folder):
        import glob, re
        return re.sub(r"\s+", " ", open(glob.glob(f"knowledge_base/{folder}/*.md")[0], encoding="utf-8").read())

    def test_sections_are_found_in_one_line_passages(self):
        from core.ai.librarian import from_heading
        soap, emergency = self.flat("soap_making"), self.flat("emergency_medicine")
        self.assertTrue(from_heading(soap, "How do I make lye from wood ash?", 40)
                        .startswith("## Step 1 — Making Lye from Wood Ash"))
        self.assertTrue(from_heading(soap, "how do I render fat", 40).startswith("### Rendering Fat"))
        self.assertTrue(from_heading(emergency, "he's not breathing what do i do", 40)
                        .startswith("## Airway and Breathing"))
        # …and stops at the next heading as big
        lye = from_heading(soap, "How do I make lye from wood ash?", 2000)
        self.assertNotIn("Step 2", lye)
        self.assertIn("Testing Lye Strength", lye)

    def test_emergency_passages_start_at_the_steps(self):
        from core.answers.confidence import ConfidenceScorer
        text = self.flat("emergency_medicine")
        out = ConfidenceScorer().format_for_prompt(
            [{"content": text, "source": "emergency_procedures", "domain": "emergency_medicine",
              "confidence": {"level": "HIGH"}}], "he's not breathing what do i do", 90)
        self.assertIn("2 rescue breaths", out)            # within 90 words (low power)


class TestThinkingOnlyModels(unittest.TestCase):
    """Owner, with qwen3:4b as the speaker: the reply WAS its reasoning ("We are in a
    conversation where Ethan asks 'who are you'…"), cut off before any answer."""

    def _engine(self):
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        return LLMEngine(Config())

    def test_reasoning_before_a_lone_closing_tag_is_dropped(self):
        from core.ai.llm import strip_thinking
        self.assertEqual(strip_thinking("Okay, the user wants OK.\n</think>\n\nOK"), "OK")
        self.assertEqual(strip_thinking("<think>hmm</think> Hi"), "Hi")
        self.assertEqual(strip_thinking("Just an answer."), "Just an answer.")

    def test_the_startup_check_finds_it_and_says_what_to_use(self):
        from unittest import mock
        llm = self._engine()

        class Resp:
            def __init__(self, text): self.text = text
            def json(self): return {"message": {"content": self.text}}
        replies = {"qwen3:4b": "Hmm, the user asked me to reply with just the word OK. That's",
                   "qwen3:4b-instruct": "OK", "qwen3:1.7b": "OK."}
        with mock.patch("core.ai.llm.requests.post", lambda url, json=None, **k: Resp(replies[json["model"]])):
            self.assertTrue(llm.probe_thinking("qwen3:4b"))
            self.assertFalse(llm.probe_thinking("qwen3:4b-instruct"))
            self.assertFalse(llm.probe_thinking("qwen3:1.7b"))
            self.assertFalse(llm.probe_thinking("hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest"))  # can't think
        self.assertIn("qwen3:4b-instruct", llm.notice)
        self.assertTrue(llm.thinks_anyway("qwen3:4b"))

    def test_it_is_asked_to_think_so_the_reasoning_stays_out_of_the_reply(self):
        import json
        from unittest import mock
        llm = self._engine()
        llm._thinks_anyway = {"qwen3:4b"}
        sent, done = [], []
        lines = [json.dumps({"message": {"thinking": "Let me think…", "content": ""}, "done": False}),
                 json.dumps({"message": {"content": "I'm Alfred."}, "done": False}),
                 json.dumps({"message": {"content": ""}, "done": True})]

        class Resp:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_lines(self): return [l.encode() for l in lines]

        def post(url, json=None, **k):
            sent.append(json)
            return Resp()
        with mock.patch("core.ai.llm.requests.post", post):
            llm.stream([{"role": "user", "content": "who are you"}], "s", lambda t: None, done.append,
                       lambda e: None, intent="chat_neutral", model="qwen3:4b")
        self.assertIs(sent[0]["think"], True)
        self.assertGreater(sent[0]["options"]["num_predict"], llm.reply_tokens("chat_neutral"))
        self.assertEqual(done, ["I'm Alfred."])

    def test_reasoning_that_slips_into_the_reply_is_cut_off(self):
        import json
        from unittest import mock
        llm = self._engine()
        done = []
        chunks = ["We are in a conversation where Ethan asks who I am. ", "I should be brief.\n</think>",
                  "\n\nI'm Alfred, an offline companion."]
        lines = [json.dumps({"message": {"content": c}, "done": False}) for c in chunks]
        lines.append(json.dumps({"message": {"content": ""}, "done": True}))

        class Resp:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_lines(self): return [l.encode() for l in lines]
        with mock.patch("core.ai.llm.requests.post", lambda *a, **k: Resp()):
            llm.stream([{"role": "user", "content": "who are you"}], "s", lambda t: None, done.append,
                       lambda e: None, intent="chat_neutral", model="qwen3:4b")
        self.assertEqual(done, ["I'm Alfred, an offline companion."])
        self.assertTrue(llm.thinks_anyway("qwen3:4b"))          # asked to think from now on

if __name__ == "__main__":
    unittest.main()


class TestReplyRoom(unittest.TestCase):
    """Step-by-step answers were cut off mid-step at 300 tokens."""

    def test_lengths(self):
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        llm = LLMEngine(Config())
        self.assertGreaterEqual(llm.reply_tokens("procedure"), 600)
        self.assertEqual(llm.reply_tokens("chat_neutral"), llm.config.max_tokens)
        llm.config.low_power_active = True
        self.assertLessEqual(llm.reply_tokens("procedure"), 450)
        self.assertLessEqual(llm.reply_tokens("chat_neutral"), 220)

    def test_go_on_continues(self):
        from core.answers.pipeline import QueryPipeline, wants_continue
        from core.ai.librarian import Librarian
        from core.library.rag import KnowledgeBase
        from core.you.memory import Memory
        from core.you.tabs import TabManager
        self.assertTrue(wants_continue("go on"))
        self.assertTrue(wants_continue("Continue please"))
        self.assertFalse(wants_continue("how do I continue a fire overnight in the rain"))
        llm = FakeLLM(facts="NOT FOUND")
        pipe = QueryPipeline(Memory(), KnowledgeBase(), llm)
        tab = TabManager().get_tab("survival")
        saved = list(tab.history)
        self.addCleanup(setattr, tab, "history", saved)
        tab.history = [{"role": "user", "content": "how do I purify water"},
                       {"role": "assistant", "content": "1. Boil it…"}]
        out = pipe.prepare_knowledge(tab, "go on", pipe.route("go on", "survival"))
        self.assertIn("CONTINUE your last reply", out.full_prompt)


class TestThinkItThrough(unittest.TestCase):
    def test_when_it_thinks(self):
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        llm = LLMEngine(Config())
        self.assertFalse(llm.thinks("qwen3:1.7b", "procedure"))          # off by default
        llm.config.think_hard = True
        self.assertTrue(llm.thinks("qwen3:1.7b", "procedure"))
        self.assertFalse(llm.thinks("qwen3:1.7b", "chat_neutral"))       # small talk stays quick
        self.assertFalse(llm.thinks("qwen3:1.7b", "emergency"))          # emergencies never wait
        self.assertFalse(llm.thinks("hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest", "procedure"))
        llm.config.low_power_active = True
        self.assertFalse(llm.thinks("qwen3:1.7b", "procedure"))

    def test_stream_sends_think_and_reports_it(self):
        # A stand-in for Ollama's streamed reply: thinking chunks, then the answer
        import json
        from unittest import mock
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        llm = LLMEngine(Config())
        llm.config.think_hard = True
        lines = [json.dumps({"message": {"thinking": "Let me think"}, "done": False}),
                 json.dumps({"message": {"content": "Boil it."}, "done": False}),
                 json.dumps({"message": {"content": ""}, "done": True, "done_reason": "stop"})]
        sent = {}

        class Resp:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_lines(self): return [l.encode() for l in lines]

        def post(url, json=None, stream=None, timeout=None):
            sent.update(json)
            return Resp()
        got, thought = [], []
        with mock.patch("core.ai.llm.requests.post", post):
            llm.stream([{"role": "user", "content": "how"}], "sys", got.append, lambda t: None,
                       lambda e: None, intent="procedure", model="qwen3:1.7b",
                       on_thinking=lambda: thought.append(1))
        self.assertTrue(sent["think"])
        self.assertEqual(thought, [1])
        self.assertEqual("".join(got), "Boil it.")


class TestCutShort(unittest.TestCase):
    def test_note_when_the_limit_is_hit(self):
        import json
        from unittest import mock
        from core.ai.llm import LLMEngine, CUT_SHORT_NOTE
        from core.app.config import Config
        llm = LLMEngine(Config())
        lines = [json.dumps({"message": {"content": "1. Fill the barrel"}, "done": False}),
                 json.dumps({"message": {"content": ""}, "done": True, "done_reason": "length"})]

        class Resp:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_lines(self): return [l.encode() for l in lines]
        done = []
        with mock.patch("core.ai.llm.requests.post", lambda *a, **k: Resp()):
            llm.stream([{"role": "user", "content": "how"}], "sys", lambda t: None, done.append,
                       lambda e: None, intent="procedure", model="qwen3:1.7b")
        self.assertTrue(done[0].endswith(CUT_SHORT_NOTE))


class TestLoopGuard(unittest.TestCase):
    """Bench: "how do I find north" repeated the same step three times."""

    def test_stops_at_a_repeated_step(self):
        import json
        from unittest import mock
        from core.ai.llm import LLMEngine
        from core.app.config import Config
        step = "Use the position of the sun to estimate the direction of north or south."
        chunks = ["1. Find a stick and push it into flat ground.\n",
                  f"2. {step}\n", f"3. {step}\n", "4. More text that never arrives.\n"]
        lines = [json.dumps({"message": {"content": c}, "done": False}) for c in chunks]
        lines.append(json.dumps({"message": {"content": ""}, "done": True}))

        class Resp:
            status_code = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def iter_lines(self): return [l.encode() for l in lines]
        done = []
        with mock.patch("core.ai.llm.requests.post", lambda *a, **k: Resp()):
            LLMEngine(Config()).stream([{"role": "user", "content": "q"}], "s", lambda t: None,
                                       done.append, lambda e: None, intent="procedure", model="qwen3:1.7b")
        self.assertEqual(done[0], f"1. Find a stick and push it into flat ground.\n2. {step}")

    # The owner's PDA (2026-12-11): a screen of short lines going round in circles
    PDA = ("Emergency, starvation imminent. Seek calorie intake immediately.\n"
           "If no aid, risk of death.\nIf death, no recovery.\n"
           "If no recovery, no outcome.\nIf no outcome, no future.\nIf no future, no continuation.\n"
           "If no continuation, no action.\nIf no action, no survival.\nIf no survival, no existence.\n"
           "If no existence, no record.\n")
    CIRCLE = ("Use dry cover.\nIf no instance, no example.\nIf no example, no case.\n"
              "If no case, no instance.\nIf no instance, no example.\nIf no example, no case.\n")

    def test_short_lines_in_a_chain_or_a_circle_are_cut(self):
        from core.ai.llm import _repeat_point
        cut = _repeat_point(self.PDA, [], [0], final=True)
        self.assertTrue(self.PDA[:cut].rstrip().endswith("If death, no recovery."))
        cut = _repeat_point(self.CIRCLE, [], [0])
        self.assertTrue(self.CIRCLE[:cut].rstrip().endswith("If no case, no instance."))

    def test_short_parallel_lines_are_left_alone(self):
        from core.ai.llm import _repeat_point
        for text in ("1. Boil the water.\n2. Let it cool.\n3. Pour it into a bottle.\n4. Boil more water.\n"
                     "5. Let it cool.\n",
                     "If it bleeds, press hard.\nIf it swells, raise it.\nIf it burns, cool it.\n"
                     "If it itches, leave it.\nIf it aches, rest it.\nIf it breaks, splint it.\n",
                     "Pack a knife.\nPack a rope.\nPack a tarp.\nPack a pot.\nPack a lamp.\nPack a map.\n"):
            self.assertIsNone(_repeat_point(text, [], [0], final=True), text)

    def test_short_lines_may_repeat(self):
        from core.ai.llm import _repeat_point
        text = "- Wear gloves.\n- Wear gloves.\n"
        self.assertIsNone(_repeat_point(text, [], [0]))

    # The bench's second run: each step the same as the last bar a word or two,
    # and the last one with no newline after it
    NORTH = ("1. Observe the position of the sun. In the Northern Hemisphere, the sun reaches its "
             "highest point in the sky at noon.\n"
             "2. Look for natural features that indicate direction. For example, the north star "
             "(Polaris) is a reliable indicator of north in the Northern Hemisphere.\n"
             "3. Use the position of the sun at noon to determine the direction of the equator. The sun "
             "is directly above the equator at noon, and the direction of the equator can be "
             "determined by measuring the angle between the sun and the horizon.\n"
             "4. Use the position of the sun at noon to determine the direction of the meridian. The sun "
             "is directly above the equator at noon, and the direction of the meridian can be "
             "determined by measuring the angle between the sun and the horizon.\n"
             "5. Use the position of the sun at noon to determine the direction of the true meridian. "
             "The sun is directly above the equator at noon, and the direction of the true meridian "
             "can be determined by measuring the angle between the sun and the horizon.")

    def test_near_copies_count_as_repeats(self):
        from core.ai.llm import _repeat_point
        cut = _repeat_point(self.NORTH, [], [0], final=True)
        self.assertEqual(self.NORTH[cut:cut + 2], "4.")

    def test_the_last_line_is_checked_when_done(self):
        from core.ai.llm import _repeat_point
        line = "Use the position of the sun at noon to find the direction of north from here."
        text = f"1. {line}\n2. {line}"
        self.assertIsNone(_repeat_point(text, [], [0]))                 # mid-reply: not finished yet
        self.assertEqual(_repeat_point(text, [], [0], final=True), len(line) + 4)

    def test_parallel_steps_are_not_repeats(self):
        from core.ai.llm import _repeat_point
        text = ("1. Place 5 drops of 2 percent tincture of iodine in a canteen full of clear water.\n"
                "2. If the canteen is full of cloudy or cold water, use 10 drops of the iodine.\n"
                "3. Let the canteen of water stand for 30 minutes before drinking any of it.\n"
                "4. Radishes are ready to pull about twenty five days after you sow the seed.\n"
                "5. Lettuce is ready to cut about thirty days after you sow the seed outside.\n")
        self.assertIsNone(_repeat_point(text, [], [0], final=True))
