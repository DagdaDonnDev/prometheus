"""
One frame for every page (owner, 2026-12-11: "each page seems to have different style
rules for order of things, and functions — more congruency between tabs").

The rules, the same on every page:
  1. A header at the top: the page's icon and name, and ONE intro line under it
     saying what the page is for. Help belongs there, not at the bottom.
  2. On the header's right, in this order: a count or status ("Question 1 of 5"),
     a search box that filters this page, then the page's buttons — the one main
     (amber) button last, at the far right. At most one main button a page.
  3. A page's own toolbar (the map's search and zoom, the mind map's find) sits
     straight under the header.
  4. The same margins everywhere (MARGINS) and the same gap between parts
     (SPACING). Forms and text are no wider than READ_WIDTH, left-aligned; maps,
     boards and lists may use the whole width.
  5. Anything that deletes for good sits at the bottom of the page, on its own.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ui import icons, theme

MARGINS = (32, 24, 32, 24)       # left, top, right, bottom — every page
SPACING = 12                     # between the parts of a page
READ_WIDTH = 760                 # forms and text: no wider than this
SEARCH_WIDTH = 260               # a search box in the header


class PageHeader(QWidget):
    """Icon + name, the intro line, and (right) status · search · buttons."""

    def __init__(self, title: str, icon: str, intro: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("pageHeader")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(theme.GAP)
        self.heading = icons.heading(title, icon, "heading")
        row.addWidget(self.heading)
        row.addStretch()
        # Step 1: the right side, filled left to right — status, search, buttons
        self.side = QLabel()
        self.side.setObjectName("infoLabel")
        self.side.hide()
        row.addWidget(self.side)
        self._right = QHBoxLayout()
        self._right.setSpacing(theme.GAP)
        row.addLayout(self._right)
        v.addLayout(row)
        # Step 2: the intro line
        self.intro = QLabel(intro)
        self.intro.setObjectName("infoLabel")
        self.intro.setWordWrap(True)
        v.addWidget(self.intro)              # parent first: showing a parentless label opens it as a window
        if not intro:
            self.intro.hide()

    def set_title(self, text: str):
        self.heading.text_label.setText(text)

    def set_icon(self, name: str):
        if self.heading.icon_label is not None:
            icons.label(self.heading.icon_label, name, "text_muted", "button")

    def set_intro(self, text: str):
        self.intro.setText(text)
        self.intro.setVisible(bool(text))

    def set_side(self, text: str):
        self.side.setText(text)
        self.side.setVisible(bool(text))

    def search(self, placeholder: str, width: int = SEARCH_WIDTH) -> QLineEdit:
        box = QLineEdit()
        box.setPlaceholderText(placeholder)
        box.setClearButtonEnabled(True)
        box.setFixedWidth(width)
        theme.fix_height(box, "row")
        self._right.addWidget(box)
        return box

    def action(self, text: str, icon: str = None, slot=None, primary: bool = False, tip: str = "") -> QPushButton:
        """A page button; the main one (primary) is added last so it ends up far right."""
        b = QPushButton(text)
        b.setObjectName("primaryBtn" if primary else "quietBtn")
        if icon:
            icons.put(b, icon, "on_accent" if primary else "text", tip=tip or None)
        theme.fix_height(b, "row")
        if slot is not None:
            b.clicked.connect(slot)
        self._right.addWidget(b)
        return b

    def add(self, widget: QWidget):
        """Anything else for the right side (a combo, a small switch)."""
        self._right.addWidget(widget)
        return widget


def body_layout(widget: QWidget, margins=MARGINS) -> QVBoxLayout:
    """The page's layout with the shared margins and gap."""
    v = QVBoxLayout(widget)
    v.setContentsMargins(*margins)
    v.setSpacing(SPACING)
    return v


def page(title: str, icon: str, intro: str = "", scroll: bool = True, width: int = READ_WIDTH):
    """
    A whole page → (outer widget, header, body layout). With `scroll`, everything
    scrolls together; `width` caps the body (0 = the whole width).
    """
    if scroll:
        outer = QScrollArea()
        outer.setWidgetResizable(True)
        outer.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        outer.setWidget(inner)
    else:
        outer = inner = QWidget()
    v = body_layout(inner)
    header = PageHeader(title, icon, intro)
    v.addWidget(header)
    if width:
        holder = QWidget()
        holder.setMaximumWidth(width)
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.setSpacing(SPACING)
        v.addWidget(holder)                 # (capped: Qt puts it at the left)
        v.addStretch()
        outer.header = header
        return outer, header, hv
    outer.header = header
    return outer, header, v
