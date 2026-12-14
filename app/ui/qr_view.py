"""
A QR code drawn as it is: black modules on white with the quiet zone round it, whatever
the theme (cameras read dark-on-light best). Settings › Phone and Hub shows the Hub's.
"""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from core.hub import qr

QUIET = 4                       # modules of white round the code (the standard's minimum)


class QrView(QWidget):
    def __init__(self, side: int = 220, parent=None):
        super().__init__(parent)
        self._grid = []
        self._side = side
        self.setFixedSize(side, side)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setAccessibleName("QR code")

    def set_text(self, text: str):
        """Step 1: encode (medium error correction — a phone camera may miss a few modules)."""
        self._grid = qr.encode(text, "M") if text else []
        self.setToolTip("Scan with the Prometheus phone app" if text else "")
        self.update()

    def grid(self):
        return self._grid

    def sizeHint(self):
        return QSize(self._side, self._side)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.white)
        if not self._grid:
            p.end()
            return
        # Step 2: whole pixels per module, centred, so the edges stay sharp
        n = len(self._grid) + 2 * QUIET
        cell = max(1, self._side // n)
        off = (self._side - cell * n) // 2 + QUIET * cell
        for r, row in enumerate(self._grid):
            for c, dark in enumerate(row):
                if dark:
                    p.fillRect(QRectF(off + c * cell, off + r * cell, cell, cell), Qt.black)
        p.end()
