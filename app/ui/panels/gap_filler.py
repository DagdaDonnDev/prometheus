"""
Filling the library's gaps (core/library/gaps.py) off the window's thread.

The window owns one GapFiller: it starts it by itself when the computer is
online and nobody's chatting (MainWindow._gap_tick), and the Study page's
"Fill now" starts it too. A message sent while it runs stops it after the page
it's on — the chat comes first.

Step 1: GapWorker (thread) — is GitHub/Wikipedia reachable? no → done, quietly
Step 2: gaps.fill — Study reads a few pages per gap, the librarian checks the
        new notes answer the question
Step 3: new notes → tools/ingest.py --source study (IngestRunner), so every
        chat finds them
Step 4: done(results) — the window says which ones it can answer now
"""

from PySide6.QtCore import QObject, QThread, Signal

from ui.panels.import_bar import IngestRunner


class GapWorker(QThread):
    said = Signal(str)
    finished_with = Signal(object)              # [gaps.Filled] (None = offline)

    def __init__(self, llm, config, vault=None, limit: int = 3):
        super().__init__()
        self.llm, self.config, self.vault, self.limit = llm, config, vault, limit
        self._stopped = False
        self._run = None

    def _complete(self, system: str, prompt: str) -> str:
        return self.llm.complete(system, prompt, temperature=0.2, max_tokens=700, timeout=240,
                                 model=getattr(self.config, "speaker_model", ""))

    def run(self):
        from core.app import updater
        from core.library import gaps
        # Step 1
        if not updater.online("https://en.wikipedia.org"):
            self.finished_with.emit(None)
            return
        # The librarian checks the answer is in the notes (the speaker if there's one model)
        extract = None
        if not getattr(self.config, "low_power_active", False):
            from core.ai.librarian import Librarian
            extract = Librarian(self.llm).extract
        # Step 2
        try:
            results = gaps.fill(self._complete, extract, limit=self.limit, say=self.said.emit,
                                stopped=lambda: self._stopped,
                                study_args={"vault": self.vault,
                                            "style": getattr(self.config, "code_style", "procedural"),
                                            "level": "practical"})
        except Exception as e:
            self.said.emit(f"Stopped: {e}")
            results = []
        self.finished_with.emit(results)

    def stop(self):
        self._stopped = True


class GapFiller(QObject):
    said = Signal(str)
    done = Signal(object)                       # [gaps.Filled], after the notes are in the library
    started = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker = None
        self._results = []
        self._indexer = IngestRunner(self)
        self._indexer.done.connect(self._indexed)

    def busy(self) -> bool:
        return self._worker is not None or self._indexer.running()

    def start(self, llm, config, vault=None, limit: int = 3) -> bool:
        if self.busy():
            return False
        from ui.threads import keep_alive
        self._worker = GapWorker(llm, config, vault, limit)
        self._worker.said.connect(self.said)
        self._worker.finished_with.connect(self._read)
        keep_alive(self._worker)
        self._worker.start()
        self.started.emit()
        return True

    def stop(self):
        if self._worker is not None:
            self._worker.stop()

    def _read(self, results):
        self._worker = None
        if results is None:
            self.said.emit("Offline — the gaps wait for a connection")
            self.done.emit([])
            return
        self._results = results
        # Step 3
        if any(r.read for r in results):
            self.said.emit("Adding the new notes to the library…")
            self._indexer.start(["--source", "study"])
        else:
            self.done.emit(results)

    def _indexed(self, ok: bool, code: int):
        if not ok:
            self.said.emit(f"The notes are written; adding them to the library stopped (exit {code})")
        self.done.emit(self._results)
