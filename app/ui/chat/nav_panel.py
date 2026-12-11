"""
Left navigation — an icon rail of sections, and the open section's chats
beside it (owner picked layout "B", 2026-12-03).

    ┌──────┬──────────────────────┐
    │ help │ Survival             │   the rail: Quick help on top, then every
    │ ──── │ Water, fire, shelter │   section you can chat in, "+" for a new
    │ chat │ [ New chat ]  (find) │   one; Library and Review at the bottom
    │ fire │ Today                │   (they aren't chats)
    │ …    │   how do I purify…   │
    │  +   │ This week            │   the column: the open section's name, what
    │      │   …                  │   it's for, New chat, and its chats
    └──────┴──────────────────────┘

Since layout "C" (2026-12-03) this is the Chat page's left bar: Library
and Review are pages of their own (Library, You › Review), Quick help is in
the header, and the column has a fold button (just the rail).

Desktop: icons only (the name is the tooltip and the accessible name).
Phone:   the menu fills the screen, so each icon has its name under it.
         Tapping a section shows its chats here; tapping a chat (or New
         chat) opens it. Library, Review and Quick help open straight away.

Same signals and methods as the old TabBar, so the window drives it the
same way:
    tab_selected(id) · tab_add_requested · quick_access_requested
    tab_remove_requested(id) · tab_icon_requested(id) · tab_rename_requested(id)
    set_active(id) · set_label(id, text) · refresh()
Sections you added: right-click (phone: press and hold) → Change icon,
Rename, Delete section.
"""

import re

from PySide6.QtCore import Qt, Signal, QSize, QPointF
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QWidget, QToolButton, QScrollArea, QSizePolicy,
)

from core.app.platform_info import PHONE_LAYOUT
from ui import icons, theme
from ui.layout_helpers import press_and_hold

# Rail sections that aren't chats: pinned at the bottom, and no chat column
NOT_CHATS = ("wikipedia", "review", "messages")

# What each built-in section is for (the line under its name in the column)
SECTION_BLURBS = {
    "prometheus": "Talk about anything",
    "survival": "Water, fire, shelter, food, immediate threats",
    "medical": "Procedures, triage, wound care",
    "electronics": "Circuits, salvage, power, radio, solar",
    "navigation": "Finding your way, stars, terrain, weather",
    "farming": "Growing, preserving, animals",
    "build": "Construction, tools, fabrication",
    "chemistry": "Materials, metals, soap, synthesis",
    "coding": "Programming help, from what it studied",
}


def blurb(tab) -> str:
    """The line under a section's name: built-in ones from SECTION_BLURBS,
    your own from what you said it was for when you made it."""
    if tab.id in SECTION_BLURBS:
        return SECTION_BLURBS[tab.id]
    m = re.search(r"focused on: (.*?)\. Be helpful", getattr(tab, "system_prompt", "") or "")
    return m.group(1).strip() if m else ""


class _RailItem(QToolButton):
    """One section in the rail: its icon (and on a phone its name under it).
    The open one gets the accent bar on its left; `dot` marks things waiting
    (Review) with a small accent dot — never coloured words."""

    def __init__(self, tab_id: str, icon: str, name: str, tone: str = "text_muted", obj: str = "railItem"):
        super().__init__()
        self.tab_id, self.icon_name, self.tone = tab_id, icon, tone
        self.dot = False
        self.setObjectName(obj)
        self.setCheckable(obj == "railItem")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        size = theme.icon_px("toolbar")
        self.setIconSize(QSize(size, size))
        icons.put(self, icon, tone, "toolbar")
        if PHONE_LAYOUT:
            self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            self.setFixedSize(80, theme.height("foot"))
        else:
            self.setToolButtonStyle(Qt.ToolButtonIconOnly)
            theme.fix_square(self, "action")
        self.set_name(name)

    def set_name(self, name: str):
        self.name = name
        self.setText(name)
        self.setToolTip(name)
        self.setAccessibleName(name)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.dot:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.color("accent")))
            r = 4.0
            p.drawEllipse(QPointF(self.width() - r - 5, r + 5), r, r)
            p.end()


class PageButton(QToolButton):
    """A page along the top (Chat, Library, Map, You, Settings): icon and
    name; the open one raised with an amber icon. `dot` = something waiting
    there (Review on the You page)."""

    def __init__(self, name: str, icon: str):
        super().__init__()
        self.setObjectName("pageBtn")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        icons.put(self, icon, tip=name)
        self.setText(name)
        theme.fix_height(self, "action")
        self.dot = False

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.dot:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.color("accent")))
            r = 4.0
            p.drawEllipse(QPointF(self.width() - r - 4, r + 4), r, r)
            p.end()


class NavPanel(QFrame):
    tab_selected = Signal(str)
    tab_add_requested = Signal()
    quick_access_requested = Signal()
    tab_remove_requested = Signal(str)
    tab_icon_requested = Signal(str)
    tab_rename_requested = Signal(str)
    walkie_requested = Signal()                 # the radio at the bottom (Phone and Hub)

    def __init__(self, tab_manager, chats_panel, parent=None):
        super().__init__(parent)
        self.tab_manager = tab_manager
        self.setObjectName("navPanel")
        self._items = {}
        self._showing = None                        # the section whose chats the column shows

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Step 1: the rail (scrolls if there are more sections than fit)
        self._rail = QFrame()
        self._rail.setObjectName("navRail")
        rail_w = 88 if PHONE_LAYOUT else 56
        self._rail.setFixedWidth(rail_w)
        rail_outer = QVBoxLayout(self._rail)
        rail_outer.setContentsMargins(0, 10, 0, 10)
        rail_outer.setSpacing(6)
        self._quick = _RailItem("", "life-buoy", "Quick help", "danger", obj="railQuick")
        self._quick.setToolTip("Quick help — one-tap questions for urgent situations")
        self._quick.clicked.connect(self.quick_access_requested)
        rail_outer.addWidget(self._quick, 0, Qt.AlignHCenter)
        rule = QFrame()
        rule.setObjectName("railRule")
        rule.setFixedHeight(1)
        rail_outer.addWidget(rule)
        if not PHONE_LAYOUT:                        # desktop: Quick help is in the header
            self._quick.hide()
            rule.hide()
            # Folded (just the rail): this opens the chat list again
            self._unfold = _RailItem("", "panel-right", "Open the chat list", obj="railAdd")
            self._unfold.clicked.connect(lambda: self.show_section(self.tab_manager.active_tab_id))
            self._unfold.hide()
            rail_outer.insertWidget(0, self._unfold, 0, Qt.AlignHCenter)
        scroll = QScrollArea()
        scroll.setObjectName("railScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        holder = QWidget()
        holder.setObjectName("railHolder")
        self._list_lay = QVBoxLayout(holder)
        self._list_lay.setContentsMargins(0, 0, 0, 0)
        self._list_lay.setSpacing(6)
        scroll.setWidget(holder)
        rail_outer.addWidget(scroll, 1)
        self._bottom_lay = QVBoxLayout()
        self._bottom_lay.setSpacing(6)
        rail_outer.addLayout(self._bottom_lay)
        # Walkie-talkie: pinned at the bottom, shown while this computer is a Hub
        self._walkie = _RailItem("walkie", "radio", "Walkie-talkie")
        self._walkie.clicked.connect(self._walkie_clicked)
        self._walkie.hide()
        self._bottom_lay.addWidget(self._walkie, 0, Qt.AlignHCenter)
        outer.addWidget(self._rail)

        # Step 2: the column — the open section's name, what it's for, its chats
        self.column = QWidget()
        self.column.setObjectName("navColumn")
        col = QVBoxLayout(self.column)
        col.setContentsMargins(12, 12, 10, 0)
        col.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(theme.GAP)
        self._head_icon = QLabel()
        head.addWidget(self._head_icon)
        self._head_name = QLabel()
        self._head_name.setObjectName("headingText")
        head.addWidget(self._head_name, 1)
        if not PHONE_LAYOUT:
            # Fold: just the rail (any section in it opens the column again)
            from PySide6.QtWidgets import QPushButton
            self._fold = QPushButton()
            self._fold.setObjectName("smallBtn")
            theme.fix_square(self._fold, "row")
            icons.put(self._fold, "panel-right", tip="Fold the bar")
            self._fold.clicked.connect(self.fold)
            head.addWidget(self._fold)
        col.addLayout(head)
        self._head_blurb = QLabel()
        self._head_blurb.setObjectName("hint")
        self._head_blurb.setWordWrap(True)
        col.addWidget(self._head_blurb)
        self.chats_panel = chats_panel
        chats_panel.setParent(self.column)
        col.addWidget(chats_panel, 1)
        outer.addWidget(self.column, 1)

        self._fill()
        self.set_active(self.tab_manager.active_tab_id)

    # ── Building the rail ──────────────────────────────────────────────────

    def _fill(self):
        """Step 1: chat sections in order, then "+", then the pinned ones."""
        for tab in self.tab_manager.tabs:
            if tab.id in NOT_CHATS:
                continue
            self._add_item(tab, self._list_lay)
        self._add_btn = _RailItem("", "plus", "New section", "text_faint", obj="railAdd")
        if PHONE_LAYOUT:
            self._add_btn.setText("New")             # "New section" didn't fit under the icon
        self._add_btn.clicked.connect(self.tab_add_requested)
        self._list_lay.addWidget(self._add_btn, 0, Qt.AlignHCenter)
        self._list_lay.addStretch(1)
        # (Library and Review used to be pinned here; they're pages now —
        # Library, and You › Review)

    def _add_item(self, tab, lay):
        item = _RailItem(tab.id, icons.section_icon(tab.id, tab.icon), tab.name)
        item.clicked.connect(lambda _=False, tid=tab.id: self._clicked(tid))
        if getattr(tab, "custom", False):
            # Sections you added: change the icon, rename, delete —
            # right-click, or press and hold on a phone
            item.setContextMenuPolicy(Qt.CustomContextMenu)
            item.customContextMenuRequested.connect(lambda pos, it=item: self._menu(it, it.mapToGlobal(pos)))
            press_and_hold(item, lambda at, it=item: self._menu(it, at))
            if not PHONE_LAYOUT:
                item.setToolTip(f"{tab.name} — right-click to change its icon, rename or delete it")
        lay.addWidget(item, 0, Qt.AlignHCenter)
        self._items[tab.id] = item

    def _menu(self, item, at):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.addAction(icons.icon("image"), "Change icon…", lambda: self.tab_icon_requested.emit(item.tab_id))
        menu.addAction(icons.icon("pencil"), "Rename…", lambda: self.tab_rename_requested.emit(item.tab_id))
        menu.addSeparator()
        menu.addAction(icons.icon("trash-2", "danger"), "Delete section",
                       lambda: self.tab_remove_requested.emit(item.tab_id))
        menu.exec(at)

    def _clicked(self, tab_id: str):
        self.set_active(tab_id)
        self.tab_selected.emit(tab_id)

    # ── The column ─────────────────────────────────────────────────────────

    def show_section(self, tab_id: str):
        """The column shows this section (heading + its chats); hidden for
        Library and Review, which have their own screens."""
        tab = self.tab_manager.get_tab(tab_id) if hasattr(self.tab_manager, "get_tab") else \
            next((t for t in self.tab_manager.tabs if t.id == tab_id), None)
        chat_section = tab is not None and tab_id not in NOT_CHATS
        if not PHONE_LAYOUT and not chat_section and not self.column.isHidden() \
                and self.width() > self._rail.width() + 100:
            self._open_width = self.width()                       # back to this width afterwards
        self.column.setVisible(chat_section)
        if not PHONE_LAYOUT:
            self._unfold.hide()
        # Desktop: just the rail when there's no chat list, so the screen beside gets the room
        if not PHONE_LAYOUT:
            if chat_section:
                self.setMinimumWidth(56 + 240)
                self.setMaximumWidth(56 + 300)
                self._fit_splitter(getattr(self, "_open_width", 310))
            else:
                self.setFixedWidth(self._rail.width())
                self._fit_splitter(self._rail.width())
        if not chat_section:
            self._showing = None
            return
        self._showing = tab_id
        icons.label(self._head_icon, icons.section_icon(tab.id, tab.icon), "text_muted", "button")
        self._head_name.setText(re.sub(r"\s*\(\d+\)$", "", tab.name))
        words = blurb(tab)
        self._head_blurb.setText(words)
        self._head_blurb.setVisible(bool(words))

    def fold(self):
        """Just the rail; the screen beside gets the room."""
        if not PHONE_LAYOUT and not self.column.isHidden():
            self._open_width = self.width()
            self.column.hide()
            self.setFixedWidth(self._rail.width())
            self._unfold.show()

    def _fit_splitter(self, width: int):
        """The window's splitter keeps a slot per pane: resize ours, and give
        (or take) the difference to the widest pane showing — otherwise a
        blank strip was left where the chat column had been. Done once the
        window has finished swapping screens (the map or the chat), so the
        room goes to the one that's actually showing."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QSplitter

        def fit():
            sp = self.parentWidget()
            if not isinstance(sp, QSplitter):
                return
            sizes = sp.sizes()
            i = sp.indexOf(self)
            if i < 0 or sizes[i] == width:
                return
            others = [j for j in range(len(sizes)) if j != i and not sp.widget(j).isHidden()]
            if not others:
                return
            widest = max(others, key=lambda j: sizes[j])
            total = sum(sizes[j] for j in others) + sizes[i]
            sizes[i] = width
            for j in others:
                if j != widest:
                    sizes[j] = max(sizes[j], sp.widget(j).minimumWidth())
            sizes[widest] = max(0, total - width - sum(sizes[j] for j in others if j != widest))
            for j in range(len(sizes)):
                if j != i and sp.widget(j).isHidden():
                    sizes[j] = 0
            sp.setSizes(sizes)
        QTimer.singleShot(0, fit)

    # ── Same API as the old TabBar ─────────────────────────────────────────

    def set_active(self, tab_id: str):
        for tid, item in self._items.items():
            item.setChecked(tid == tab_id)
        self._walkie.setChecked(False)
        self.show_section(tab_id)

    # ── Walkie-talkie ──────────────────────────────────────────────────────

    def show_walkie(self, on: bool):
        self._walkie.setVisible(bool(on))

    def set_walkie_dot(self, on: bool):
        self._walkie.dot = bool(on)
        self._walkie.update()

    def _walkie_clicked(self):
        """Its own page: no chat list beside it, the sections unticked."""
        for item in self._items.values():
            item.setChecked(False)
        self._walkie.setChecked(True)
        self.show_section("walkie")                 # (not a chat section → just the rail)
        self.walkie_requested.emit()

    def set_label(self, tab_id: str, name: str):
        """A new name; "Review (4)" keeps its icon and gets the waiting dot."""
        item = self._items.get(tab_id)
        if not item:
            return
        waiting = re.search(r"\((\d+)\)$", name)
        item.dot = bool(waiting and int(waiting.group(1)) > 0)
        plain = re.sub(r"\s*\(\d+\)$", "", name)
        item.set_name(plain if PHONE_LAYOUT else name)
        if waiting:
            item.setToolTip(f"{plain} — {waiting.group(1)} waiting")
        item.update()

    def refresh(self):
        """Rebuild the rail (after adding, renaming or deleting a section)."""
        for item in self._items.values():
            item.setParent(None)
            item.deleteLater()
        self._items.clear()
        self._add_btn.setParent(None)
        self._add_btn.deleteLater()
        while self._list_lay.count():
            self._list_lay.takeAt(0)
        self._fill()
        self.set_active(self.tab_manager.active_tab_id)

    # The old TabBar exposed its buttons; tests and the window still look them up
    @property
    def _buttons(self):
        return self._items
