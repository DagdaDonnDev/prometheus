"""
Ctrl+K: jump to any chat in any section.

Type a few words (they're looked for in titles and in what was said),
Up / Down to choose, Enter to open, Esc to close. With nothing typed it
lists the most recent chats from every section.
"""

from datetime import datetime

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QLabel, QWidget, QHBoxLayout,
)

from ui import icons, theme
from ui.layout_helpers import size_dialog
from ui.chat.chats_panel import _when

LIMIT = 60


def _snippet(chat: dict, words) -> str:
    """The first line someone said that has the words in it (shown under the title)."""
    if not words:
        return ""
    title = (chat.get("title") or "").strip().lower()
    for msg in chat.get("history", []):
        text = " ".join(msg.get("content", "").split())
        if text.lower().startswith(title[:40]) and len(title) > 10:
            continue                       # the first question is the title already
        low = text.lower()
        at = min((low.find(w) for w in words if w in low), default=-1)
        if at >= 0:
            start = max(0, at - 40)
            return ("…" if start else "") + text[start:start + 110] + ("…" if len(text) > start + 110 else "")
    return ""


class _Row(QWidget):
    def __init__(self, title: str, where: str, snippet: str, icon_name: str):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(theme.GAP)
        lay.addWidget(icons.label(QLabel(), icon_name), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        t = QLabel(title)
        t.setObjectName("chatRowTitle")
        col.addWidget(t)
        w = QLabel(where)
        w.setObjectName("chatRowWhen")
        col.addWidget(w)
        if snippet:
            sn = QLabel(snippet)
            sn.setObjectName("hint")
            sn.setWordWrap(True)
            col.addWidget(sn)
        lay.addLayout(col, 1)


class ChatSwitcher(QDialog):
    def __init__(self, tab_manager, parent=None):
        super().__init__(parent)
        self.tab_manager = tab_manager
        self.chosen = None                       # (tab_id, chat_id) once picked
        self.setWindowTitle("Go to a chat")
        size_dialog(self, 520, 420, 620, 520)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(theme.GAP)
        self._box = QLineEdit()
        self._box.setObjectName("wikiSearch")
        self._box.setPlaceholderText("Search every chat in every section")
        self._box.addAction(icons.icon("search", "text_faint"), QLineEdit.LeadingPosition)
        theme.fix_height(self._box, "search")
        self._box.textChanged.connect(self._fill)
        self._box.installEventFilter(self)
        lay.addWidget(self._box)
        self._list = QListWidget()
        self._list.setObjectName("chatList")
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.itemActivated.connect(self._pick)
        self._list.itemClicked.connect(self._pick)
        lay.addWidget(self._list, 1)
        hint = QLabel("Enter opens · Up / Down to choose · Esc closes")
        hint.setObjectName("hint")
        lay.addWidget(hint)
        self._fill("")
        self._box.setFocus()

    def chats(self, query: str):
        """[(updated, tab, chat)] newest first, across every chat section."""
        found = []
        for tab in self.tab_manager.tabs:
            if tab.id in ("wikipedia", "review", "messages"):
                continue                          # not chats
            for chat in tab.all_chats(query):
                found.append((chat.get("updated", ""), tab, chat))
        found.sort(key=lambda f: f[0], reverse=True)
        return found[:LIMIT]

    def _fill(self, query: str):
        self._list.clear()
        words = [w for w in query.lower().split() if w]
        width = max(300, self._list.viewport().width())
        for updated, tab, chat in self.chats(query):
            item = QListWidgetItem()
            item.setData(Qt.UserRole, (tab.id, chat["id"]))
            row = _Row(chat.get("title") or "New chat",
                       f"{tab.name} · {_when(updated)}" + (" · open now" if chat.get("current") else ""),
                       _snippet(chat, words), icons.section_icon(tab.id, tab.icon))
            item.setSizeHint(QSize(width, row.sizeHint().height()))
            self._list.addItem(item)
            self._list.setItemWidget(item, row)
        if self._list.count():
            self._list.setCurrentRow(0)

    def eventFilter(self, obj, event):
        """Up / Down in the search box move through the list; Enter opens."""
        from PySide6.QtCore import QEvent
        if obj is self._box and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                row = self._list.currentRow() + (1 if key == Qt.Key_Down else -1)
                self._list.setCurrentRow(max(0, min(self._list.count() - 1, row)))
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                if self._list.currentItem():
                    self._pick(self._list.currentItem())
                return True
        return False

    def _pick(self, item):
        self.chosen = item.data(Qt.UserRole)
        self.accept()
