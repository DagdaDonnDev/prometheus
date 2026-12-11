"""
The left bar of a page (layout "C", owner picked 2026-12-03): the page's own
name and icon at the top with a fold button, then its sub pages and switches
in groups.

    ┌──────────────────────┐   folded:  ┌────┐
    │ ⚙ Settings      [◧]  │            │[◧] │
    │ About you            │            │ 👤 │
    │ Assistant            │            │ 💬 │
    │ Model   ← chosen     │            │ ⚙  │
    │ …                    │            │ …  │
    └──────────────────────┘            └────┘

Three kinds of group:
  "one"     pick one (the page shows it)          → picked(key)
  "switch"  each on or off (map layers)            → toggled(key, on)
  "action"  does something once                    → acted(key)
Chosen and switched-on items: raised fill and an amber icon (the app's one
way of showing "selected"); never a coloured bar or coloured words.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ui import icons, theme

WIDE = 230
NARROW = 60


class PageBar(QFrame):
    picked = Signal(str)
    toggled = Signal(str, bool)
    acted = Signal(str)
    fold_changed = Signal(bool)

    def __init__(self, title: str, icon: str, folded: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("navRail")
        self._items = {}            # key → (button, words, icon)
        self._headings = []         # (label, rule)
        self._groups = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 10, 8, 10)
        outer.setSpacing(6)

        # Step 1: the page's name, and the fold button
        top = QHBoxLayout()
        top.setSpacing(theme.GAP)
        self._title = icons.heading(title, icon, "title")
        top.addWidget(self._title, 1)
        self._fold = QPushButton()
        self._fold.setObjectName("smallBtn")
        theme.fix_square(self._fold, "row")
        icons.put(self._fold, "panel-right", tip="Fold the bar")
        self._fold.clicked.connect(lambda: self.set_folded(not self.folded))
        top.addWidget(self._fold, 0, Qt.AlignRight)
        outer.addLayout(top)

        # Step 2: the groups (scroll when there are more than fit)
        scroll = QScrollArea()
        scroll.setObjectName("railScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("railHolder")
        self._lay = QVBoxLayout(holder)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        self._lay.addStretch(1)
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)

        self.folded = False
        self.set_folded(folded, tell=False)

    # ── Building ───────────────────────────────────────────────────────────

    def add_group(self, heading: str, items, mode: str = "one"):
        """items: [(key, words, icon)] or [(key, words, icon, on)] for switches."""
        at = self._lay.count() - 1                    # before the stretch
        if heading:
            label = QLabel(heading)
            label.setObjectName("navHeading")
            rule = QFrame()
            rule.setObjectName("railRule")
            rule.setFixedHeight(1)
            self._lay.insertWidget(at, label)
            self._lay.insertWidget(at + 1, rule)
            at += 2
            self._headings.append((label, rule))
        group = QButtonGroup(self)
        group.setExclusive(mode == "one")
        for entry in items:
            key, words, icon = entry[:3]
            b = QPushButton(words)
            b.setObjectName("navItem")
            b.setCheckable(mode != "action")
            b.setCursor(Qt.PointingHandCursor)
            icons.put(b, icon)
            theme.fix_height(b, "row")
            if mode == "switch":
                b.setChecked(bool(entry[3]) if len(entry) > 3 else True)
                b.toggled.connect(lambda on, k=key: self.toggled.emit(k, on))
            elif mode == "one":
                group.addButton(b)
                b.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            else:
                b.clicked.connect(lambda _=False, k=key: self.acted.emit(k))
            self._lay.insertWidget(at, b)
            at += 1
            self._items[key] = (b, words, icon)
        if heading:
            self._lay.insertSpacing(at, 6)
        self._groups.append(group)
        self._apply_fold()

    def set_group(self, name: str, heading: str, items, mode: str = "one"):
        """A group that changes (Tools › Your tools): the old one out, this one in (none if no items)."""
        for w in self.__dict__.setdefault("_named", {}).pop(name, []):
            for key, (b, _, _) in list(self._items.items()):
                if b is w:
                    del self._items[key]
            for pair in list(self._headings):
                if w in pair:
                    self._headings.remove(pair)
            self._lay.removeWidget(w)
            w.hide()
            w.setParent(None)
            w.deleteLater()
        if not items:
            return
        before = {self._lay.itemAt(i).widget() for i in range(self._lay.count())}
        self.add_group(heading, items, mode)
        self._named[name] = [self._lay.itemAt(i).widget() for i in range(self._lay.count())
                             if self._lay.itemAt(i).widget() is not None
                             and self._lay.itemAt(i).widget() not in before]

    # ── Changing ───────────────────────────────────────────────────────────

    def set_checked(self, key: str, on: bool = True):
        """Show an item as chosen / switched on, without telling anyone."""
        b = self._items.get(key, (None,))[0]
        if b is not None and b.isCheckable():
            b.blockSignals(True)
            b.setChecked(on)
            b.blockSignals(False)

    def only(self, key: str):
        """This item chosen and every other pick-one item not (across groups)."""
        for group in self._groups:
            if not group.exclusive():
                continue
            group.setExclusive(False)
            for b in group.buttons():
                b.blockSignals(True)
                b.setChecked(b is self.button(key))
                b.blockSignals(False)
            group.setExclusive(True)

    def checked(self) -> str:
        """The item picked in a pick-one group ("" if none)."""
        for key, (b, _, _) in self._items.items():
            if b.isCheckable() and b.isChecked() and b.group() is not None:
                return key
        return ""

    def set_words(self, key: str, words: str):
        """New words for an item ("Review (4)")."""
        if key in self._items:
            b, _, icon = self._items[key]
            self._items[key] = (b, words, icon)
            self._apply_fold()

    def button(self, key: str):
        return self._items.get(key, (None,))[0]

    def set_folded(self, folded: bool, tell: bool = True):
        self.folded = folded
        self._apply_fold()
        if tell:
            self.fold_changed.emit(folded)

    def _apply_fold(self):
        """Folded: icons only (the words become each one's tooltip), headings
        become thin lines, the bar shrinks to NARROW."""
        f = self.folded
        self.setFixedWidth(NARROW if f else WIDE)
        self._title.setVisible(not f)
        icons.put(self._fold, "panel-right", tip="Open the bar" if f else "Fold the bar")
        for label, rule in self._headings:
            label.setVisible(not f)
            rule.setVisible(f)
        for b, words, _ in self._items.values():
            b.setText("" if f else words)
            b.setToolTip(words if f else "")
            b.setAccessibleName(words)
            if f:
                theme.fix_square(b, "row")
            else:
                b.setMinimumWidth(0)
                b.setMaximumWidth(16777215)
