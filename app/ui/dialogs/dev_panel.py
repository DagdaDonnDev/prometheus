"""
Dev Panel
=========
Observability UI showing live trace data for every query.
Toggle with Ctrl+D or via header button.
Shows: intent, retrieval tiers, sufficiency, gate mode, timing.
Also shows pattern analysis and evaluation harness runner.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QScrollArea, QTextEdit,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QTabWidget, QSplitter, QSizePolicy
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QColor

from core.answers.tracer import tracer, QueryTrace
from core.app.platform_info import PHONE_LAYOUT
from ui import icons, theme


# What each mode or result means, as a theme colour job (the bar shows it,
# never the text): confirm = good, warning = needs a look, danger = bad
MODE_TONES = {
    "emergency": "danger", "safe_mode": "warning", "clarify": "warning",
    "cautious": "line_strong", "direct": "confirm", "": "line_strong",
}
SUFFICIENCY_TONES = {
    "SUFFICIENT": "confirm", "WEAK": "warning", "CONFLICTING": "warning", "NONE": "danger",
}


def speak_start_tone(ms: int) -> str:
    """Speak-start: good under 500 ms, worth a look under 800, slow above."""
    if not ms:
        return "line"
    if ms < 500:
        return "confirm"
    if ms < 800:
        return "warning"
    return "danger"


def colour_bar(tone: str, width: int = 4, height: int = 36) -> QFrame:
    """Small solid bar in a theme colour (style.qss: #toneBar[tone=…])."""
    bar = QFrame()
    bar.setObjectName("toneBar")
    bar.setProperty("tone", tone)
    bar.setFixedSize(width, height)
    return bar


class TraceRow(QFrame):
    """
    Single trace displayed as a compact row.
    Left bar = response mode. Small bars = source sufficiency and
    speak-start speed. All text stays neutral.
    """

    def __init__(self, trace: QueryTrace, parent=None):
        super().__init__(parent)
        self.setObjectName("traceRow")
        self.setFixedHeight(56)

        mode = trace.gate_mode or "?"
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 8, 4)
        layout.setSpacing(8)
        layout.addWidget(colour_bar(MODE_TONES.get(mode, "line_strong"), 4, 48))

        # Mode and intent
        mode_lbl = QLabel(f"{mode.upper()[:9]}\n{trace.intent[:12]}")
        mode_lbl.setFixedWidth(84)
        layout.addWidget(mode_lbl)

        # Path — knowledge (RAG) or training (derivation)
        path_lbl = QLabel("derive" if trace.path == "training" else "lookup")
        path_lbl.setObjectName("traceMeta")
        path_lbl.setFixedWidth(56)
        path_lbl.setToolTip(trace.training_status or "Knowledge Path")
        layout.addWidget(path_lbl)

        # Query preview
        preview = trace.query_preview[:50] + ("…" if len(trace.query_preview) > 50 else "")
        query_lbl = QLabel(preview)
        query_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout.addWidget(query_lbl)

        # Sources — bar shows sufficiency
        suff = trace.sufficiency.verdict if trace.sufficiency else "?"
        chunks = trace.retrieval.total_chunks if trace.retrieval else 0
        top_score = trace.retrieval.top_score if trace.retrieval else 0
        layout.addWidget(colour_bar(SUFFICIENCY_TONES.get(suff, "line_strong")))
        src_lbl = QLabel(f"{suff[:4]} {chunks}src\n{top_score:.0f}%")
        src_lbl.setObjectName("traceMeta")
        src_lbl.setFixedWidth(70)
        layout.addWidget(src_lbl)

        # Timing — speak-start is the headline, full completion secondary
        layout.addWidget(colour_bar(speak_start_tone(trace.first_token_ms)))
        speak = QWidget()
        sl = QHBoxLayout(speak)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(4)
        sl.addWidget(icons.label(QLabel(), "volume-2", "text_muted", "chip"))
        speak_lbl = QLabel(f"{trace.first_token_ms}ms")
        speak_lbl.setObjectName("traceStrong")
        sl.addWidget(speak_lbl)
        speak.setFixedWidth(84)
        speak.setToolTip("Speak-start: when the first words reached the voice\n" + trace.breakdown())
        layout.addWidget(speak)

        done = QWidget()
        dl = QHBoxLayout(done)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(4)
        dl.addWidget(icons.label(QLabel(), "check", "text_muted", "chip"))
        done_lbl = QLabel(f"{trace.response_ms}ms")
        done_lbl.setObjectName("traceMeta")
        dl.addWidget(done_lbl)
        done.setFixedWidth(84)
        done.setToolTip("Full completion")
        layout.addWidget(done)

        # Section
        tab_lbl = QLabel(trace.tab_id[:12])
        tab_lbl.setObjectName("traceMeta")
        tab_lbl.setFixedWidth(78)
        tab_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(tab_lbl)


class DevPanel(QWidget):
    """
    Full observability panel.
    Three tabs: Live Traces, Pattern Analysis, Eval Harness.
    """

    closed = Signal()

    def __init__(self, parent=None, training_graph=None):
        super().__init__(parent)
        self._graph = training_graph
        self.setObjectName("devPanel")
        if not PHONE_LAYOUT:
            self.setMinimumSize(700, 500)
        self._setup_ui()

        # Auto-refresh every 2 seconds — only when visible
        self._timer = QTimer()
        self._timer.timeout.connect(self._refresh)
        self._timer.start(2000)

    def showEvent(self, event):
        self._timer.start(2000)
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Header: name, what's been seen, Clear, Close
        header = QFrame()
        header.setObjectName("assessmentHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 12, 8)
        hl.setSpacing(theme.GAP)

        self._status = QLabel("")
        self._status.setObjectName("assessmentProgress")

        clear_btn = QPushButton("Clear traces")
        clear_btn.setObjectName("dangerBtn")
        icons.put(clear_btn, "trash-2", "danger")
        theme.fix_height(clear_btn, "row")
        clear_btn.clicked.connect(self._clear)

        close_btn = QPushButton()
        close_btn.setObjectName("quietBtn")
        theme.fix_square(close_btn, "row")
        icons.put(close_btn, "x", tip="Close (Esc)")
        close_btn.clicked.connect(self.closed.emit)

        heading = icons.heading("Developer panel", "terminal")
        hl.addWidget(heading)
        hl.addStretch()
        hl.addWidget(self._status)
        hl.addWidget(clear_btn)
        hl.addWidget(close_btn)
        layout.addWidget(header)
        self._own_heading = (heading, close_btn)

        # Tabs
        tabs = QTabWidget()
        tabs.setObjectName("tabBar")

        # ── Live traces ────────────────────────────────────────────────────
        traces_widget = QWidget()
        traces_layout = QVBoxLayout(traces_widget)
        traces_layout.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("chatScroll")

        self._traces_content = QWidget()
        self._traces_layout = QVBoxLayout(self._traces_content)
        self._traces_layout.setContentsMargins(8, 8, 8, 8)
        self._traces_layout.setSpacing(4)
        self._traces_layout.addStretch()

        scroll.setWidget(self._traces_content)
        traces_layout.addWidget(scroll)
        self._traces_scroll = scroll

        tabs.addTab(traces_widget, icons.icon("activity"), "Live traces")

        # ── Pattern analysis ───────────────────────────────────────────────
        patterns_widget = QWidget()
        patterns_layout = QVBoxLayout(patterns_widget)
        patterns_layout.setContentsMargins(12, 12, 12, 12)

        self._patterns_text = QTextEdit()
        self._patterns_text.setObjectName("docList")
        self._patterns_text.setReadOnly(True)
        self._patterns_text.setFont(_mono())
        patterns_layout.addWidget(self._patterns_text)

        tabs.addTab(patterns_widget, icons.icon("gauge"), "Patterns")

        # ── Eval harness ───────────────────────────────────────────────────
        eval_widget = QWidget()
        eval_layout = QVBoxLayout(eval_widget)
        eval_layout.setContentsMargins(12, 12, 12, 12)
        eval_layout.setSpacing(8)

        eval_info = QLabel(
            "Run the deterministic evaluation harness against the current system.\n"
            "Tests intent routing, mode selection, and source handling."
        )
        eval_info.setObjectName("noteLabel")
        eval_info.setWordWrap(True)
        eval_layout.addWidget(eval_info)

        run_btn = QPushButton("Run the evaluation suite")
        run_btn.setObjectName("primaryBtn")
        icons.put(run_btn, "list-checks", "on_accent")
        theme.fix_height(run_btn, "action")
        run_btn.clicked.connect(self._run_eval)
        eval_layout.addWidget(run_btn)

        self._eval_output = QTextEdit()
        self._eval_output.setObjectName("docList")
        self._eval_output.setReadOnly(True)
        self._eval_output.setFont(_mono())
        eval_layout.addWidget(self._eval_output)

        tabs.addTab(eval_widget, icons.icon("flask-conical"), "Eval")

        # ── Training graph ─────────────────────────────────────────────────
        train_widget = QWidget()
        train_layout = QVBoxLayout(train_widget)
        train_layout.setContentsMargins(12, 12, 12, 12)
        train_layout.setSpacing(8)

        train_info = QLabel(
            "Concepts the Training Path can derive. Tier 1 are locked laws.\n"
            "A concept is usable as a building block once it reaches 50%."
        )
        train_info.setObjectName("noteLabel")
        train_info.setWordWrap(True)
        train_layout.addWidget(train_info)

        self._train_table = QTableWidget(0, 5)
        self._train_table.setHorizontalHeaderLabels(
            ["Concept", "Section", "Tier", "Confidence", "Status"]
        )
        header = self._train_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self._train_table.verticalHeader().setVisible(False)
        self._train_table.setSelectionBehavior(QTableWidget.SelectRows)
        self._train_table.setEditTriggers(QTableWidget.NoEditTriggers)
        train_layout.addWidget(self._train_table)

        train_btns = QHBoxLayout()
        release_btn = QPushButton("Release selected from hold")
        release_btn.setObjectName("navBtn")
        theme.fix_height(release_btn, "row")
        release_btn.clicked.connect(self._release_selected)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("navBtn")
        icons.put(refresh_btn, "refresh-cw")
        theme.fix_height(refresh_btn, "row")
        refresh_btn.clicked.connect(self._refresh_training)
        train_btns.addWidget(release_btn)
        train_btns.addWidget(refresh_btn)
        train_btns.addStretch()
        train_layout.addLayout(train_btns)

        tabs.addTab(train_widget, icons.icon("brain"), "Training")
        tabs.currentChanged.connect(
            lambda i: self._refresh_training() if tabs.tabText(i).endswith("Training") else None
        )

        layout.addWidget(tabs)
        self._tabs = tabs

    def _refresh(self):
        """Update traces display."""
        traces = tracer.recent_traces(30)
        patterns = tracer.analyse_patterns()

        # Update status
        total = patterns.get("total_queries", 0)
        safe_rate = patterns.get("safe_mode_rate", 0) * 100
        self._status.setText(
            f"{total} queries | safe_mode: {safe_rate:.0f}%"
        )

        # Rebuild trace list if changed
        current_count = self._traces_layout.count() - 1  # -1 for stretch
        if len(traces) != current_count:
            while self._traces_layout.count() > 1:
                item = self._traces_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

            for trace in reversed(traces):  # newest first
                row = TraceRow(trace)
                self._traces_layout.insertWidget(0, row)

        # Update patterns
        if patterns and self._tabs.currentIndex() == 1:
            lines = ["PATTERN ANALYSIS — last {} queries\n".format(
                patterns.get("total_queries", 0)
            )]
            lines.append("=" * 50)

            metrics = [
                ("Avg speak-start",      "avg_first_token_ms",  "ms",  False),
                ("Slow speak-start >800ms", "slow_speak_start_rate", "%", True),
                ("Avg full response",    "avg_response_ms",     "ms",  False),
                ("Training Path rate",   "training_path_rate",  "%",   False),
                ("Avg prompt size",      "avg_prompt_tokens",   "tok", False),
                ("Avg model load",       "avg_load_ms",         "ms",  False),
                ("Safe mode rate",       "safe_mode_rate",      "%",   True),
                ("Clarify rate",         "clarify_rate",        "%",   False),
                ("No sources rate",      "no_sources_rate",     "%",   True),
                ("Weak sources rate",    "weak_sources_rate",   "%",   True),
                ("Conflict rate",        "conflict_rate",       "%",   True),
                ("Tier 3 usage rate",    "tier3_usage_rate",    "%",   False),
                ("Avg top confidence",   "avg_top_confidence",  "pct", False),
                ("Emergency count",      "emergency_count",     "",    False),
                ("Redirect rate",        "redirect_rate",       "%",   False),
            ]

            for label, key, unit, warn_high in metrics:
                val = patterns.get(key, 0)
                if unit == "%":
                    display = f"{val*100:.1f}%"
                elif unit == "tok":
                    display = f"{val:.0f} tokens"
                elif unit == "pct":          # already 0–100, not a fraction
                    display = f"{val:.1f}%"
                elif unit == "ms":
                    display = f"{val:.0f}ms"
                else:
                    display = str(int(val))

                # Flag concerning values
                flag = ""
                if warn_high and unit == "%" and val > 0.3:
                    flag = "  (!)"
                elif key == "avg_top_confidence" and val < 60:
                    flag = "  (!)"
                elif key == "avg_first_token_ms" and val > 800:
                    flag = "  (!) slow — conversations will feel laggy"

                lines.append(f"  {label:<25} {display}{flag}")

            # Where the last reply's wait came from
            recent = tracer.recent_traces(1)
            if recent:
                lines.append("")
                lines.append("LAST REPLY — where the time to the first word went")
                lines.append("  " + recent[-1].breakdown())
                lines.append("  (model load > 0 means the model wasn't in memory; a long 'reading")
                lines.append("   prompt' means the prompt was big for this model on this machine)")

            self._patterns_text.setPlainText("\n".join(lines))

    def _refresh_training(self):
        """Fill the training table from the live graph."""
        if not self._graph:
            return
        nodes = sorted(
            self._graph.nodes.values(),
            key=lambda n: (n["tabs"][0], n["tier"], n["name"])
        )
        self._train_table.setRowCount(len(nodes))
        self._train_ids = []
        for row, n in enumerate(nodes):
            if n["quarantined"]:
                status = "on hold — " + n["quarantine_reason"]
            elif n["trust_level"] == "derived":
                status = "trusted result (lemma)"
            elif n["tier"] == 1:
                status = "law (locked)"
            elif self._graph.is_trained(n["id"]):
                status = "trained"
            else:
                missing = self._graph.missing_parents(n["id"])
                status = (
                    "needs: " + ", ".join(self._graph.get(m)["name"] for m in missing)
                    if missing else "untrained"
                )
            cells = [
                n["name"], ", ".join(n["tabs"]), str(n["tier"]),
                f"{n['confidence'] * 100:.0f}%  ({n['success_count']}/{n['verdict_count']} passed)",
                status,
            ]
            for col, text in enumerate(cells):
                self._train_table.setItem(row, col, QTableWidgetItem(text))
            self._train_ids.append(n["id"])

    def _release_selected(self):
        if not self._graph:
            return
        rows = {i.row() for i in self._train_table.selectedIndexes()}
        for r in rows:
            cid = self._train_ids[r]
            if self._graph.get(cid)["quarantined"]:
                self._graph.release(cid)
        self._refresh_training()

    def _clear(self):
        tracer.clear()
        while self._traces_layout.count() > 1:
            item = self._traces_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _run_eval(self):
        """Run the evaluation harness."""
        from core.answers.eval_harness import EvalHarness
        self._eval_output.setPlainText("Running evaluation suite...\n")

        def on_result(line: str):
            current = self._eval_output.toPlainText()
            self._eval_output.setPlainText(current + line + "\n")

        harness = EvalHarness(callback=on_result)
        harness.run_all()

        # Training Path unit tests (graph, engine, session) — no Ollama needed
        import io
        import unittest
        on_result("\nTRAINING PATH TESTS")
        stream = io.StringIO()
        try:
            suite = unittest.defaultTestLoader.discover("tests", pattern="test_training.py")
            result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
            on_result(stream.getvalue().strip())
            on_result(
                f"RESULTS: {result.testsRun - len(result.failures) - len(result.errors)} passed, "
                f"{len(result.failures) + len(result.errors)} failed"
            )
        except Exception as e:
            on_result(f"Could not run training tests: {e}")

    def embed(self):
        """Inside Settings › Developer: that page has the heading, and there's nothing to close."""
        for w in self._own_heading:
            w.hide()


def _mono():
    """A fixed-width font for the reports, at the small step."""
    f = QFont("Courier")
    f.setStyleHint(QFont.Monospace)
    f.setPixelSize(theme.font_px("small"))
    return f
