"""
Under a high-risk answer (core/answers/verify.py): the lines its books don't
back up, or that no book covered it. A warning bar and icon — the words stay
the normal text colour.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from ui import icons


class CheckNote(QFrame):
    def __init__(self, note: str, lines=(), parent=None):
        super().__init__(parent)
        self.setObjectName("checkNote")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(icons.label(QLabel(), "triangle-alert", "warning", "chip"), 0, Qt.AlignTop)
        words = QLabel(note)
        words.setWordWrap(True)
        head.addWidget(words, 1)
        lay.addLayout(head)
        for line in lines:
            item = QLabel("• " + line)
            item.setWordWrap(True)
            item.setObjectName("checkLine")
            lay.addWidget(item)
