"""
Library › Study a topic (core/library/study.py): while the PC is online,
Prometheus reads Wikibooks, Wikipedia and Wikiversity on one subject or several
("C programming, Python, physics, mathematics, electronics") for as long as you
give each, and writes study notes it uses from then on — in answers and in the
code it writes — offline.

Step 1: the subjects, how long each, the level (University: concepts, theory,
        formulas, worked examples — or Practical) → Start
Step 2: a thread reads and writes notes (StudyWorker); the page shows what
        it's reading, how many notes so far, and Stop
Step 3: when it ends, the notes are added to the library (tools/ingest.py
        --source study, its own process) so searches and answers find them
Step 4: "Studied so far": each topic with its notes, Study more, Open the notes
Gaps: "Questions it couldn't answer" (core/library/gaps.py) — filled by itself
      when online (the window's GapFiller), or Fill now
"""

from PySide6.QtCore import QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from core.library import study
from ui import icons, theme
from ui.panels.import_bar import IngestRunner

TIMES = [("10 minutes", 10), ("30 minutes", 30), ("1 hour", 60), ("2 hours", 120)]


class StudyWorker(QThread):
    """Step 2, off the window's thread: each subject in turn. `said(text, read, skipped)` as it goes."""
    said = Signal(str, int, int)
    finished_with = Signal(int, int)           # notes written, pages skipped (all subjects)

    def __init__(self, topics, minutes: int, llm, config, vault=None, level: str = "university", sites=()):
        super().__init__()
        self.sites = list(sites)
        self.topics = [topics] if isinstance(topics, str) else list(topics)
        self.minutes, self.level = minutes, level
        self.llm, self.config, self.vault = llm, config, vault
        self.run_ = None
        self._stopped = False

    def _complete(self, system: str, prompt: str) -> str:
        # The speaker writes better notes; thinking off, a long wait allowed (a processor is slow)
        return self.llm.complete(system, prompt, temperature=0.2, max_tokens=700, timeout=240,
                                 model=getattr(self.config, "speaker_model", ""))

    def run(self):
        read = skipped = 0
        for n, topic in enumerate(self.topics, 1):
            if self._stopped:
                break
            lead = f"{topic} ({n} of {len(self.topics)}): " if len(self.topics) > 1 else ""
            self.run_ = study.Study(topic, self._complete, minutes=self.minutes, level=self.level, sites=self.sites,
                                    style=getattr(self.config, "code_style", "procedural"), vault=self.vault,
                                    progress=lambda text, p, lead=lead, r=read, k=skipped:
                                    self.said.emit(lead + text, r + p.read, k + p.skipped))
            try:
                p = self.run_.run()
                read, skipped = read + p.read, skipped + p.skipped
            except Exception as e:
                self.said.emit(f"{lead}stopped: {e}", read, skipped)
                continue
            # Then it tests itself on what it has read (alone, then with its notes)
            if not self._stopped:
                r = study.self_test(topic, self._complete, n=5,
                                    progress=lambda text, lead=lead, r_=read, k=skipped:
                                    self.said.emit(lead + "Testing itself — " + text, r_, k))
                if r.asked:
                    self.said.emit(lead + r.words(), read, skipped)
        self.finished_with.emit(read, skipped)

    def stop(self):
        self._stopped = True
        if self.run_ is not None:
            self.run_.stop()


class TestWorker(QThread):
    """Test itself on one subject (Studied so far › Test itself)."""
    said = Signal(str)
    finished_with = Signal(object)

    def __init__(self, topic: str, llm, config):
        super().__init__()
        self.topic, self.llm, self.config = topic, llm, config

    def run(self):
        complete = lambda system, prompt: self.llm.complete(        # noqa: E731
            system, prompt, temperature=0.2, max_tokens=300, timeout=240,
            model=getattr(self.config, "speaker_model", ""))
        try:
            result = study.self_test(self.topic, complete, n=8, progress=self.said.emit)
        except Exception as e:
            self.said.emit(f"Stopped: {e}")
            result = study.TestResult()
        self.finished_with.emit(result)


class MeaningWorker(QThread):
    """Which subjects could mean several things (core/library/study.meanings) — on a thread, it's online."""
    found = Signal(object)                     # {subject: [{"topic", "about"}]}

    def __init__(self, subjects):
        super().__init__()
        self.subjects = subjects

    def run(self):
        out = {}
        for subject in self.subjects:
            try:
                out[subject] = study.meanings(subject)
            except Exception:
                out[subject] = []
        self.found.emit(out)


class ChooseMeaning(QDialog):
    """
    "python" could be the snakes, Monty Python or the programming language:
    one button per meaning (what it is under the name), "Just <word>", Cancel.
    chosen = the subject to study, or None (cancelled).
    """

    def __init__(self, word: str, options, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Which {word}?")
        self.chosen = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)
        ask = QLabel(f"“{word}” can mean different things. Which one should it study?")
        ask.setWordWrap(True)
        lay.addWidget(ask)
        for o in options:
            b = QPushButton(f"{o['topic']}\n{o['about'][:90]}")
            b.setObjectName("meaningBtn")
            b.setToolTip(o["about"])
            theme.fix_height(b, "foot")
            b.clicked.connect(lambda _=False, t=o["topic"]: self._pick(t))
            lay.addWidget(b)
        row = QHBoxLayout()
        plain = QPushButton(f"Just “{word}”")
        plain.clicked.connect(lambda: self._pick(word))
        cancel = QPushButton("Cancel")
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        for b in (plain, cancel):
            theme.fix_height(b, "action")
        row.addWidget(plain)
        row.addStretch()
        row.addWidget(cancel)
        lay.addLayout(row)

    def _pick(self, topic: str):
        self.chosen = topic
        self.accept()


class StudyPage(QWidget):
    studied = Signal(int)                      # notes added to the library
    forgotten = Signal(int)                    # notes deleted (their passages leave the library)
    gaps_changed = Signal()                    # a gap removed / the switch changed

    def __init__(self, llm=None, config=None, ai_ready=lambda: True, vault=lambda: None, parent=None,
                 filler=None, fill_now=None):
        super().__init__(parent)
        self.llm, self.config, self._ai_ready, self._vault = llm, config, ai_ready, vault
        self._filler_of, self._fill_now = filler, fill_now
        self._worker = None
        self._minutes = 30
        self._elapsed = 0
        self._notes = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(12)
        outer.addWidget(icons.heading("Study a topic", "graduation-cap", "heading"))
        about = QLabel("While this computer is online, Prometheus teaches itself a subject: it reads free "
                       "textbooks (Wikibooks, LibreTexts, All About Circuits, the Python documentation, any site "
                       "you add), Wikipedia and Wikiversity, and writes notes for itself in its own words — concepts, the theory behind them, formulas, worked examples, "
                       "mistakes to avoid — keeping only what the pages say, linked to each other. Every "
                       "section uses them from then on, offline, and so does the code it writes.")
        about.setObjectName("hint")
        about.setWordWrap(True)
        outer.addWidget(about)

        # Step 1
        card = QFrame()
        card.setObjectName("card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(14, 12, 14, 12)
        cv.setSpacing(10)
        row = QHBoxLayout()
        self._topic = QLineEdit()
        self._topic.setPlaceholderText("One subject or several, with commas — C programming, Python, physics, "
                                       "mathematics, electronics")
        self._topic.returnPressed.connect(self._start)
        cv.addWidget(self._topic)
        # Not just the wikis: any websites (online textbooks, documentation) — the
        # free textbooks suggested for the subject are read as well
        self._sites = QLineEdit()
        self._sites.setPlaceholderText("Also read these websites (optional) — e.g. an online textbook's contents page")
        self._sites.textChanged.connect(lambda *_: self._show_suggested())
        self._topic.textChanged.connect(lambda *_: self._show_suggested())
        cv.addWidget(self._sites)
        self._suggested = QLabel("")
        self._suggested.setObjectName("infoLabel")
        self._suggested.setWordWrap(True)
        self._suggested.hide()
        cv.addWidget(self._suggested)
        self._time = QComboBox()
        for words, minutes in TIMES:
            self._time.addItem(f"{words} each", minutes)
        self._time.setCurrentIndex(1)
        row.addWidget(self._time)
        self._level = QComboBox()
        self._level.addItem("University: concepts and theory", "university")
        self._level.addItem("Practical: how to do it", "practical")
        row.addWidget(self._level)
        row.addStretch()
        self._go = QPushButton("Start")
        self._go.setObjectName("primaryBtn")
        icons.put(self._go, "graduation-cap", "on_accent")
        self._go.clicked.connect(self._start)
        row.addWidget(self._go)
        self._stop = QPushButton("Stop")
        icons.put(self._stop, "square")
        self._stop.clicked.connect(self._stop_now)
        self._stop.hide()
        row.addWidget(self._stop)
        cv.addLayout(row)
        # Step 2
        self._bar = QProgressBar()
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(6)
        self._bar.setRange(0, 1000)
        self._bar.hide()
        cv.addWidget(self._bar)
        self._now = QLabel("")
        self._now.setWordWrap(True)
        self._now.hide()
        cv.addWidget(self._now)
        self._counts = QLabel("")
        self._counts.setObjectName("infoLabel")
        self._counts.hide()
        cv.addWidget(self._counts)
        theme.fit_controls(card)
        outer.addWidget(card)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._ticked)
        self._indexer = IngestRunner(self)
        self._indexer.line.connect(lambda t: self._now.setText(t))
        self._indexer.done.connect(self._indexed)

        # Gaps: the questions it couldn't answer, read up on when online
        self._gaps_card = QFrame()
        self._gaps_card.setObjectName("card")
        gv = QVBoxLayout(self._gaps_card)
        gv.setContentsMargins(14, 12, 14, 12)
        gv.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(icons.heading("Questions it couldn't answer", "circle-help", "title"))
        top.addStretch()
        self._fill_btn = QPushButton("Fill now")
        icons.put(self._fill_btn, "graduation-cap")
        self._fill_btn.clicked.connect(self._fill_clicked)
        top.addWidget(self._fill_btn)
        gv.addLayout(top)
        self._auto = QCheckBox("Read up on these by itself when online and nobody's chatting")
        self._auto.setChecked(bool(getattr(config, "fill_gaps", True)))
        self._auto.toggled.connect(self._auto_toggled)
        gv.addWidget(self._auto)
        self._gap_rows = QVBoxLayout()
        self._gap_rows.setSpacing(4)
        gv.addLayout(self._gap_rows)
        self._gap_line = QLabel("")
        self._gap_line.setObjectName("infoLabel")
        self._gap_line.setWordWrap(True)
        self._gap_line.hide()
        gv.addWidget(self._gap_line)
        theme.fit_controls(self._gaps_card)
        outer.addWidget(self._gaps_card)

        # Step 4
        head = QLabel("Studied so far")
        head.setObjectName("groupHeading")
        outer.addWidget(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        self._list = QVBoxLayout(holder)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(8)
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)
        self.refresh()
        self.show_gaps()

    # ── Step 1–2 ───────────────────────────────────────────────────────────

    def _start(self, topic: str = ""):
        """
        Step 1: a subject studied before under another name carries on as that one
                ("python programming" → "Python (programming language)")
        Step 2: a word with several meanings ("python") — Wikipedia is asked, on a
                thread, and you pick one (ChooseMeaning)
        Step 3: then the study run (_begin)
        "Study more" on a subject's row skips Steps 1–2 (it's already named).
        """
        again = bool(topic)
        topic = (topic or self._topic.text()).strip()
        subjects = study.split_topics(topic)
        if not subjects or self._worker is not None or self._indexer.running():
            return
        if self._filling():
            self._show_line("It's reading up on the questions it couldn't answer — a minute, or press Start again "
                            "after it finishes.")
            return
        if not self._ai_ready():
            self._show_line("The AI isn't running yet — study needs it to write the notes.")
            return
        if again:
            self._begin(subjects)
            return
        # Step 1
        merged, new = [], []
        for s_ in subjects:
            same = study.existing_subject(s_)
            (merged if same else new).append((s_, same))
        subjects = [same or s_ for s_, same in merged + new]
        notes = [f"“{s_}” is the same subject as “{same}” — carrying on with it" for s_, same in merged]
        # Step 2
        unsure = [s_ for s_, _ in new]
        if not unsure:
            self._begin(list(dict.fromkeys(subjects)), notes)
            return
        from ui.threads import keep_alive
        self._go.setEnabled(False)
        self._show_line("Checking what " + ", ".join(f"“{s_}”" for s_ in unsure) + " can mean…")
        self._meanings = MeaningWorker(unsure)
        self._meanings.found.connect(lambda found: self._chosen(subjects, found, notes))
        keep_alive(self._meanings)
        self._meanings.start()

    def _chosen(self, subjects, found, notes):
        self._go.setEnabled(True)
        out = []
        for s_ in subjects:
            options = found.get(s_) or []
            if options:
                box = ChooseMeaning(s_, options, self)
                if box.exec() != QDialog.Accepted or not box.chosen:
                    self._show_line("Not started.")
                    return
                chosen = box.chosen
                same = study.existing_subject(chosen)       # chosen a meaning studied before
                if same:
                    notes.append(f"“{chosen}” is the same subject as “{same}” — carrying on with it")
                out.append(same or chosen)
            else:
                out.append(s_)
        self._begin(list(dict.fromkeys(out)), notes)

    def _begin(self, subjects, notes=()):
        topic = ", ".join(subjects)
        self._topic.setText(topic)
        self._minutes = int(self._time.currentData() or 30)
        self._elapsed, self._notes = 0, 0
        from ui.threads import keep_alive
        self._worker = StudyWorker(subjects, self._minutes, self.llm, self.config, self._vault(),
                                   self._level.currentData() or "university", self._site_list())
        self._worker.said.connect(self._heard)
        self._worker.finished_with.connect(self._done)
        keep_alive(self._worker)
        self._worker.start()
        self._go.hide()
        self._stop.show()
        self._stop.setEnabled(True)
        self._topic.setEnabled(False)
        self._time.setEnabled(False)
        self._level.setEnabled(False)
        self._sites.setEnabled(False)
        self._subjects = len(subjects)
        self._bar.show()
        self._bar.setValue(0)
        self._show_line(" ".join(list(notes) + [f"Looking for pages on {subjects[0]}…"]))
        self._counts.show()
        self._counts.setText("")
        self._tick.start()

    def _site_list(self):
        import re
        return [u for u in re.split(r"[\s,;]+", self._sites.text()) if u.startswith(("http://", "https://"))]

    def _show_suggested(self):
        """Which free textbooks it'll read for these subjects, besides the wikis."""
        found = []
        for subject in study.split_topics(self._topic.text()):
            for url in study.suggested_sites(subject):
                host = url.split("/")[2]
                if host not in found:
                    found.append(host)
        found += [u.split("/")[2] for u in self._site_list() if u.split("/")[2] not in found]
        self._suggested.setText("Reads Wikibooks, Wikipedia, Wikiversity" + (" and " + ", ".join(found) if found else ""))
        self._suggested.setVisible(bool(self._topic.text().strip()))

    def _show_line(self, text: str):
        self._now.setText(text)
        self._now.show()

    def _heard(self, text: str, read: int, skipped: int):
        self._now.setText(text)
        self._notes = read
        self._counts.setText(f"{read} note{'s' if read != 1 else ''} written"
                             + (f" · {skipped} page{'s' if skipped != 1 else ''} skipped (too short or off the topic)"
                                if skipped else ""))

    def _ticked(self):
        self._elapsed += 1
        total = self._minutes * 60 * max(1, getattr(self, "_subjects", 1))
        self._bar.setValue(int(min(1.0, self._elapsed / total) * 1000))

    def _stop_now(self):
        if self._worker is not None:
            self._worker.stop()
            self._stop.setEnabled(False)
            self._show_line("Stopping after this page…")
        elif self._indexer.running():
            self._indexer.stop()

    # ── Step 3 ─────────────────────────────────────────────────────────────

    def _done(self, read: int, skipped: int):
        self._worker = None
        self._tick.stop()
        self._bar.setValue(1000)
        if read:
            self._show_line(f"Adding {read} new note{'s' if read != 1 else ''} to the library…")
            self._bar.setRange(0, 0)
            self._stop.setEnabled(True)
            self._indexer.start(["--source", "study"])
        else:
            self._finish_up()
        self.refresh()

    def _indexed(self, ok: bool, code: int):
        self._bar.setRange(0, 1000)
        self._bar.setValue(1000)
        if ok:
            self._show_line(f"✓ {self._notes} note{'s' if self._notes != 1 else ''} added — every section reads "
                            "them now.")
            self.studied.emit(self._notes)
        else:
            self._show_line(f"The notes are written, but adding them to the library stopped (exit {code}). "
                            "Add books › any file, or the next study run, adds them.")
        self._finish_up(keep_line=True)

    def _test(self, topic: str):
        """Test itself on one subject, off the window's thread."""
        if self._worker is not None or self._indexer.running() or getattr(self, "_tester", None) is not None:
            return
        if not self._ai_ready():
            self._show_line("The AI isn't running yet — it needs it to answer its own questions.")
            return
        from ui.threads import keep_alive
        self._tester = TestWorker(topic, self.llm, self.config)
        self._tester.said.connect(self._show_line)
        self._tester.finished_with.connect(self._tested)
        keep_alive(self._tester)
        self._bar.show()
        self._bar.setRange(0, 0)
        self._show_line(f"Testing itself on {topic}…")
        self._tester.start()

    def _tested(self, result):
        self._tester = None
        self._bar.setRange(0, 1000)
        self._bar.setValue(1000)
        self._show_line(result.words())
        self.refresh()

    def _finish_up(self, keep_line: bool = True):
        self._go.show()
        self._stop.hide()
        self._topic.setEnabled(True)
        self._time.setEnabled(True)
        self._level.setEnabled(True)
        self._sites.setEnabled(True)
        if not keep_line:
            self._now.hide()

    # ── Step 4 ─────────────────────────────────────────────────────────────

    def refresh(self):
        while self._list.count():
            item = self._list.takeAt(0)
            w = item.widget()
            if w:                                   # gone now, not after the next redraw
                w.hide()
                w.setParent(None)
                w.deleteLater()
        studied = study.topics()
        if not studied:
            none = QLabel("Nothing yet. Pick a topic above — the notes stay when you go offline.")
            none.setObjectName("hint")
            none.setWordWrap(True)
            self._list.addWidget(none)
        # Grouped by field (Software, Physics…), as the folders are; subjects with no field last
        fields = {}
        for t in studied:
            fields.setdefault(study.field_of(t["topic"]), []).append(t)
        for field in sorted(fields, key=lambda f: (f == "", f)):
            if len(fields) > 1 or field:
                head = QLabel(field or "Other subjects")
                head.setObjectName("groupHeading")
                self._list.addWidget(head)
            for t in fields[field]:
                self._list.addWidget(self._topic_row(t))
        if len(studied) > 1:
            # Everything at once: for a model that got a lot wrong
            row = QHBoxLayout()
            row.addStretch()
            wipe = QPushButton("Forget everything studied")
            wipe.setObjectName("dangerBtn")
            icons.put(wipe, "trash-2", "danger")
            theme.fix_height(wipe, "action")
            wipe.clicked.connect(lambda: self._forget(None))
            row.addWidget(wipe)
            holder = QWidget()
            holder.setLayout(row)
            self._list.addWidget(holder)
        self._list.addStretch()

    # ── Gaps ───────────────────────────────────────────────────────────────

    def busy(self) -> bool:
        return self._busy()

    def show_gaps(self):
        """The open gaps (most asked first) and the last few filled."""
        from core.library.gaps import Gaps
        while self._gap_rows.count():
            item = self._gap_rows.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        g = Gaps()
        waiting = g.open()
        done = sorted([x for x in g.all() if x.status != "open"], key=lambda x: x.last, reverse=True)[:3]
        if not waiting and not done:
            none = QLabel("None yet. When a question finds nothing in the library, it's listed here and read "
                          "up on the next time this computer is online.")
            none.setObjectName("hint")
            none.setWordWrap(True)
            self._gap_rows.addWidget(none)
        for gap in waiting[:12]:
            self._gap_rows.addWidget(self._gap_row(gap))
        if len(waiting) > 12:
            more = QLabel(f"…and {len(waiting) - 12} more")
            more.setObjectName("hint")
            self._gap_rows.addWidget(more)
        for gap in done:
            word = "Answered by its notes now" if gap.status == "filled" else "Not found online either"
            line = QLabel(f"{gap.topic} — {word}")
            line.setObjectName("hint")
            line.setWordWrap(True)
            self._gap_rows.addWidget(line)
        self._fill_btn.setEnabled(bool(waiting))

    def _gap_row(self, gap) -> QWidget:
        row = QFrame()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        words = QLabel(f"<b>{gap.topic}</b><br>{gap.words()} · asked {gap.asked} time"
                       f"{'s' if gap.asked != 1 else ''}" + (f" · looked {gap.tries}×" if gap.tries else ""))
        words.setWordWrap(True)
        words.setToolTip(gap.question)
        lay.addWidget(words, 1)
        drop = QPushButton()
        icons.put(drop, "x", tip="Take it off the list")
        theme.fix_square(drop, "row")
        drop.clicked.connect(lambda _=False, t=gap.topic: self._drop_gap(t))
        lay.addWidget(drop)
        return row

    def _drop_gap(self, topic: str):
        from core.library.gaps import Gaps
        Gaps().remove(topic)
        self.show_gaps()
        self.gaps_changed.emit()

    def _auto_toggled(self, on: bool):
        if self.config is not None:
            self.config.fill_gaps = bool(on)
            try:
                self.config.save()
            except Exception:
                pass

    def _fill_clicked(self):
        if self._busy():
            self.show_gap_line("Wait for the study that's running to finish first.")
            return
        if not self._ai_ready():
            self.show_gap_line("The AI isn't running yet — it needs it to write the notes.")
            return
        if self._fill_now is None or not self._fill_now():
            self.show_gap_line("Already reading up on them.")
            return
        self.show_gap_line("Checking the connection…")

    def show_gap_line(self, text: str):
        self._gap_line.setText(text)
        self._gap_line.show()

    def _busy(self) -> bool:
        return (self._worker is not None or self._indexer.running()
                or getattr(self, "_tester", None) is not None or self._filling())

    def _filling(self) -> bool:
        """The window is reading up on gaps (one study at a time)."""
        return bool(self._filler_of) and self._filler_of().busy()

    def _forget(self, topic):
        """
        Forget a subject, or everything (topic None): its notes, their Obsidian
        copies and their place in the library. Asks first.
        """
        from ui.layout_helpers import confirm_danger
        if self._busy():
            self._show_line("Wait for the study or self-test that's running to finish (or Stop it) first.")
            return
        listed = study.topics()
        notes = sum(t["pages"] for t in listed if topic is None or t["topic"] == topic)
        what = f"“{topic}”" if topic else "everything it has studied"
        text = (f"Delete the {notes} note{'s' if notes != 1 else ''} it wrote on {what}, their copies in "
                "Obsidian, and its self-test results? They also leave searches and answers. "
                + ("Notes another subject also uses are kept for that subject. " if topic else "")
                + "Studying it again later reads everything afresh.")
        if not confirm_danger(self, f"Forget {topic}" if topic else "Forget everything studied", text,
                              "Forget it" if topic else "Forget everything"):
            return
        done = study.forget(topic, vault=self._vault())
        kept = f"; {done['kept']} kept for other subjects" if done["kept"] else ""
        self._show_line(f"Forgot {what}: {done['deleted']} note{'s' if done['deleted'] != 1 else ''} "
                        f"deleted{kept}.")
        self.refresh()
        self.forgotten.emit(done["deleted"])

    def _topic_row(self, t: dict) -> QFrame:
        row = QFrame()
        row.setObjectName("card")
        h = QHBoxLayout(row)
        h.setContentsMargins(14, 10, 14, 10)
        h.setSpacing(10)
        h.addWidget(icons.label(QLabel(), "graduation-cap", "text_muted"))
        words = QVBoxLayout()
        name = QLabel(t["topic"])
        name.setWordWrap(True)
        words.addWidget(name)
        facts = [f"{t['pages']} note{'s' if t['pages'] != 1 else ''}"]
        if t["minutes"]:
            facts.append(f"{t['minutes']} min reading")
        if t["waiting"]:
            facts.append(f"{t['waiting']} more page{'s' if t['waiting'] != 1 else ''} found")
        if t["updated"]:
            facts.append(t["updated"])
        info = QLabel(" · ".join(facts))
        info.setObjectName("infoLabel")
        words.addWidget(info)
        test = t.get("test")
        if test and test.get("asked"):
            result = study.TestResult(asked=test["asked"], alone=test["alone"], with_notes=test["with"],
                                      revisit=test.get("revisit", 0))
            scores = QLabel(f"Self-test {test['when']}: " + result.words())
            scores.setObjectName("infoLabel")
            scores.setWordWrap(True)
            words.addWidget(scores)
        h.addLayout(words, 1)
        check = QPushButton("Test itself")
        icons.put(check, "check")
        check.setToolTip("Asks itself questions from its notes — first without them, then with them.\n"
                         "Pages it gets wrong are read again first next time.")
        check.setEnabled(t["pages"] > 0)
        check.clicked.connect(lambda _=False, topic=t["topic"]: self._test(topic))
        h.addWidget(check)
        more = QPushButton("Study more")
        icons.put(more, "graduation-cap")
        more.clicked.connect(lambda _=False, topic=t["topic"]: self._start(topic))
        h.addWidget(more)
        index = study.topic_dir(study.KB_SHELF, t["topic"]) / study.index_name(t["topic"])
        open_ = QPushButton("Open the notes")
        icons.put(open_, "folder-open")
        open_.setEnabled(index.exists() and t["pages"] > 0)
        open_.clicked.connect(lambda _=False, f=index: QDesktopServices.openUrl(QUrl.fromLocalFile(str(f.parent))))
        h.addWidget(open_)
        forget = QPushButton()
        forget.setObjectName("smallBtn")
        theme.fix_square(forget, "action")
        icons.put(forget, "trash-2", "danger",
                  tip=f"Forget {t['topic']}: delete its notes (if it learned something wrong)")
        forget.clicked.connect(lambda _=False, topic=t["topic"]: self._forget(topic))
        h.addWidget(forget)
        theme.fit_controls(row)
        return row
