"""
Settings › This copy: everything this copy of Prometheus has and is missing,
with a button that fetches each missing part (owner, 2026-12-04: "where do we
see the modules installed and missing?" — until now four command-line checks).

Step 1: core/app/inventory.scan() on a thread (folder sizes take a moment)
Step 2: one card per group — the AI, voice, Python packages, map, library,
        check — a row per part: a mark, what it is, what's there, a button
Step 3: a button runs the same tool the command line would (QProcess, from
        the app folder), one at a time; its output scrolls under the cards,
        a bar fills when the tool prints percentages; Stop ends it
Step 4: done → check again; parts the running app only sees after a restart
        offer "Restart Prometheus"
Step 5: storage — the biggest folders with a bar each, and what fits the card
"""

import os
import re
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from core.app import inventory
from core.app.paths import PROJECT_DIR
from ui import icons, theme

GROUP_ICONS = {"The AI": "brain", "Voice": "audio-lines", "Python packages": "package", "Map": "map",
               "Library": "library-big", "Check": "clipboard-check", "Problems": "triangle-alert"}
MARKS = {inventory.OK: ("circle-check", "confirm"), inventory.MISSING: ("circle-plus", "text_muted"),
         inventory.OPTIONAL: ("circle-help", "text_faint"),
         inventory.OUTSIDE: ("triangle-alert", "warning"), inventory.PARTIAL: ("circle-help", "warning")}
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d)?)\s?%")


class _Scan(QThread):
    done = Signal(object)

    def __init__(self, point, whisper, parent=None):
        super().__init__(parent)
        self.point, self.whisper = point, whisper

    def run(self):
        self.done.emit(inventory.scan(point=self.point, whisper_size=self.whisper))


def python_program() -> str:
    """The Python running this window — python.exe beside pythonw.exe on Windows,
    so the tool's output comes back."""
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        console = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.exists(console):
            return console
    return exe


class ThisCopyPanel(QWidget):
    restart_requested = Signal()

    def __init__(self, where=None, whisper_size: str = "tiny", parent=None):
        super().__init__(parent)
        self._where = where or (lambda: None)        # (lat, lon) of where they are, or None
        self._whisper = whisper_size
        self._proc = None
        self._job = None
        self._scan = None
        self._buttons = []
        self._needs_restart = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Step 1: one line on the whole, and Check again
        top = QHBoxLayout()
        self._summary = QLabel("Checking…")
        self._summary.setWordWrap(True)
        top.addWidget(self._summary, 1)
        self._again = QPushButton("Check again")
        icons.put(self._again, "refresh-cw")
        theme.fix_height(self._again, "action")
        self._again.clicked.connect(self.refresh)
        top.addWidget(self._again, 0, Qt.AlignTop)
        lay.addLayout(top)

        # Step 3's box: what's running (hidden until something runs)
        self._run_box = QFrame()
        self._run_box.setObjectName("card")
        rb = QVBoxLayout(self._run_box)
        rb.setContentsMargins(14, 12, 14, 12)
        rb.setSpacing(8)
        head = QHBoxLayout()
        self._run_title = QLabel()
        theme.set_font(self._run_title, "body", bold=True)
        head.addWidget(self._run_title, 1)
        self._stop = QPushButton("Stop")
        icons.put(self._stop, "circle-stop")
        theme.fix_height(self._stop, "action")
        self._stop.clicked.connect(self.stop)
        head.addWidget(self._stop)
        self._restart = QPushButton("Restart Prometheus")
        self._restart.setObjectName("primaryBtn")
        icons.put(self._restart, "rotate-ccw", "on_accent")
        theme.fix_height(self._restart, "action")
        self._restart.clicked.connect(self.restart_requested)
        self._restart.hide()
        head.addWidget(self._restart)
        self._open_report = QPushButton("Open the report")
        icons.put(self._open_report, "file-text")
        theme.fix_height(self._open_report, "action")
        self._open_report.hide()
        self._open_report.clicked.connect(
            lambda: self._report_path and QDesktopServices.openUrl(QUrl.fromLocalFile(self._report_path)))
        self._report_path = ""
        head.addWidget(self._open_report)
        rb.addLayout(head)
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(6)
        rb.addWidget(self._bar)
        self._last = QLabel()
        self._last.setObjectName("infoLabel")
        self._last.setWordWrap(True)
        rb.addWidget(self._last)
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(2000)
        self._log.setFixedHeight(140)
        self._log.setFont(theme.qfont("small"))
        rb.addWidget(self._log)
        self._run_box.hide()
        lay.addWidget(self._run_box)

        self._cards = QVBoxLayout()
        self._cards.setSpacing(12)
        lay.addLayout(self._cards)
        lay.addStretch()
        self.report = None              # checked when the section is first opened (refresh)

    # ── Step 1 ────────────────────────────────────────────────────────────

    def refresh(self):
        if self._scan is not None and self._scan.isRunning():
            return
        self._summary.setText("Checking what's here…")
        self._again.setEnabled(False)
        self._scan = _Scan(self._where(), self._whisper, self)
        self._scan.done.connect(self._show)
        self._scan.start()

    # ── Step 2 ────────────────────────────────────────────────────────────

    def _show(self, report):
        self.report = report
        self._again.setEnabled(True)
        while self._cards.count():
            item = self._cards.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._buttons = []
        missing = report.missing()
        size = inventory.gb(report.total)
        fits = report.total <= report.limit_gib * 2 ** 30
        self._summary.setText(
            ("Everything is here." if not missing else
             f"{len(missing)} part{'s' if len(missing) != 1 else ''} missing or outside this folder.")
            + f" This copy is {size}" + (f" — fits a {report.card_gb} GB card." if fits else
                                         f" — too big for a {report.card_gb} GB card ({report.limit_gib} GB usable)."))
        groups = []
        for it in report.items:
            if it.group not in groups:
                groups.append(it.group)
        self._jobs_shown = set()      # one button per command ("Set up voice" covers three rows)
        for g in groups:
            self._cards.addWidget(self._group(g, [i for i in report.items if i.group == g]))
        self._cards.addWidget(self._storage(report))
        self._enable_buttons(self._proc is None)

    def _group(self, name, items):
        card = QFrame()
        card.setObjectName("card")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        needed = [i for i in items if i.state != inventory.OPTIONAL]     # optional parts don't count
        ok = sum(1 for i in needed if i.state == inventory.OK)
        v.addWidget(icons.heading(f"{name}  ·  {ok} of {len(needed)} here", GROUP_ICONS.get(name, "package"),
                                  "title"))
        for it in items:
            v.addWidget(self._row(it))
        return card

    def _row(self, it):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 2, 0, 2)
        h.setSpacing(10)
        mark, tone = MARKS.get(it.state, ("circle-help", "text_muted"))
        h.addWidget(icons.label(QLabel(), mark, tone, "button"), 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(1)
        name = QLabel(it.name + (f"  ·  {inventory.gb(it.size_bytes)}" if it.size_bytes >= 2 ** 20 else ""))
        name.setWordWrap(True)
        words.addWidget(name)
        if it.detail:
            d = QLabel(it.detail)
            d.setObjectName("infoLabel")
            d.setWordWrap(True)
            d.setTextInteractionFlags(Qt.TextSelectableByMouse)
            words.addWidget(d)
        h.addLayout(words, 1)
        if it.job and tuple(it.job.args) in self._jobs_shown:
            same = QLabel("comes with the one above")
            same.setObjectName("infoLabel")
            h.addWidget(same, 0, Qt.AlignTop)
        elif it.job:
            self._jobs_shown.add(tuple(it.job.args))
            side = QVBoxLayout()
            side.setSpacing(2)
            btn = QPushButton(it.job.label)
            icons.put(btn, "upload" if it.job.label.startswith(("Copy", "Bring", "Put")) else
                      "clipboard-check" if it.group == "Check" else "circle-plus")
            theme.fix_height(btn, "action")
            btn.clicked.connect(lambda _=False, i=it: self.run(i))
            side.addWidget(btn, 0, Qt.AlignRight)
            bits = [b for b in ("needs internet" if it.job.online else "", it.job.size, it.job.long) if b]
            if bits:
                cap = QLabel(" · ".join(bits))
                cap.setObjectName("infoLabel")
                side.addWidget(cap, 0, Qt.AlignRight)
            h.addLayout(side)
            self._buttons.append(btn)
        return row

    def _storage(self, report):
        """Step 5: the biggest folders, each with a bar the share of the card."""
        card = QFrame()
        card.setObjectName("card")
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        v.addWidget(icons.heading(f"Storage  ·  {inventory.gb(report.total)} of {report.limit_gib} GB "
                                  f"on a {report.card_gb} GB card", "folder-open", "title"))
        card_bytes = report.limit_gib * 2 ** 30
        for size, name in report.folders[:9]:
            if size < 2 ** 20:
                break
            row = QHBoxLayout()
            label = QLabel(name)
            label.setMinimumWidth(150)
            row.addWidget(label)
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            bar.setRange(0, 1000)
            bar.setValue(max(4, int(1000 * size / card_bytes)))
            row.addWidget(bar, 1)
            amount = QLabel(inventory.gb(size))
            amount.setObjectName("infoLabel")
            amount.setMinimumWidth(64)
            amount.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(amount)
            v.addLayout(row)
        return card

    # ── Step 3 ────────────────────────────────────────────────────────────

    def run(self, item):
        if self._proc is not None:
            return
        job = item.job
        if getattr(job, "confirm", ""):
            from ui.layout_helpers import confirm_danger
            if not confirm_danger(self, item.name, job.confirm, job.label):
                return
        self._job, self._report_file = job, ""
        self._run_box.show()
        self._run_title.setText(f"{job.label}: {item.name}")
        self._log.clear()
        self._last.setText("Starting…" + (f" This can take {job.long}." if job.long else ""))
        self._bar.setRange(0, 0)                    # busy until a percentage shows
        self._stop.show()
        self._restart.hide()
        self._open_report.hide()
        self._enable_buttons(False)
        proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONUTF8", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(PROJECT_DIR))
        proc.setProcessChannelMode(QProcess.MergedChannels)
        if os.name == "nt" and hasattr(proc, "setCreateProcessArgumentsModifier"):
            def no_window(args):
                args.flags |= 0x08000000            # CREATE_NO_WINDOW: no black window
            try:
                proc.setCreateProcessArgumentsModifier(no_window)
            except Exception:
                pass
        proc.readyReadStandardOutput.connect(self._read)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._failed)
        self._proc = proc
        proc.start(python_program(), ["-u", *job.args])

    def _read(self):
        if self._proc is None:
            return
        text = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace").replace("\r", "\n")
        lines = [ln.rstrip() for ln in text.split("\n") if ln.strip()]
        if not lines:
            return
        for ln in lines:
            self._log.appendPlainText(ln)
            found = re.search(r"logs[\\/]+bench_\S+\.md", ln)
            if found:
                self._report_file = found.group(0)
        self._last.setText(lines[-1][:200])
        pct = _PERCENT.findall(lines[-1])
        if pct:
            self._bar.setRange(0, 1000)
            self._bar.setValue(int(min(100.0, float(pct[-1])) * 10))

    def stop(self):
        if self._proc is not None:
            self._last.setText("Stopping…")
            pid = self._proc.processId()
            if os.name == "nt" and pid:
                # the whole tree (pip, worker processes)
                import subprocess
                from core.app import quiet
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **quiet.tool())
            self._proc.kill()

    def _failed(self, error):
        if error == QProcess.FailedToStart:
            self._last.setText(f"Couldn't start {python_program()}")
            self._done(ok=False)

    # ── Step 4 ────────────────────────────────────────────────────────────

    def _finished(self, code, status):
        self._read()
        self._done(ok=status == QProcess.NormalExit and code == 0, code=code)

    def _done(self, ok: bool, code: int = -1):
        job, self._proc = self._job, None
        self._stop.hide()
        self._bar.setRange(0, 1000)
        self._bar.setValue(1000 if ok else 0)
        self._last.setText(("✓ Done." if ok else f"⚠ It stopped before finishing (exit {code}) — "
                            "the lines above say why. Running it again carries on where it can.")
                           + (" Restart Prometheus to use it." if ok and job and job.restart else ""))
        if ok and job and job.restart:
            self._needs_restart = True
        self._restart.setVisible(self._needs_restart)
        if self._report_file:
            self._report_path = str(PROJECT_DIR / self._report_file.replace("\\", "/"))
            self._open_report.show()
        self._enable_buttons(True)
        self.refresh()

    def _enable_buttons(self, on: bool):
        for b in self._buttons:
            try:
                b.setEnabled(on)
            except RuntimeError:
                pass

    def busy(self) -> bool:
        return self._proc is not None
