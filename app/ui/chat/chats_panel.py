"""
Chats bar (left) — this tab's chats: start a new one, search, switch.

Each chat is separate: a new chat starts with no messages from the others,
so earlier conversations don't steer it. Right-click a chat to rename or
delete it (press and hold on a phone).

Desktop: a column on the left, shown or hidden with the header's menu button.
Phone:   the menu button swaps the conversation for this list.
"""

from datetime import datetime, timedelta

from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QPushButton, QLineEdit, QListWidget, QListWidgetItem,
    QLabel, QWidget, QMenu,
)
from PySide6.QtCore import Qt, Signal

from core.app.platform_info import PHONE_LAYOUT
from ui import icons, theme
from ui.layout_helpers import press_and_hold


def _group(iso: str) -> str:
    """Which heading a chat goes under: Today, Yesterday, This week, Earlier."""
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return "Earlier"
    days = (datetime.now().date() - t.date()).days
    return "Today" if days <= 0 else "Yesterday" if days == 1 else "This week" if days < 7 else "Earlier"


def _when(iso: str) -> str:
    """'Today 14:03', 'Yesterday', 'Mon', '3 Nov' — short and readable."""
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    now = datetime.now()
    if t.date() == now.date():
        return f"Today {t:%H:%M}"
    if t.date() == (now - timedelta(days=1)).date():
        return "Yesterday"
    if (now - t).days < 7:
        return f"{t:%a}"
    return f"{t.day} {t:%b}"


class _ChatRow(QWidget):
    def __init__(self, title: str, when: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 8, 6)
        self.setMinimumHeight(theme.height("action") + 8)
        lay.setSpacing(1)
        self._title = title
        t = QLabel(title)
        t.setObjectName("chatRowTitle")
        t.setToolTip(title)
        from PySide6.QtWidgets import QSizePolicy
        t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._t = t
        w = QLabel(when)
        w.setObjectName("chatRowWhen")
        lay.addWidget(t)
        lay.addWidget(w)

    def resizeEvent(self, event):
        """A long title ends in … instead of running under the edge."""
        super().resizeEvent(event)
        fm = self._t.fontMetrics()
        self._t.setText(fm.elidedText(self._title, Qt.ElideRight, max(40, self.width() - 20)))


class ChatsPanel(QFrame):
    new_chat_requested = Signal()
    open_requested     = Signal(str)          # chat id
    delete_requested   = Signal(str)
    rename_requested   = Signal(str, str)     # chat id, current title

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("chatsPanel")
        if not PHONE_LAYOUT:
            self.setMinimumWidth(200)
        self._tab = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 10)
        lay.setSpacing(8)

        # Step 1: New chat, and a search button that opens the search box
        top = QHBoxLayout()
        top.setSpacing(6)
        new_btn = QPushButton("New chat")
        new_btn.setObjectName("primaryBtn")
        new_btn.setCursor(Qt.PointingHandCursor)
        icons.put(new_btn, "plus", "on_accent")
        theme.fix_height(new_btn, "action")
        new_btn.clicked.connect(self.new_chat_requested.emit)
        top.addWidget(new_btn, 1)
        self._find_btn = QPushButton()
        self._find_btn.setObjectName("smallBtn")
        self._find_btn.setCheckable(True)
        theme.fix_square(self._find_btn, "action")
        icons.put(self._find_btn, "search", tip="Search this section's chats (Ctrl+K: every section)")
        self._find_btn.toggled.connect(self._toggle_search)
        top.addWidget(self._find_btn)
        lay.addLayout(top)

        # Step 2: the search box (hidden until asked for, or while it has words)
        self._search = QLineEdit()
        self._search.setObjectName("chatSearch")
        self._search.setPlaceholderText("Search chats")
        self._search.setToolTip("This section's chats. Ctrl+K searches every section.")
        self._search.setClearButtonEnabled(True)
        theme.fix_height(self._search, "search")
        self._search.addAction(icons.icon("search", "text_faint"), QLineEdit.LeadingPosition)
        self._search.textChanged.connect(lambda _: self.refresh(self._tab))
        self._search.hide()
        lay.addWidget(self._search)

        self._list = QListWidget()
        self._list.setObjectName("chatList")
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setContextMenuPolicy(Qt.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._menu)
        press_and_hold(self._list.viewport(),
                       lambda at: self._menu(self._list.viewport().mapFromGlobal(at)))
        self._list.itemClicked.connect(
            lambda item: self.open_requested.emit(item.data(Qt.UserRole)))
        lay.addWidget(self._list, 1)

        self._empty = QLabel("")
        self._empty.setObjectName("infoLabel")
        self._empty.setWordWrap(True)
        lay.addWidget(self._empty)

    def refresh(self, tab):
        """Rebuild the list for this tab (newest first, current one selected)."""
        self._tab = tab
        self._list.clear()
        if tab is None:
            return
        query = self._search.text().strip()
        chats = tab.all_chats(query)
        last_group = None
        for c in chats:
            # A heading row when the day group changes (not clickable)
            group = _group(c.get("updated", ""))
            if group != last_group:
                head = QListWidgetItem()
                head.setFlags(Qt.NoItemFlags)
                label = QLabel(group)
                label.setObjectName("groupHeading")
                label.setContentsMargins(10, 8 if last_group else 2, 0, 2)
                head.setSizeHint(label.sizeHint())
                self._list.addItem(head)
                self._list.setItemWidget(head, label)
                last_group = group
            item = QListWidgetItem()
            item.setData(Qt.UserRole, c["id"])
            row = _ChatRow(c.get("title") or "New chat", _when(c.get("updated", "")))
            item.setSizeHint(row.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, row)
            if c.get("current"):
                item.setSelected(True)
        if not chats:
            self._empty.setText("No chats match." if query else
                                "No chats yet — your conversations will be listed here.")
            self._empty.show()
        else:
            self._empty.hide()

    def _toggle_search(self, on: bool):
        self._search.setVisible(on)
        if on:
            self._search.setFocus()
        else:
            self._search.clear()

    def focus_search(self):
        self._find_btn.setChecked(True)
        self._search.setFocus()

    def _menu(self, pos):
        item = self._list.itemAt(pos)
        if not item or not item.data(Qt.UserRole):
            return                                  # nothing there, or a day heading
        chat_id = item.data(Qt.UserRole)
        title = ""
        w = self._list.itemWidget(item)
        if w:
            title = w._title
        menu = QMenu(self)
        menu.addAction(icons.icon("pencil"), "Rename", lambda: self.rename_requested.emit(chat_id, title))
        menu.addSeparator()
        menu.addAction(icons.icon("trash-2", "danger"), "Delete", lambda: self.delete_requested.emit(chat_id))
        menu.exec(self._list.viewport().mapToGlobal(pos))
