"""
The sandbox's card in the chat (owner's spec: "Prometheus wants to run code"):
what the code works out, the code itself (fold it away with Hide code), then
Run code / Cancel. After a run it shows how it went and what it printed.

With Settings → Model → "Run its code without asking", the card shows the code
for 1.5 s and runs it by itself (Cancel still stops it in that time).
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QSizePolicy, QVBoxLayout)

from ui import icons, theme

AUTO_RUN_MS = 1500


class CodeCard(QFrame):
    run_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self, who: str, reasoning: str, code: str, auto_run: bool = False,
                 attempt: int = 1, style: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("codeCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        # Step 1: the heading and what the code works out
        title = f"{who} wants to run code" if attempt == 1 else f"{who} fixed the code and runs it again"
        lay.addWidget(icons.heading(title, "code-xml", "body"))
        if style:                                     # which coding style (core/code_styles)
            how = QLabel(style)
            how.setObjectName("hint")
            how.setWordWrap(True)
            lay.addWidget(how)
        if reasoning:
            why = QLabel(reasoning)
            why.setWordWrap(True)
            why.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(why)

        # Step 2: the code (read-only, folds away)
        self._code = QPlainTextEdit(code)
        self._code.setObjectName("codeView")
        self._code.setReadOnly(True)
        self._code.setLineWrapMode(QPlainTextEdit.NoWrap)
        lines = max(3, min(16, code.count("\n") + 2))
        self._code.setFixedHeight(int(lines * theme.font_px("small") * 1.45) + 16)
        lay.addWidget(self._code)

        # Step 3: the buttons
        row = QHBoxLayout()
        row.setSpacing(8)
        self._fold = QPushButton("Hide code")
        self._fold.setObjectName("quietBtn")
        theme.fix_height(self._fold, "row")
        self._fold.clicked.connect(self._toggle_code)
        row.addWidget(self._fold)
        row.addStretch()
        self._cancel = QPushButton("Cancel")
        theme.fix_height(self._cancel, "action")
        self._cancel.clicked.connect(self._on_cancel)
        row.addWidget(self._cancel)
        self._run = QPushButton("Run code")
        self._run.setObjectName("primaryBtn")
        icons.put(self._run, "play", "on_accent")
        theme.fix_height(self._run, "action")
        self._run.clicked.connect(self._on_run)
        row.addWidget(self._run)
        lay.addLayout(row)

        # Step 4: how it went (filled in by show_result)
        self._status = QLabel("")
        self._status.setObjectName("chatNote")
        self._status.setWordWrap(True)
        self._status.hide()
        lay.addWidget(self._status)
        self._output = QPlainTextEdit()
        self._output.setObjectName("codeOutput")
        self._output.setReadOnly(True)
        self._output.hide()
        lay.addWidget(self._output)

        self._decided = False
        if auto_run:
            self._run.setText("Running in a moment…")
            self._run.setEnabled(False)
            QTimer.singleShot(AUTO_RUN_MS, self._auto)

    # ── Buttons ─────────────────────────────────────────────────────────────

    def _toggle_code(self):
        show = self._code.isHidden()
        self._code.setVisible(show)
        self._fold.setText("Hide code" if show else "Show code")

    def _auto(self):
        if not self._decided:
            self._on_run()

    def _on_run(self):
        if self._decided:
            return
        self._decided = True
        self._run.setEnabled(False)
        self._run.setText("Running…")
        self._cancel.hide()
        self.run_clicked.emit()

    def _on_cancel(self):
        if self._decided:
            return
        self._decided = True
        self._run.hide()
        self._cancel.hide()
        self._show_status("Not run — answering without code.")
        self.cancel_clicked.emit()

    # ── After the run ───────────────────────────────────────────────────────

    def _show_status(self, text: str):
        self._status.setText(text)
        self._status.show()

    def show_result(self, result):
        """result = core.sandbox.Result."""
        self._run.hide()
        self._show_status(result.says())
        text = result.output.strip() if result.ok else (result.output.strip() + "\n" + result.error).strip()
        if result.files:
            text += "".join(f"\nSaved {name}: {path}" for name, path in result.files.items())
        if text:
            self._output.setPlainText(text)
            lines = max(2, min(12, text.count("\n") + 2))
            self._output.setFixedHeight(int(lines * theme.font_px("small") * 1.45) + 16)
            self._output.show()

    @property
    def decided(self) -> bool:
        return self._decided
