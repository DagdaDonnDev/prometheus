"""
Getting around (owner, 2026-12-02: "easily hide and open the right bar",
"easily navigate past chats", "a view of the knowledge base … in a mind map
format", the globe, more themes).
"""

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class _Tab:
    def __init__(self, id, name, domains, chats=()):
        self.id, self.name, self.domains, self.icon = id, name, domains, ""
        self._chats = list(chats)

    def all_chats(self, query=""):
        words = query.lower().split()
        return [c for c in self._chats
                if all(w in (c["title"] + " " + " ".join(m["content"] for m in c["history"])).lower()
                       for w in words)]


class _Tabs:
    def __init__(self, tabs):
        self.tabs = tabs


def _chat(i, title, days, sources=()):
    when = (datetime.now() - timedelta(days=days)).isoformat()
    return {"id": f"c{i}", "title": title, "updated": when,
            "history": [{"role": "user", "content": title},
                        {"role": "assistant", "content": "Boil it for a minute.", "sources": list(sources)}]}


class TestLibraryMap(unittest.TestCase):
    TABS = [_Tab("survival", "Survival", ["survival", "navigation", "water_purification", "foxfire"]),
            _Tab("navigation", "Navigate", ["navigation", "survival"]),
            _Tab("medical", "Medical", ["medical", "where_no_doctor"])]
    COUNTS = {("survival", "sas"): 300, ("survival", "bushcraft"): 120,
              ("water_purification", "water_guide"): 5,
              ("navigation", "nav_guide"): 6, ("where_no_doctor", "wntd"): 400,
              ("foxfire", "foxfire_1"): 379, ("wikipedia", "x"): 9}

    def build(self):
        from core.library import library_map
        titles = {"sas": "SAS Survival Handbook", "water_guide": "Water purification (guide)"}
        return library_map.build(self.TABS, self.COUNTS, titles.get, ["My well"], ["Deed.pdf"], 110470,
                                 cross_tab=["foxfire"])

    def test_sections_folders_and_books(self):
        root = self.build()
        labels = [n.label for n in root.children]
        self.assertEqual(labels, ["Survival", "Medical", "Navigate", "Every section",
                                  "Your notes", "Your documents", "Wikipedia"])
        survival = root.children[0]
        # A folder named after a section goes there, not to the first section reading it
        self.assertNotIn("Navigation", [n.label for n in survival.walk()])
        nav = root.children[2]
        self.assertEqual([n.label for n in nav.children], ["Nav guide"])
        # One-book folders are just the book; titles come from titles.json
        self.assertIn("Water purification (guide)", [n.label for n in survival.children])
        folder = next(n for n in survival.children if n.kind == "folder")
        self.assertEqual((folder.label, folder.count), ("Survival", 420))
        self.assertEqual(survival.count, 425)
        # Every branch keeps one colour down to its leaves
        self.assertTrue(all(n.branch == 2 for n in nav.walk()))
        self.assertEqual(root.children[-1].count, 110470)
        self.assertNotIn("wikipedia", {n.data.get("folder") for n in root.walk()})   # not as books

    def test_chapter_names_stop_where_the_text_starts(self):
        from core.library.library_map import chapter_label, chapters
        for raw, want in (("The Rule of Threes You can survive 3 minutes", "The Rule of Threes"),
                          ("Priority Order for Water Sources 1. Collected rainwater", "Priority Order for Water Sources"),
                          ("Signs of Water Nearby - Animal trails at dawn", "Signs of Water Nearby"),
                          ("1. Boiling (Most Reliable) Kills: 100% of bacteria", "1. Boiling (Most Reliable)"),
                          ("Method 4: Sun Direction by Time Simple rules apply", "Method 4: Sun Direction by Time"),
                          ("Finding North — Definitive Methods", "Finding North — Definitive Methods")):
            self.assertEqual(chapter_label(raw), want)
        text = "# Water Guide intro ## Finding Water Look low. ## Finding Water Dig where it's green ### Boiling Kills all."
        self.assertEqual(chapters([text]), ["Finding Water", "Boiling"])   # no "# Title", no repeats

    def test_chats_that_drew_on_a_book(self):
        from core.library.library_map import used_in
        tabs = _Tabs([_Tab("survival", "Survival", [], [_chat(1, "Clay filter", 0, ["Water purification (guide), p. 2"]),
                                                       _chat(2, "Bow drill", 1, ["SAS Survival Handbook"])]),
                      _Tab("medical", "Medical", [], [_chat(3, "Wound wash", 2, ["Water purification (guide)"])])])
        got = used_in(tabs, "Water purification (guide)")
        self.assertEqual([(u["tab"], u["title"]) for u in got], [("survival", "Clay filter"), ("medical", "Wound wash")])

    def test_book_counts_come_from_the_index(self):
        from core.library.library_index import LibraryIndex
        from core.library.library_map import book_counts
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "lib.sqlite")
            LibraryIndex(path).build([{"content": "boil water", "domain": "survival", "source": "sas"},
                                      {"content": "more water", "domain": "survival", "source": "sas"},
                                      {"content": "splint", "domain": "medical", "source": "wntd"}])
            db = sqlite3.connect(path)
            self.assertEqual(sorted(db.execute("SELECT * FROM books").fetchall()),
                             [("medical", "wntd", 1), ("survival", "sas", 2)])
            db.execute("DROP TABLE books")                   # an index from before: counted instead
            db.commit()
            db.close()
            self.assertEqual(book_counts(path), {("survival", "sas"): 2, ("medical", "wntd"): 1})


class TestChats(unittest.TestCase):
    def test_day_groups(self):
        from ui.chat.chats_panel import _group
        now = datetime.now()
        self.assertEqual([_group((now - timedelta(days=d)).isoformat()) for d in (0, 1, 3, 30)],
                         ["Today", "Yesterday", "This week", "Earlier"])
        self.assertEqual(_group("not a date"), "Earlier")

    def test_switcher_searches_every_section_newest_first(self):
        _app()
        from ui.chat.chat_switcher import ChatSwitcher, _snippet
        tabs = _Tabs([_Tab("survival", "Survival", [], [_chat(1, "Water from a stream", 3), _chat(2, "Bow drill", 1)]),
                      _Tab("wikipedia", "Search", [], [_chat(9, "not a chat section", 0)]),
                      _Tab("medical", "Medical", [], [_chat(3, "Wound wash with boiled water", 0)])])
        sw = ChatSwitcher(tabs)
        self.assertEqual([c["id"] for _, _, c in sw.chats("")], ["c3", "c2", "c1"])
        self.assertEqual([c["id"] for _, _, c in sw.chats("water")], ["c3", "c1"])
        self.assertEqual(sw._list.count(), 3)
        # The snippet shows where the words are, not the title again
        self.assertEqual(_snippet(_chat(4, "Bow drill in the rain", 0), ["minute"]), "Boil it for a minute.")
        sw._box.setText("bow")
        sw._pick(sw._list.item(0))
        self.assertEqual(sw.chosen, ("survival", "c2"))


class TestPanelAndThemes(unittest.TestCase):
    def test_info_panel_has_its_own_close_button(self):
        _app()
        from PySide6.QtWidgets import QPushButton
        from core.you.memory import Memory
        from ui.panels.sidebar import Sidebar
        with tempfile.TemporaryDirectory() as d:
            old = os.getcwd()
            os.chdir(d)
            try:
                bar = Sidebar(Memory())
                hits = []
                bar.close_requested.connect(lambda: hits.append(1))
                close = next(b for b in bar.findChildren(QPushButton) if "Ctrl+I" in b.toolTip())
                close.click()
                self.assertEqual(hits, [1])
            finally:
                os.chdir(old)

    def test_scan_lines_only_on_the_retro_themes_and_switchable(self):
        from ui import theme
        theme.state.scanlines = True
        for name, info in theme.THEME_INFO.items():
            theme.state.name = name
            self.assertEqual(theme.scanlines(), bool(info.get("retro")), name)
            self.assertTrue(info["label"] and info["font"])
        theme.state.name = "crt"
        theme.state.scanlines = False
        self.assertFalse(theme.scanlines())
        theme.state.name, theme.state.scanlines = "dark", True


class TestGlobe(unittest.TestCase):
    def test_the_built_in_world_and_what_faces_you(self):
        _app()
        import numpy as np
        from ui.dialogs.globe_view import GlobeWidget, world_layers
        layers = world_layers()
        self.assertGreater(len(layers["land"]), 1000)
        lon, lat = np.degrees(np.concatenate(layers["land"])).T
        self.assertTrue(-180.5 <= lon.min() and lon.max() <= 180.5 and -90.5 <= lat.min() and lat.max() <= 90.5)
        g = GlobeWidget("wireframe")
        g.face(53.0, -8.0)
        pts = np.radians(np.array([[-8.0, 53.0], [172.0, -53.0]]))      # Ireland, and its far side
        xs, ys, cosc = g._project(pts, 100, 0, 0)
        self.assertAlmostEqual(xs[0], 0, places=6)
        self.assertGreater(cosc[0], 0.99)
        self.assertLess(cosc[1], 0)
        self.assertAlmostEqual(float(np.hypot(xs[1], ys[1])), 100, places=3)   # pushed onto the edge


if __name__ == "__main__":
    unittest.main()
