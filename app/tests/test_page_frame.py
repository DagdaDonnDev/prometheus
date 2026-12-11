"""
One frame for every page (ui/page_frame): the header with its intro line, the main
button far right, the same margins (owner, 2026-12-11: "more congruency between tabs").
"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class TestPageFrame(unittest.TestCase):
    def test_header_order_and_intro(self):
        _app()
        from ui import page_frame
        h = page_frame.PageHeader("People", "contact", "A card for each person.")
        box = h.search("Find…")
        h.action("Remove", "trash-2")
        main = h.action("Add person", "user-round", primary=True)
        right = [h._right.itemAt(i).widget() for i in range(h._right.count())]
        self.assertEqual(right[0], box)                            # search first
        self.assertEqual(right[-1], main)                          # the main button far right
        self.assertEqual(main.objectName(), "primaryBtn")
        self.assertEqual(h.intro.text(), "A card for each person.")
        self.assertFalse(h.intro.isHidden())

    def test_building_a_header_opens_no_windows(self):
        # Owner, 2026-12-11: "when pressing settings a number of windows appear and
        # delete themselves" — the intro label was shown before it had a parent.
        app = _app()
        from PySide6.QtWidgets import QWidget
        from ui import page_frame
        from PySide6.QtCore import QObject, QEvent
        shown = []

        class Watch(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow():
                    shown.append(obj.objectName())
                return False

        watch = Watch()
        app.installEventFilter(watch)
        try:
            h = page_frame.PageHeader("People", "contact", "A card for each person.")
            h.set_side("3 people")
            h.set_intro("Another line.")
        finally:
            app.removeEventFilter(watch)
        self.assertEqual(shown, [])

    def test_every_tool_and_settings_section_has_the_header(self):
        _app()
        from ui.page_frame import PageHeader, MARGINS
        from ui.panels.tools_page import ToolsPage, TOOLS
        tools = ToolsPage(where=lambda: None)
        for key, words, _ in TOOLS:
            tools.show_tool(key)
            heads = tools.currentWidget().findChildren(PageHeader)
            self.assertEqual(len(heads), 1, key)
            self.assertTrue(heads[0].intro.text(), key)            # every page says what it's for
            self.assertEqual(heads[0].heading.text_label.text(), words)

    def test_pages_use_the_shared_margins(self):
        _app()
        from ui import page_frame
        from ui.panels.journal_page import JournalPage
        from ui.panels.people_page import PeoplePage
        import tempfile
        from core.you.journal import Journal
        from core.you.people import People
        tmp = tempfile.mkdtemp()
        for page in (JournalPage(journal=Journal(os.path.join(tmp, "j.sqlite"))),
                     PeoplePage(people=People(os.path.join(tmp, "people")))):
            m = page.layout().contentsMargins()
            self.assertEqual((m.left(), m.top(), m.right(), m.bottom()), page_frame.MARGINS)
            self.assertEqual(len(page.findChildren(page_frame.PageHeader)), 1)


if __name__ == "__main__":
    unittest.main()
