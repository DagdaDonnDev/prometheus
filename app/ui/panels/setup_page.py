"""
The first-launch setup screen: a new copy (the small download from tools/make_release.py)
fetches what it doesn't have yet, once, and then works offline.

It is Settings › Updates › This copy (core/app/inventory.py) as a checklist:
  Step 1: look at this copy (on a thread) — every part not here yet that has a job
          (a library zip beside it, Ollama, the models, voice, Python packages, maps,
          Wikipedia), sizes, and the free space on this drive
  Step 2: tick what to get — the AI, voice, maps and a library found beside it are
          ticked; the big optional things (the million-article Wikipedia, close-up
          maps) aren't; deleting jobs never appear here
  Step 3: Set up → one job after another (same runner as This copy and Add books:
          its own process, percent lines → a bar); a job that needs the internet is
          skipped with a note when there's none; a failed one doesn't stop the rest
  Step 4: done → Restart Prometheus (the AI and voice load at start), or Close
Also opened from Settings › Updates (Open setup).
"""

import re
import shutil
from typing import Dict, List

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout,
                               QWidget)

from core.app import inventory
from core.app.paths import PROJECT_DIR
from ui import page_frame

# Run in this order: packages first (the others use them), the library (no internet
# needed), then the AI, voice, maps, Wikipedia
GROUP_ORDER = ["Prometheus", "Python packages", "Library", "The AI", "Voice", "Map"]
LEFT_OUT = ("Duplicate copies", "Scanned books", "Word search index")       # not first-launch things
LEFT_OUT_GROUPS = ("Check",)                                               # needs the AI working first
NOT_TICKED = ("Wikipedia (top million", "Close-up")                         # big; ticked by choice


def size_gb(words: str) -> float:
    """"about 300 MB" / "0.5–3 GB" / "27 GB download, about 15 GB kept" → the most it needs."""
    best = 0.0
    for a, b, unit in re.findall(r"(\d+(?:\.\d+)?)(?:\s*[–-]\s*(\d+(?:\.\d+)?))?\s*(GB|MB)", words or ""):
        n = float(b or a) / (1000 if unit == "MB" else 1)
        best = max(best, n)
    return best


class _Look(QThread):
    done = Signal(object, float)                 # (report, free GB)

    def __init__(self, point, whisper, parent=None):
        super().__init__(parent)
        self.point, self.whisper = point, whisper

    def run(self):
        report = inventory.scan(point=self.point, whisper_size=self.whisper, sizes=False)
        try:
            free = shutil.disk_usage(PROJECT_DIR).free / 1e9
        except OSError:
            free = 0.0
        self.done.emit(report, free)


class _Online(QThread):
    done = Signal(bool)

    def run(self):
        from core.app import updater
        try:
            self.done.emit(bool(updater.online()))
        except Exception:
            self.done.emit(False)


class _Row(QFrame):
    """One thing to get: a tick, its name and size, then how it went."""

    def __init__(self, item, ticked: bool):
        super().__init__()
        self.setObjectName("card")
        self.item, self.job = item, item.job
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.tick = QCheckBox(item.name)
        self.tick.setChecked(ticked)
        top.addWidget(self.tick, 1)
        self.state = QLabel("")
        self.state.setObjectName("hint")
        top.addWidget(self.state)
        v.addLayout(top)
        bits = [b for b in (self.job.size, "needs the internet" if self.job.online else "",
                            self.job.long and f"takes {self.job.long}") if b]
        self.detail = QLabel(" · ".join(bits) + (f"\n{item.detail}" if item.detail else ""))
        self.detail.setObjectName("hint")
        self.detail.setWordWrap(True)
        v.addWidget(self.detail)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(8)
        self.bar.hide()
        v.addWidget(self.bar)
        self.line = QLabel("")
        self.line.setObjectName("hint")
        self.line.hide()
        v.addWidget(self.line)

    def gb(self) -> float:
        return size_gb(self.job.size) if self.tick.isChecked() else 0.0


class SetupPage(QWidget):
    finished = Signal(bool)                       # restart wanted
    skipped = Signal()
    restart_requested = Signal()

    def __init__(self, where=None, whisper_size: str = "tiny", parent=None):
        super().__init__(parent)
        self.where, self.whisper = where, whisper_size
        self.rows: List[_Row] = []
        self._queue: List[_Row] = []
        self._running = None
        self._online = True
        self._restart = False
        outer, self.header, self.body = page_frame.page(
            "Set up Prometheus", "package",
            "Tick what this copy should have. It needs the internet once; after that it works offline. "
            "Everything stays in this folder, so the folder can go on a USB stick as it is.")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(outer)
        self.space = QLabel("Looking at this copy…")
        self.space.setWordWrap(True)
        self.body.addWidget(self.space)
        self.list = QVBoxLayout()
        self.list.setSpacing(page_frame.SPACING)
        self.body.addLayout(self.list)
        self.have = QLabel("")
        self.have.setObjectName("hint")
        self.have.setWordWrap(True)
        self.body.addWidget(self.have)
        self.skip_btn = self.header.action("Skip for now", slot=self._skip,
                                           tip="Open Prometheus as it is — Settings › Updates opens this again")
        self.go_btn = self.header.action("Set up", slot=self.start, primary=True)
        self.go_btn.setEnabled(False)
        from ui.panels.import_bar import IngestRunner
        self.runner = IngestRunner(self)
        self.runner.line.connect(self._line)
        self.runner.percent.connect(self._percent)
        self.runner.done.connect(self._job_done)
        self.look()

    # ── Step 1 ──────────────────────────────────────────────────────────────

    def look(self):
        from ui.threads import keep_alive
        keep_alive(getattr(self, "_look", None))
        self._look = _Look(self.where() if callable(self.where) else self.where, self.whisper, self)
        self._look.done.connect(self._show)
        self._look.start()

    def _show(self, report, free_gb: float):
        """Step 2: a row per thing to get, grouped, ticked or not."""
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.rows, self.free = [], free_gb
        seen = set()
        have: Dict[str, List[str]] = {}
        # Prometheus itself first: the latest version from GitHub (a copy from a release zip
        # is made updatable — core/app/updater.adopt); it goes in at the restart
        latest = inventory.Item("Prometheus", "Prometheus itself — the latest version", inventory.MISSING,
                                "checks GitHub for a newer version; it's put in when Prometheus restarts, and "
                                "from then on it checks once a day by itself",
                                inventory.Job("Get it", ["-m", "core.app.updater", "--adopt"], online=True,
                                              size="a few MB"))
        items = sorted([latest] + list(report.items),
                       key=lambda i: GROUP_ORDER.index(i.group) if i.group in GROUP_ORDER else 99)
        for item in items:
            if item.state == inventory.OK:
                have.setdefault(item.group, []).append(item.name)
                continue
            job = item.job
            if job is None or job.confirm or item.name.startswith(LEFT_OUT) or item.group in LEFT_OUT_GROUPS:
                continue
            key = tuple(job.args)
            if key in seen:                       # one command can get several things
                continue
            seen.add(key)
            ticked = item.state != inventory.OPTIONAL or item.group == "Library" and "Wikipedia" in item.name
            ticked = ticked and not item.name.startswith(NOT_TICKED)
            row = _Row(item, ticked)
            row.tick.toggled.connect(self._count)
            self.rows.append(row)
            if not any(r.item.group == item.group for r in self.rows[:-1]):
                heading = QLabel(item.group)
                heading.setObjectName("sectionTitle")
                self.list.addWidget(heading)
            self.list.addWidget(row)
        self.have.setText("Already here: " + "; ".join(f"{g} — {', '.join(n)}" for g, n in have.items())
                          if have else "")
        if not self.rows:
            self.space.setText("This copy has everything it needs.")
            self.go_btn.setText("Close")
            self.go_btn.setEnabled(True)
            self.go_btn.clicked.disconnect()
            self.go_btn.clicked.connect(lambda: self.finished.emit(False))
            return
        self.go_btn.setEnabled(True)
        self._count()

    def _count(self):
        need = sum(r.gb() for r in self.rows)
        words = f"Ticked: up to {need:,.1f} GB. Free on this drive: {self.free:,.1f} GB."
        if self.free and need > self.free:
            words += " That's more than there's room for — untick something, or use a bigger drive."
        self.space.setText(words)

    # ── Step 3 ──────────────────────────────────────────────────────────────

    def start(self):
        self._queue = [r for r in self.rows if r.tick.isChecked()]
        if not self._queue:
            self.finished.emit(False)
            return
        for r in self.rows:
            r.tick.setEnabled(False)
            if r in self._queue:
                r.state.setText("Waiting")
        self.go_btn.setText("Stop")
        self.go_btn.clicked.disconnect()
        self.go_btn.clicked.connect(self.stop)
        self.skip_btn.hide()
        self.space.setText("Checking the internet connection…")
        from ui.threads import keep_alive
        keep_alive(getattr(self, "_check", None))
        self._check = _Online(self)
        self._check.done.connect(self._went_online)
        self._check.start()

    def _went_online(self, online: bool):
        self._online = online
        self.space.setText("Setting up. Leave this open until it's done — each part carries on if it's cut off."
                           if online else
                           "No internet connection: what needs one is skipped (open setup again later).")
        self._next()

    def _next(self):
        while self._queue:
            row = self._queue.pop(0)
            if row.job.online and not self._online:
                row.state.setText("Skipped — needs the internet")
                continue
            self._running = row
            row.state.setText("Getting it…")
            row.bar.setValue(0)
            row.bar.show()
            row.line.show()
            args = list(row.job.args)
            self.runner.start(args[1:], script=args[0])
            return
        self._running = None
        self._finish()

    def _line(self, text: str):
        if self._running is not None:
            self._running.line.setText(text[:160])

    def _percent(self, pct: float):
        if self._running is not None:
            self._running.bar.setValue(int(pct))

    def _job_done(self, ok: bool, code: int):
        row = self._running
        if row is not None:
            row.state.setText("Done" if ok else "Didn't finish — see the line below")
            row.bar.setValue(100 if ok else row.bar.value())
            if ok:
                row.bar.hide()
                self._restart = self._restart or row.job.restart
        self._next()

    def stop(self):
        self._queue = []
        if self._running is not None:
            self._running.state.setText("Stopped — open setup again to carry on")
        self.runner.stop()

    def busy(self) -> bool:
        return self.runner.running()

    # ── Step 4 ──────────────────────────────────────────────────────────────

    def _finish(self):
        failed = [r for r in self.rows if r.state.text().startswith(("Didn't", "Skipped", "Stopped"))]
        self.space.setText(("Done. " if not failed else
                            f"Done, except {len(failed)} — open setup again from Settings › Updates to try those. ")
                           + ("Restart Prometheus so the AI and voice load." if self._restart else ""))
        self.go_btn.clicked.disconnect()
        if self._restart:
            self.go_btn.setText("Restart Prometheus")
            self.go_btn.clicked.connect(self.restart_requested.emit)
        else:
            self.go_btn.setText("Close")
            self.go_btn.clicked.connect(lambda: self.finished.emit(False))
        self.skip_btn.setText("Close")
        self.skip_btn.show()
        self.skip_btn.clicked.disconnect()
        self.skip_btn.clicked.connect(lambda: self.finished.emit(self._restart))

    def _skip(self):
        self.skipped.emit()
