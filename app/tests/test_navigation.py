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

    def test_scan_lines_on_every_theme_and_switchable(self):
        from ui import theme
        from core.app.config import Config
        self.assertTrue(Config().scanlines)                                 # on by default
        theme.state.scanlines = True
        for name, info in theme.THEME_INFO.items():
            theme.state.name = name
            self.assertTrue(theme.scanlines(), name)
            self.assertTrue(info["label"] and info["font"])
        theme.state.name = "crt"
        theme.state.scanlines = False
        self.assertFalse(theme.scanlines())
        theme.state.name, theme.state.scanlines = "dark", True

    def test_teletype_is_gone_and_its_users_get_cassette(self):
        from ui import theme
        self.assertNotIn("teletype", theme.THEMES)
        self.assertEqual(theme.resolve("teletype"), "cassette")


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


class TestReadIt(unittest.TestCase):
    """Owner, 2026-12-03: "on the library clicking read it should just open the pure pdf"."""

    def test_read_it_opens_the_book_in_the_reader_here(self):
        """Owner, 2026-12-03: "install a pdf viewer onto the app itself" — "like a book"."""
        _app()
        from pathlib import Path
        import pymupdf
        from core.library import search_all
        from ui.panels.library_panel import LibraryPanel
        old = os.getcwd()
        tmp = tempfile.mkdtemp()
        os.chdir(tmp)
        search_all._files.clear()
        try:
            Path("knowledge_base/survival").mkdir(parents=True)
            doc = pymupdf.open()
            for i in range(9):
                doc.new_page().insert_text((72, 72), f"Page {i + 1}: a tourniquet stops bleeding" if i == 6
                                           else f"Page {i + 1}")
            doc.save("knowledge_base/survival/Bushcraft Basics.pdf")
            panel = LibraryPanel(None, lambda: None, lambda *a: [], lambda *a: [])
            panel.resize(1200, 800)
            panel._read("b:survival/bushcraft_basics", "Bushcraft Basics")
            r = panel.reader
            self.assertIsNotNone(r)
            self.assertIs(panel.stack.currentWidget(), r)
            self.assertTrue(panel.views.isHidden())
            self.assertEqual(r.pages.count, 9)
            self.assertEqual(r.spread(), [None, 0])              # an open book: page 1 alone on the right
            r.turn(1)
            self.assertEqual(r.spread(), [1, 2])
            r.turn(-1)
            self.assertEqual(r.spread(), [None, 0])
            r._find.setText("tourniquet")
            r._find_next(1)
            for _ in range(20):
                QApplication_process()
            self.assertEqual(r._found, [6])
            self.assertIn(6, r.spread())
            self.assertTrue(r.hits[6])
            panel.close_book()                                   # ‹ Library
            self.assertIsNone(panel.reader)
            self.assertFalse(panel.views.isHidden())
            # It remembers where you were
            from core.library import book_pages
            self.assertEqual(book_pages.last_page(str(Path("knowledge_base/survival/Bushcraft Basics.pdf"))), 6)
            # No file for it (a note): the Search view looks it up instead
            panel.views.setCurrentIndex(1)
            panel._read("n:Water notes", "Water notes")
            self.assertIsNone(panel.reader)
            self.assertEqual(panel.views.currentIndex(), 0)
            self.assertEqual(panel.search._box.text(), "Water notes")
        finally:
            os.chdir(old)
            search_all._files.clear()

    def test_text_guides_and_page_pictures_open_as_pages_too(self):
        _app()
        from pathlib import Path
        from core.library import book_pages
        tmp = Path(tempfile.mkdtemp())
        guide = tmp / "soap.md"
        guide.write_text("# Soap\n\n" + "Mix the lye into the water, never the other way round. " * 400)
        pages = book_pages.open_book(str(guide))
        self.assertIsInstance(pages, book_pages.TextPages)
        self.assertGreater(pages.count, 2)
        self.assertFalse(pages.render(0, 400).isNull())
        self.assertTrue(any(pages.find(i, "lye") for i in range(pages.count)))
        # No PDF reader on this device (the phone): the page pictures ingest saved
        imgs = tmp / "kb" / "survival" / "_images"
        imgs.mkdir(parents=True)
        from PySide6.QtGui import QImage, QColor
        for n in (1, 2, 10):
            im = QImage(60, 80, QImage.Format_RGB32)
            im.fill(QColor("white"))
            im.save(str(imgs / f"sas_p{n:03d}.jpg"))
        found = book_pages.page_pictures("survival", "sas", kb=tmp / "kb")
        self.assertEqual([f.name for f in found], ["sas_p001.jpg", "sas_p002.jpg", "sas_p010.jpg"])


def QApplication_process():
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()


class TestRemovingSections(unittest.TestCase):
    """Owner, 2026-12-03: "what about removing categories added"."""

    def test_only_added_sections_can_go_and_the_chat_section_opens(self):
        from unittest import mock
        from core.you import tabs as tabs_mod
        tmp = tempfile.mkdtemp()
        with mock.patch.object(tabs_mod, "TABS_PATH", os.path.join(tmp, "tabs.json"), create=True):
            tm = tabs_mod.TabManager()
            tm.save = lambda: None
            added = tm.add_custom_tab("Beekeeping", "folder", "bees")
            tm.set_active(added.id)
            self.assertFalse(tm.remove_custom_tab("survival"))          # built in: stays
            self.assertTrue(tm.remove_custom_tab(added.id))
            self.assertIsNone(tm.get_tab(added.id))
            self.assertEqual(tm.active_tab_id, "prometheus")

    def test_right_click_offers_delete_only_on_added_sections(self):
        _app()
        from ui.chat.nav_panel import NavPanel
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget

        class T:
            def __init__(self, id, custom):
                self.id, self.name, self.icon, self.custom = id, id.title(), "", custom

        class TM:
            tabs = [T("prometheus", False), T("survival", False), T("custom_bees_2", True)]
            active_tab_id = "prometheus"

        nav = NavPanel(TM(), QWidget())
        self.assertEqual(nav._items["custom_bees_2"].contextMenuPolicy(), Qt.CustomContextMenu)
        self.assertNotEqual(nav._items["survival"].contextMenuPolicy(), Qt.CustomContextMenu)


class TestIconRail(unittest.TestCase):
    """Owner, 2026-12-03: layout "B" (icon rail + the section's chats), and
    "allow to change the icon for newly created categories"."""

    def _tabs(self):
        from unittest import mock
        from core.you import tabs as tabs_mod
        tmp = tempfile.mkdtemp()
        patch = mock.patch.object(tabs_mod, "TABS_PATH", os.path.join(tmp, "tabs.json"))
        patch.start()
        self.addCleanup(patch.stop)
        tm = tabs_mod.TabManager()
        tm.save = lambda: None
        return tm

    def test_rail_holds_chat_sections_only(self):
        """Layout "C" (2026-12-03): Library and Review are pages now, not rail items."""
        _app()
        from ui.chat.chats_panel import ChatsPanel
        from ui.chat.nav_panel import NavPanel
        tm = self._tabs()
        nav = NavPanel(tm, ChatsPanel())
        top = [nav._list_lay.itemAt(i).widget() for i in range(nav._list_lay.count())]
        ids = [w.tab_id for w in top if w is not None and getattr(w, "tab_id", "")]
        self.assertEqual(ids[:2], ["prometheus", "coding"])        # (owner: coding right under companion)
        self.assertNotIn("wikipedia", ids)
        # Only the walkie-talkie is pinned at the bottom, hidden until this computer is a Hub
        bottom = [nav._bottom_lay.itemAt(i).widget() for i in range(nav._bottom_lay.count())]
        self.assertEqual([w.tab_id for w in bottom], ["walkie"])
        self.assertTrue(bottom[0].isHidden())
        self.assertNotIn("review", nav._items)
        nav.set_active("survival")
        self.assertFalse(nav.column.isHidden())
        self.assertEqual(nav._head_name.text(), "Survival")
        self.assertIn("Water", nav._head_blurb.text())
        nav.set_active("wikipedia")                   # Library has its own screen: no chat column
        self.assertTrue(nav.column.isHidden())
        nav.set_label("review", "Review (4)")                 # nothing to label: no error
        nav.set_active("survival")
        nav.fold()                                            # just the rail, and a way back
        self.assertTrue(nav.column.isHidden())
        self.assertFalse(nav._unfold.isHidden())
        nav._unfold.click()
        self.assertFalse(nav.column.isHidden())

    def test_your_sections_can_get_another_icon_and_name(self):
        _app()
        from ui.chat.icon_picker import CHOICES, IconGrid
        from ui import icons
        tm = self._tabs()
        bees = tm.add_custom_tab("Bees", "folder", "keeping bees")
        self.assertTrue(tm.set_custom_icon(bees.id, "bug"))
        self.assertEqual(icons.section_icon(bees.id, bees.icon), "bug")
        self.assertFalse(tm.set_custom_icon("survival", "bug"))           # built-in: fixed
        self.assertTrue(tm.rename_custom_tab(bees.id, "Beekeeping"))
        self.assertEqual(tm.get_tab(bees.id).name, "Beekeeping")
        self.assertTrue(all(os.path.exists(os.path.join(icons.ICON_DIR, n + ".svg")) for n, _ in CHOICES))
        grid = IconGrid("bug")
        self.assertEqual(grid.chosen, "bug")
        buttons = grid.findChildren(type(grid.findChild(object, "iconChoice")))
        fish = next(b for b in buttons if b.toolTip() == "Fishing")
        fish.click()
        self.assertEqual(grid.chosen, "fish")
        from ui.chat.nav_panel import blurb
        self.assertEqual(blurb(bees), "keeping bees")


class TestSelectionLook(unittest.TestCase):
    """Owner, 2026-12-03, option 4: selected = filled background, the icon in
    amber — no coloured bar on the left of selected things."""

    def test_no_bars_on_selected_or_checked_things(self):
        import re
        from pathlib import Path
        qss = (Path(__file__).resolve().parent.parent / "ui" / "style.qss").read_text(encoding="utf-8")
        qss = re.sub(r"/\*.*?\*/", "", qss, flags=re.S)
        for block in re.finditer(r"([^{}]+)\{([^}]*)\}", qss):
            selector, body = block.group(1), block.group(2)
            if re.search(r":(selected|checked)|chosen", selector) and "::indicator" not in selector:
                self.assertNotRegex(body, r"border(-left)?:\s*\d+px solid @(accent|danger)",
                                    selector.strip())

    def test_checked_buttons_draw_their_icon_in_amber(self):
        _app()
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QPushButton
        from ui import icons, theme
        b = QPushButton()
        b.setCheckable(True)
        icons.put(b, "flame")
        off = b.icon().pixmap(18, 18, QIcon.Normal, QIcon.Off).toImage()
        on = b.icon().pixmap(18, 18, QIcon.Normal, QIcon.On).toImage()
        self.assertNotEqual(off, on)
        colours = {on.pixelColor(x, y).name() for x in range(on.width()) for y in range(on.height())
                   if on.pixelColor(x, y).alpha() == 255}
        self.assertIn(theme.color("accent").lower(), colours)
        plain = QPushButton()
        icons.put(plain, "flame")                                  # not checkable: no amber state
        self.assertEqual(plain.icon().pixmap(18, 18, QIcon.Normal, QIcon.On).toImage(),
                         plain.icon().pixmap(18, 18, QIcon.Normal, QIcon.Off).toImage())
