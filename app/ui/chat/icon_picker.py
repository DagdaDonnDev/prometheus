"""
Choosing an icon for a section you made: a grid of icons, one tap each.

Used by New section and by "Change icon…" (right-click a section of your
own in the rail; phone: press and hold). The icons are Lucide's (in
assets/icons); each has a plain name as its tooltip and accessible name.
"""

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QButtonGroup, QVBoxLayout, QWidget,
)

from core.app.platform_info import PHONE_LAYOUT
from ui import icons, theme
from ui.layout_helpers import size_dialog

CHOICES = [
    ("folder", "Folder"), ("house", "Home"), ("users", "People"), ("baby", "Children"),
    ("heart", "Health"), ("hand-heart", "Care"), ("paw-print", "Animals"), ("cat", "Cats"),
    ("dog", "Dogs"), ("bird", "Birds"), ("fish", "Fishing"), ("egg", "Poultry"),
    ("flower-2", "Garden"), ("leaf", "Plants"), ("tree-pine", "Forest"), ("apple", "Fruit"),
    ("carrot", "Vegetables"), ("wheat", "Grain"), ("utensils", "Cooking"), ("coffee", "Drinks"),
    ("music", "Music"), ("book-open", "Reading"), ("graduation-cap", "Learning"), ("palette", "Art"),
    ("camera", "Photos"), ("gamepad-2", "Games"), ("dumbbell", "Fitness"), ("swords", "Defence"),
    ("shield", "Security"), ("key", "Keys"), ("coins", "Trade"), ("scissors", "Crafts"),
    ("shirt", "Clothing"), ("wrench", "Repairs"), ("battery", "Power"), ("fuel", "Fuel"),
    ("radio", "Radio"), ("waves", "Water"), ("mountain", "Outdoors"), ("tent", "Camping"),
    ("bike", "Cycling"), ("sailboat", "Boats"), ("anchor", "Sea"), ("flask-conical", "Science"),
    ("bug", "Insects"), ("star", "Favourites"), ("factory", "Industry"), ("warehouse", "Storage"),
    ("church", "Faith"), ("landmark", "Community"),
]


class IconGrid(QWidget):
    """Every choice as a square button; exactly one is chosen (`chosen`)."""

    def __init__(self, current: str = "folder", parent=None):
        super().__init__(parent)
        self.chosen = current if any(n == current for n, _ in CHOICES) else "folder"
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        columns = 6 if PHONE_LAYOUT else 10
        for i, (name, words) in enumerate(CHOICES):
            b = QPushButton()
            b.setObjectName("iconChoice")
            b.setCheckable(True)
            theme.fix_square(b, "action")
            icons.put(b, name, "text_muted", "toolbar", tip=words)
            b.setChecked(name == self.chosen)
            b.clicked.connect(lambda _=False, n=name: setattr(self, "chosen", n))
            self._group.addButton(b)
            grid.addWidget(b, i // columns, i % columns)


class ChangeIconDialog(QDialog):
    def __init__(self, section_name: str, current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change icon")
        size_dialog(self, 460, 0, 500, 0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 16)
        lay.setSpacing(theme.GAP * 2)
        lay.addWidget(icons.heading(f"Icon for {section_name}", current))
        self.grid = IconGrid(current)
        lay.addWidget(self.grid)
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("quietBtn")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Use this icon")
        save.setObjectName("primaryBtn")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        for b in (cancel, save):
            theme.fix_height(b, "action")
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)

    def chosen(self) -> str:
        return self.grid.chosen
