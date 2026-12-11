"""
Under a reply that made an app (core/apps.py): "Open <title>" — so an app whose
right bar was closed (by accident or not) can be brought back, after a restart too.
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from ui import icons, theme


class AppRow(QWidget):
    open_requested = Signal(str)          # the app's slug

    def __init__(self, record: dict, parent=None):
        super().__init__(parent)
        self.slug = record.get("slug", "")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        b = QPushButton(f"Open {record.get('title') or 'the app'}")
        b.setObjectName("quietBtn")
        icons.put(b, "app-window", tip="Show it in the bar on the right again")
        theme.fix_height(b, "row")
        b.clicked.connect(lambda: self.open_requested.emit(self.slug))
        row.addWidget(b)
        row.addStretch()
        self.button = b
