"""
Settings › Updates: is there a newer Prometheus on GitHub, what's in it,
and Update and restart / Undo last update (core/app/updater.py does the work).

Checking happens on a thread (it goes online); the window also runs the same
check once a day, the first time there's a connection (owner, 2026-12-04).
"""

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.app import updater
from ui import icons, theme


class UpdateCheck(QThread):
    """updater.check() off the window's thread → done(Check)."""
    done = Signal(object)

    def run(self):
        self.done.emit(updater.check())


class UpdatesPanel(QWidget):
    update_requested = Signal(str)          # the version to update to
    undo_requested = Signal()
    auto_changed = Signal(bool)

    def __init__(self, auto_check: bool = True, parent=None):
        super().__init__(parent)
        self._found = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Step 1: where updates come from, and this copy's version
        self._where = QLabel()
        self._where.setObjectName("noteLabel")
        self._where.setWordWrap(True)
        lay.addWidget(self._where)

        self._auto = QCheckBox("Check once a day, the first time there's an internet connection")
        self._auto.setChecked(auto_check)
        self._auto.toggled.connect(self.auto_changed)
        lay.addWidget(self._auto)

        row = QHBoxLayout()
        self._check_btn = QPushButton("Check for updates")
        icons.put(self._check_btn, "refresh-cw")
        theme.fix_height(self._check_btn, "action")
        self._check_btn.clicked.connect(self.check_now)
        row.addWidget(self._check_btn)
        row.addStretch()
        lay.addLayout(row)

        # Step 2: what the check found
        self._status = QLabel()
        self._status.setWordWrap(True)
        lay.addWidget(self._status)
        self._changes = QLabel()
        self._changes.setObjectName("infoLabel")
        self._changes.setWordWrap(True)
        self._changes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self._changes)

        # Step 3: the actions
        acts = QHBoxLayout()
        self._update_btn = QPushButton("Update and restart")
        self._update_btn.setObjectName("primaryBtn")
        icons.put(self._update_btn, "refresh-cw", "on_accent")
        theme.fix_height(self._update_btn, "action")
        self._update_btn.clicked.connect(lambda: self._found and self.update_requested.emit(self._found.latest))
        acts.addWidget(self._update_btn)
        self._undo_btn = QPushButton("Undo last update")
        icons.put(self._undo_btn, "rotate-ccw")
        theme.fix_height(self._undo_btn, "action")
        self._undo_btn.clicked.connect(self.undo_requested)
        acts.addWidget(self._undo_btn)
        acts.addStretch()
        lay.addLayout(acts)
        lay.addStretch()

        self._thread = None
        self.refresh()

    def refresh(self):
        """What this copy is, and what the last check found (no going online)."""
        top = updater.top_dir()
        if top is None:
            self._where.setText("This copy has no .git folder, so it can't update itself. "
                                "A copy made with git clone can.")
            self._check_btn.setEnabled(False)
        else:
            self._where.setText(f"Updates come from {updater.repo_url(top).replace('https://', '')}. "
                                "Only the program changes — your chats, notes, models, map and books stay "
                                "as they are. Nothing is sent; it only looks for a newer version.")
        self._update_btn.setVisible(bool(self._found and self._found.available))
        self._undo_btn.setVisible(bool(updater.undo_target()))
        if self._found is None:
            state = updater.read_state()
            if state.get("checked_on"):
                waiting = state.get("waiting", 0)
                self._status.setText(f"Last checked {state['checked_on']}: "
                                     + (f"{waiting} update{'s' if waiting != 1 else ''} waiting"
                                        if waiting else "up to date."))

    def check_now(self):
        if self._thread is not None and self._thread.isRunning():
            return
        self._status.setText("Checking…")
        self._changes.setText("")
        self._check_btn.setEnabled(False)
        self._thread = UpdateCheck(self)
        self._thread.done.connect(self.show_result)
        self._thread.start()

    def show_result(self, c):
        """A check's result (from the button, or the window's daily check)."""
        self._check_btn.setEnabled(updater.top_dir() is not None)
        if c.ok:
            updater.remember_check(c)
        self._found = c
        if c.error:
            self._status.setText(c.error)
            self._changes.setText("")
        elif not c.available:
            self._status.setText("✓ Up to date.")
            self._changes.setText("")
        else:
            # Just how many (owner, 2026-12-04: "just show the amount of updates")
            n = c.commits
            self._status.setText(f"{n} update{'s' if n != 1 else ''} waiting.")
            self._changes.setText(
                "Edited on this copy (saved to a backup first, then replaced): "
                + ", ".join(c.edited[:8]) + ("…" if len(c.edited) > 8 else "") if c.edited else "")
        self.refresh()
