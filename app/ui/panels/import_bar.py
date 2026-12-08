"""
Add books from the Library page (roadmap item 10): drop PDFs (or a folder of
them) on the page, or press Add books — no command line.

Step 1: what was dropped → the books in it Prometheus can read (.pdf .txt .md
        .html .htm .json), folders searched too
Step 2: which shelf (a knowledge_base folder: the sections that read it get them)
Step 3: copied there (a book already there by name and size is skipped; a
        different one with the same name gets " (2)")
Step 4: the same importer as Settings › Updates › This copy (tools/ingest.py),
        its progress on the page; Stop stops it
Step 5: done → `imported` (the window re-opens the word index: searchable now)
"""

import os
import re
import shutil
from pathlib import Path
from typing import List

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, Signal
from PySide6.QtWidgets import QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, \
    QVBoxLayout

from core.app.paths import PROJECT_DIR
from ui import icons, theme

KB = PROJECT_DIR / "knowledge_base"
READS = (".pdf", ".txt", ".md", ".html", ".htm", ".json")
SKIP_SHELVES = {"wikipedia", "wikipedia_full"}


def books_in(paths: List[str]) -> List[Path]:
    """Step 1: the readable files among what was dropped (folders searched too), each once."""
    out, seen = [], set()
    for p in map(Path, paths):
        files = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in files:
            if f.is_file() and f.suffix.lower() in READS and not f.name.startswith(".") and f.resolve() not in seen:
                seen.add(f.resolve())
                out.append(f)
    return out


def shelves(root: Path = KB) -> List[str]:
    """Step 2: the knowledge_base folders a book can go on."""
    if not root.is_dir():
        return []
    return sorted(d.name for d in root.iterdir()
                  if d.is_dir() and not d.name.startswith((".", "_")) and d.name not in SKIP_SHELVES)


def shelf_name(folder: str) -> str:
    return folder.replace("_", " ").capitalize()


def copy_in(books: List[Path], shelf: str, root: Path = KB) -> List[Path]:
    """Step 3: copy onto the shelf; returns what was copied (skips the same book by name and size)."""
    dest_dir = root / shelf
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for b in books:
        dest = dest_dir / b.name
        if dest.exists():
            if dest.stat().st_size == b.stat().st_size:
                continue                                   # already there
            n = 2
            while dest.exists():
                dest = dest_dir / f"{b.stem} ({n}){b.suffix}"
                n += 1
        shutil.copy2(b, dest)
        copied.append(dest)
    return copied


class ImportBar(QFrame):
    imported = Signal(int)                    # how many books went in

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._books: List[Path] = []
        self._proc = None
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(8)
        row = QHBoxLayout()
        self._what = QLabel("")
        self._what.setWordWrap(True)
        row.addWidget(self._what, 1)
        self._shelf = QComboBox()
        row.addWidget(self._shelf)
        self._go = QPushButton("Add to the library")
        self._go.setObjectName("primaryBtn")
        icons.put(self._go, "book-plus", "on_accent")
        theme.fix_height(self._go, "action")
        self._go.clicked.connect(self._start)
        row.addWidget(self._go)
        self._cancel = QPushButton("Cancel")
        theme.fix_height(self._cancel, "action")
        self._cancel.clicked.connect(self._cancel_or_stop)
        row.addWidget(self._cancel)
        v.addLayout(row)
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(6)
        self._bar.hide()
        v.addWidget(self._bar)
        self._last = QLabel("")
        self._last.setObjectName("infoLabel")
        self._last.setWordWrap(True)
        self._last.hide()
        v.addWidget(self._last)
        theme.fit_controls(self)
        self.hide()

    # ── Steps 1–2 ───────────────────────────────────────────────────────────

    def choose(self, parent=None):
        """Add books (the button): pick files — or a folder, from the same window's 'select folder'."""
        files, _ = QFileDialog.getOpenFileNames(parent or self, "Add books",
                                                str(Path.home()), "Books (*.pdf *.txt *.md *.html *.htm *.json)")
        if files:
            self.offer(files)

    def offer(self, paths: List[str]):
        if self._proc is not None:
            return
        self._books = books_in(paths)
        self._bar.hide()
        self._last.hide()
        if not self._books:
            self._what.setText("Nothing there Prometheus can read — PDF, text, Markdown or web pages.")
            self._shelf.hide()
            self._go.hide()
            self._cancel.setText("Close")
            self.show()
            return
        self._shelf.clear()
        for folder in shelves():
            self._shelf.addItem(shelf_name(folder), folder)
        if self._shelf.count() == 0:
            self._shelf.addItem("General", "general")
        self._shelf.setCurrentIndex(max(0, self._shelf.findData("survival")))
        n = len(self._books)
        names = ", ".join(b.name for b in self._books[:3]) + (f" and {n - 3} more" if n > 3 else "")
        self._what.setText(f"Add {n} book{'s' if n != 1 else ''} ({names}) to the shelf:")
        self._shelf.show()
        self._go.show()
        self._go.setEnabled(True)
        self._cancel.setText("Cancel")
        self.show()

    # ── Steps 3–5 ───────────────────────────────────────────────────────────

    def _start(self):
        shelf = self._shelf.currentData()
        copied = copy_in(self._books, shelf)
        self._go.setEnabled(False)
        self._shelf.setEnabled(False)
        self._bar.show()
        self._last.show()
        if not copied:
            self._last.setText("They're already on that shelf.")
            self._finish(True, 0)
            return
        self._count = len(copied)
        self._what.setText(f"Adding {len(copied)} book{'s' if len(copied) != 1 else ''} to "
                           f"{shelf_name(shelf)} — a minute or so per few books.")
        self._bar.setRange(0, 0)
        self._cancel.setText("Stop")
        from ui.panels.this_copy import python_program
        proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for k, val in (("PYTHONUNBUFFERED", "1"), ("PYTHONUTF8", "1"), ("PYTHONIOENCODING", "utf-8")):
            env.insert(k, val)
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
        proc.finished.connect(lambda code, status: self._finish(status == QProcess.NormalExit and code == 0,
                                                                 self._count, code))
        proc.errorOccurred.connect(lambda e: e == QProcess.FailedToStart and self._finish(False, 0, -1))
        self._proc = proc
        proc.start(python_program(), ["-u", "tools/ingest.py"])

    def _read(self):
        if self._proc is None:
            return
        text = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace").replace("\r", "\n")
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        if lines:
            self._last.setText(lines[-1][:200])
            pct = re.findall(r"(\d+(?:\.\d+)?)\s*%", lines[-1])
            if pct:
                self._bar.setRange(0, 1000)
                self._bar.setValue(int(min(100.0, float(pct[-1])) * 10))

    def _finish(self, ok: bool, count: int, code: int = 0):
        self._proc = None
        self._bar.setRange(0, 1000)
        self._bar.setValue(1000 if ok else 0)
        self._shelf.setEnabled(True)
        self._go.hide()
        self._cancel.setText("Close")
        if ok and count:
            self._what.setText(f"✓ {count} book{'s' if count != 1 else ''} added — they show in searches and "
                               "answers now.")
            self.imported.emit(count)
        elif not ok:
            self._what.setText(f"The import stopped before finishing (exit {code}). The last line below says "
                               "why; adding them again carries on.")

    def _cancel_or_stop(self):
        if self._proc is not None:
            self._last.setText("Stopping…")
            pid = self._proc.processId()
            if os.name == "nt" and pid:
                import subprocess
                from core.app import quiet
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **quiet.tool())
            self._proc.kill()
            return
        self.hide()
