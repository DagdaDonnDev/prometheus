"""
Under a reply where Prometheus did something in the app (core/ai/app_tools):
Undo for anything it saved, or the button for what it offers ("Make Mary's card
and save it"). One press each; afterwards the row says what happened.
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from ui import icons, theme


class ActionRow(QWidget):
    offered = Signal(object)          # the ToolResult the offer produced

    def __init__(self, result, parent=None):
        super().__init__(parent)
        self.result = result
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._said = QLabel("")
        self._said.setObjectName("chatNote")
        self._said.hide()
        row.addWidget(self._said)
        self._buttons = []
        if result.offer:
            label, _ = result.offer
            b = QPushButton(label)
            b.setObjectName("primaryBtn")
            icons.put(b, "user-round", "on_accent")
            theme.fix_height(b, "row")
            b.clicked.connect(self._do_offer)
            row.addWidget(b)
            self._buttons.append(b)
        # Undo (hidden until there's something to undo — an offer taken shows it)
        self._undo = QPushButton("Undo")
        self._undo.setObjectName("quietBtn")
        icons.put(self._undo, "rotate-ccw")
        theme.fix_height(self._undo, "row")
        self._undo.clicked.connect(self._do_undo)
        self._undo.setVisible(bool(result.undo))
        row.addWidget(self._undo)
        self._buttons.append(self._undo)
        row.addStretch()

    def _done(self, text: str):
        for b in self._buttons:
            b.hide()
        self._said.setText(text)
        self._said.show()

    def _do_undo(self):
        try:
            self._done(self.result.undo())
            self._undo.hide()
        except Exception as e:
            self._done(f"Couldn't undo that: {e}")

    def _do_offer(self):
        _, make = self.result.offer
        try:
            new = make()
        except Exception as e:
            self._done(f"Couldn't do that: {e}")
            return
        self._done(new.reply)
        if new.undo:                                   # what the offer saved can be undone too
            self.result = new
            self._undo.show()
        self.offered.emit(new)
