"""
Scan lines over any theme (on by default; Settings → Appearance can switch
them off): thin dark lines every few pixels and darker corners, like
the glass of an old tube. A see-through layer over the window — clicks and
typing pass straight through it.
"""

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import QWidget

from ui import theme

LINE_EVERY = 3          # px between scan lines
LINE_ALPHA = 64         # how dark each line is (0–255)
CORNER_ALPHA = 110      # how dark the corners get
LINE_ALPHA_LIGHT = 26   # the same on a light theme
CORNER_ALPHA_LIGHT = 60


class CrtOverlay(QWidget):
    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        host.installEventFilter(self)
        theme.state.changed.connect(self.follow_theme)
        self.follow_theme()

    def follow_theme(self):
        """Shown while scan lines are switched on."""
        self.setVisible(theme.scanlines())
        if not self.isHidden():                 # (isVisible is False until the window is shown)
            self.setGeometry(self.parentWidget().rect())
            self.raise_()
            self.update()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and not self.isHidden():
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def paintEvent(self, event):
        p = QPainter(self)
        w, h = self.width(), self.height()
        if theme.scanlines():
            # Step 1: scan lines (fainter on a light theme: dark lines on white show far more)
            light = theme.THEME_INFO.get(theme.state.name, {}).get("base") == "light"
            p.setPen(QColor(0, 0, 0, LINE_ALPHA_LIGHT if light else LINE_ALPHA))
            for y in range(0, h, LINE_EVERY):
                p.drawLine(0, y, w, y)
            # Step 2: darker corners
            glow = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.75)
            glow.setColorAt(0.6, QColor(0, 0, 0, 0))
            glow.setColorAt(1.0, QColor(0, 0, 0, CORNER_ALPHA_LIGHT if light else CORNER_ALPHA))
            p.fillRect(self.rect(), glow)
        p.end()
