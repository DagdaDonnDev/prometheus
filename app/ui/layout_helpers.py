"""
Layout helpers shared by every window, so desktop and phone stay one app.
"""

from PySide6.QtCore import Qt

from core.app.platform_info import PHONE_LAYOUT


def size_dialog(dialog, min_w: int, min_h: int, w: int, h: int):
    """
    Desktop: give the dialog its usual minimum and starting size.
    Phone:   no minimum (it would be wider than the screen) — open it full screen.
    """
    if PHONE_LAYOUT:
        dialog.setWindowState(dialog.windowState() | Qt.WindowMaximized)
    else:
        dialog.setMinimumSize(min_w, min_h)
        dialog.resize(w, h)


class _Hold:
    """Press and hold (half a second, without moving) → callback(global point)."""

    def __init__(self, widget, callback):
        from PySide6.QtCore import QObject, QTimer, QEvent

        hold = self

        class Filter(QObject):
            def eventFilter(self, obj, event):
                kind = event.type()
                if kind == QEvent.MouseButtonPress:
                    hold.at = event.globalPosition().toPoint()
                    hold.timer.start()
                elif kind == QEvent.MouseMove and hold.timer.isActive():
                    if (event.globalPosition().toPoint() - hold.at).manhattanLength() > 12:
                        hold.timer.stop()          # a scroll or a text selection
                elif kind in (QEvent.MouseButtonRelease, QEvent.Leave):
                    hold.timer.stop()
                return False

        self.at = None
        self.timer = QTimer(widget)
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(lambda: callback(self.at))
        self.filter = Filter(widget)
        widget.installEventFilter(self.filter)


def press_and_hold(widget, callback):
    """
    The context menu on a phone: press and hold. (Right-click does the same
    on a computer.) callback gets the global point where the finger is.
    Phone only: on a computer a long press is a text selection.
    """
    if not PHONE_LAYOUT:
        return None
    widget._hold = _Hold(widget, callback)
    return widget._hold


def close_row(dialog):
    """The foot of a dialog whose only action is Close: bottom right, the
    standard action height, and Esc / Enter close it."""
    from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton
    from ui import theme
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(16, 8, 16, 12)
    lay.addStretch()
    btn = QPushButton("Close")
    theme.fix_height(btn, "action")
    btn.setDefault(True)
    btn.clicked.connect(dialog.accept)
    lay.addWidget(btn)
    return row


def confirm_danger(parent, title: str, text: str, action: str) -> bool:
    """
    Ask before destroying something. The button says what it does
    ("Delete chat", not "Yes"), carries the danger bar and icon, and Cancel
    is the default — Enter or Esc never destroys anything by accident.
    """
    from PySide6.QtWidgets import QMessageBox, QPushButton
    from ui import icons, theme
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.NoIcon)
    do = QPushButton(action)
    do.setObjectName("dangerBtn")
    icons.put(do, "trash-2", "danger")
    cancel = QPushButton("Cancel")
    for b in (do, cancel):
        theme.fix_height(b, "action")
    box.addButton(do, QMessageBox.DestructiveRole)
    box.addButton(cancel, QMessageBox.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is do
