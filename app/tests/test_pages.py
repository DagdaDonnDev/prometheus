"""
Layout "C" (owner picked it, 2026-12-03): pages along the top, each page's
sub pages in a left bar that folds, Settings as a page that saves as you go.
"""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class TestPageBar(unittest.TestCase):
    def test_groups_fold_and_tell(self):
        _app()
        from ui.page_bar import NARROW, WIDE, PageBar
        bar = PageBar("Map", "map")
        bar.add_group("View", [("flat", "Flat map", "map"), ("globe", "Globe", "earth")], "one")
        bar.add_group("Show", [("rivers", "Rivers", "waves", True), ("borders", "Borders", "flag", False)], "switch")
        bar.add_group("You", [("home", "Go to where I am", "map-pin")], "action")
        got = []
        bar.picked.connect(lambda k: got.append(("picked", k)))
        bar.toggled.connect(lambda k, on: got.append(("toggled", k, on)))
        bar.acted.connect(lambda k: got.append(("acted", k)))
        bar.button("globe").click()
        bar.button("borders").click()
        bar.button("home").click()
        self.assertEqual(got, [("picked", "globe"), ("toggled", "borders", True), ("acted", "home")])
        self.assertTrue(bar.button("globe").isChecked())
        self.assertFalse(bar.button("flat").isChecked())          # pick one: the other goes off
        self.assertTrue(bar.button("rivers").isChecked())         # switches stay as they are
        bar.set_checked("flat")                                    # shown, nobody told
        self.assertEqual(len(got), 3)
        # Folding: icons only, the words as tooltips; and back
        self.assertEqual(bar.width() if bar.isVisible() else bar.minimumWidth(), WIDE)
        folds = []
        bar.fold_changed.connect(folds.append)
        bar._fold.click()
        self.assertEqual((bar.minimumWidth(), bar.maximumWidth()), (NARROW, NARROW))
        self.assertEqual(bar.button("rivers").text(), "")
        self.assertEqual(bar.button("rivers").toolTip(), "Rivers")
        bar.set_words("rivers", "Rivers (2)")
        self.assertEqual(bar.button("rivers").toolTip(), "Rivers (2)")
        bar._fold.click()
        self.assertEqual(bar.button("rivers").text(), "Rivers (2)")
        self.assertEqual(folds, [True, False])


class TestSettingsPage(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.tmp = tempfile.mkdtemp()
        os.chdir(self.tmp)
        os.makedirs("memory")

    def tearDown(self):
        os.chdir(self.old)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_changes_are_kept_as_you_make_them(self):
        app = _app()
        import time
        from core.app.config import Config
        from core.you.memory import Memory
        from ui.dialogs.settings_dialog import SettingsPage
        from ui.dialogs.settings_dialog import SettingsForms
        cfg, mem = Config(), Memory()
        page = SettingsPage(cfg, mem)
        keys = [k for k, _, _ in page.sections()]
        self.assertEqual(keys[0], "_build_user_tab")
        self.assertNotIn("_build_about_tab", keys)                 # the window adds it last
        page.add_about()
        self.assertEqual([k for k, _, _ in page.sections()][-1], "_build_about_tab")
        told = []
        page.changed.connect(lambda: told.append(1))
        # A field changes → a moment later everything is saved and the window told
        page._name_edit.setText("Ash")
        page._name_edit.editingFinished.emit()
        page._text_scale.setCurrentIndex(page._text_scale.findData(115))
        end = time.time() + 2
        while not told and time.time() < end:
            app.processEvents()
            time.sleep(0.02)
        self.assertEqual(len(told), 1)                             # one save for both changes
        self.assertEqual(mem.data["user"]["name"], "Ash")
        self.assertEqual(cfg.text_scale, 115)
        # Opening the page again shows memory as it is now, and that isn't a change
        mem.data["user"]["name"] = "Rowan"
        page.refresh()
        self.assertEqual(page._name_edit.text(), "Rowan")
        self.assertFalse(page._later.isActive())
        # Leaving with a change still waiting: saved at once
        page._day_spin.setValue(9)
        self.assertTrue(page._later.isActive())
        page.flush()
        self.assertEqual(mem.data["user"]["day_count"], 9)
        self.assertTrue(issubclass(SettingsPage, SettingsForms))


class TestPagesHoldTheirViews(unittest.TestCase):
    def test_library_views_are_picked_from_outside(self):
        _app()
        from ui.panels.library_panel import LibraryPanel
        panel = LibraryPanel(None, lambda: None, lambda *a: [], lambda *a: [])
        panel.use_outside_switch()
        self.assertTrue(panel.views.isHidden())
        panel.show_view(1)
        self.assertIs(panel.stack.currentWidget(), panel.mind_map)
        panel.show_view(0)
        self.assertIs(panel.stack.currentWidget(), panel.search)

    def test_compact_map_keeps_search_and_zoom_only(self):
        _app()
        from core.app.map_engine import MapEngine
        from ui.dialogs.map_view import MapWidget
        w = MapWidget(MapEngine(), compact=True)
        self.assertTrue(w.view_switch.isHidden())
        self.assertTrue(w.wire_btn.isHidden() and w.grid_btn.isHidden())
        self.assertTrue(all(b.isHidden() for b in w.layer_btns.values()))
        self.assertFalse(w._search.isHidden())
        # the switches still work when the left bar presses them
        w.layer_btns["rivers"].setChecked(False)
        self.assertFalse(w.canvas.layers_shown["rivers"])


if __name__ == "__main__":
    unittest.main()
