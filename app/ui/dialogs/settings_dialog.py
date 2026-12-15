"""
Settings — the forms (SettingsForms), shown as a page of the window
(SettingsPage, owner, 2026-12-03: "dont use a popup setup for settings")
or, for the screenshot tests, as the old dialog (SettingsDialog).

The page saves as you go: a moment after any field changes, everything is
written and `changed` tells the window to apply it (theme, voice, model…).
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QComboBox, QCheckBox, QPushButton,
    QTabWidget, QWidget, QSpinBox, QDoubleSpinBox,
    QGroupBox, QFormLayout, QScrollArea, QPlainTextEdit, QStackedWidget, QFrame
)
from PySide6.QtCore import Qt, QObject, QSize, QThread, QTimer, Signal

from core.app.config import Config
from core.you.memory import Memory
from ui import icons, theme


class SettingsForms:
    """The forms themselves (shared by the page and the dialog)."""

    # (builder, words, icon) — the order they're listed in
    SECTIONS = [("_build_user_tab", "About you", "user"),
                ("_build_assistant_tab", "Assistant", "message-circle"),
                ("_build_model_tab", "Model", "cpu"),
                ("_build_voice_tab", "Voice", "mic"),
                ("_build_appearance_tab", "Appearance", "sun"),
                ("_build_obsidian_tab", "Obsidian", "notebook"),
                ("_build_hub_tab", "Phone and Hub", "smartphone"),
                ("_build_about_tab", "About", "info")]

    def _saved(self):
        """After _save: the dialog closes; the page tells the window."""

    def _build_user_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(12)

        u = self.memory.data["user"]

        self._name_edit = QLineEdit(u.get("name") or "")
        self._name_edit.setPlaceholderText("What should I call you?")
        form.addRow("Your name:", self._name_edit)

        self._location_edit = QLineEdit(u.get("location_estimate") or "")
        self._location_edit.setPlaceholderText("e.g. Temperate forest, Northern Europe")
        form.addRow("Estimated location:", self._location_edit)

        self._skills_edit = QLineEdit(", ".join(u.get("known_skills", [])))
        self._skills_edit.setPlaceholderText("e.g. nursing, carpentry, electronics")
        form.addRow("Known skills:", self._skills_edit)

        # What it has picked up from your chats — fix or remove anything wrong.
        # Lists are comma-separated.
        self._work_edit = QLineEdit(u.get("work") or "")
        self._work_edit.setPlaceholderText("e.g. nurse, at the hospital")
        form.addRow("Work:", self._work_edit)

        self._people_edit = QLineEdit(", ".join(u.get("mentioned_people", [])))
        self._people_edit.setPlaceholderText("e.g. Kate (sister), Max (dog)")
        form.addRow("People and pets:", self._people_edit)

        self._likes_edit = QLineEdit(", ".join(u.get("likes", [])))
        self._likes_edit.setPlaceholderText("e.g. hiking, Inception (favourite film)")
        form.addRow("Likes:", self._likes_edit)

        self._dislikes_edit = QLineEdit(", ".join(u.get("dislikes", [])))
        self._dislikes_edit.setPlaceholderText("e.g. horror films, mornings")
        form.addRow("Doesn't like:", self._dislikes_edit)

        notes = [n for n in u.get("notes", []) if isinstance(n, str)]
        self._notes_edit = QLineEdit("; ".join(notes))
        self._notes_edit.setPlaceholderText("Anything else it should know, separated by ;")
        form.addRow("Notes:", self._notes_edit)

        learned = QLabel("Filled in as you chat. Change or clear anything that's wrong.")
        learned.setObjectName("noteLabel")
        form.addRow(learned)

        # From a file you already have (core/you/about_file): one in your vault that looks
        # like it's about you, or any you pick
        from core.library import obsidian
        from core.you import about_file
        row = QHBoxLayout()
        row.setSpacing(theme.GAP)
        pick = QPushButton("Fill in from a file…")
        icons.put(pick, "file-text")
        theme.fix_height(pick, "row")
        pick.clicked.connect(lambda: self._fill_from_file(None))
        row.addWidget(pick)
        for found in about_file.find_in_vault(obsidian.vault_path())[:2]:
            b = QPushButton(f"Fill in from {found.name}")
            icons.put(b, "notebook-pen")
            theme.fix_height(b, "row")
            b.setToolTip(f"Found in your Obsidian vault: {found}")
            b.clicked.connect(lambda _=False, f=found: self._fill_from_file(f))
            row.addWidget(b)
        row.addStretch()
        form.addRow(row)
        self._fill_said = QLabel("")
        self._fill_said.setObjectName("hint")
        self._fill_said.setWordWrap(True)
        self._fill_said.hide()
        form.addRow(self._fill_said)

        self._notice = QCheckBox("Let the model notice things about you too (you confirm each in Review)")
        self._notice.setChecked(self.config.notice_facts)
        form.addRow(self._notice)

        self._journal_ai = QCheckBox("Let Prometheus read my journal when I ask about what happened")
        self._journal_ai.setChecked(getattr(self.config, "journal_for_ai", True))
        form.addRow(self._journal_ai)

        self._day_spin = QSpinBox()
        self._day_spin.setMinimum(1)
        self._day_spin.setMaximum(9999)
        self._day_spin.setValue(u.get("day_count", 1))
        form.addRow("Current day:", self._day_spin)

        return w

    def _fill_from_file(self, path=None):
        """
        Step 1: the file (picked, or found in the vault)
        Step 2: what it says about them — properties and "Key: value" lines at once,
                the rest by the small model on a thread (FileReader)
        Step 3: you tick what to keep (ChooseFacts); only then is it saved
        """
        from PySide6.QtWidgets import QFileDialog
        if path is None:
            name, _ = QFileDialog.getOpenFileName(self if isinstance(self, QWidget) else None,
                                                  "A file about you", "", "Notes (*.md *.txt);;All files (*)")
            if not name:
                return
            path = name
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError as e:
            self._fill_said.setText(f"Couldn't read it: {e}")
            self._fill_said.show()
            return
        llm = getattr(self, "llm", None)
        self._fill_said.setText("Reading it…" + (" (the small model reads the plain sentences)" if llm else ""))
        self._fill_said.show()
        from ui.threads import keep_alive
        self._file_reader = FileReader(text, llm)
        self._file_reader.read.connect(lambda found, p=str(path): self._choose_facts(p, found))
        keep_alive(self._file_reader)
        self._file_reader.start()

    def _choose_facts(self, path: str, found):
        from pathlib import Path
        from core.you import about_file
        if not found:
            self._fill_said.setText(f"Found nothing about you in {Path(path).name}.")
            return
        box = ChooseFacts(Path(path).name, found, self if isinstance(self, QWidget) else None)
        if box.exec() != QDialog.Accepted:
            self._fill_said.setText("Nothing changed.")
            return
        n = about_file.apply(self.memory, box.chosen())
        self._refresh_user_fields()
        self._fill_said.setText(f"Filled in {n} thing{'s' if n != 1 else ''} from {Path(path).name}.")

    def _refresh_user_fields(self):
        """Show memory again after Obsidian edits were read back into it."""
        u = self.memory.data["user"]
        self._name_edit.setText(u.get("name") or "")
        self._location_edit.setText(u.get("location_estimate") or "")
        self._skills_edit.setText(", ".join(u.get("known_skills", [])))
        self._work_edit.setText(u.get("work") or "")
        self._people_edit.setText(", ".join(u.get("mentioned_people", [])))
        self._likes_edit.setText(", ".join(u.get("likes", [])))
        self._dislikes_edit.setText(", ".join(u.get("dislikes", [])))
        self._notes_edit.setText("; ".join(n for n in u.get("notes", []) if isinstance(n, str)))
        self._day_spin.setValue(u.get("day_count", 1))

    def _build_obsidian_tab(self) -> QWidget:
        """
        The vault folder, whether your own notes are used, and Update now.

        Step 1: choose the vault (the folder Obsidian opened)
        Step 2: Update now — saves what's in the You tab, reads back Me.md
                edits, writes the mind map (also done when the app closes)
        """
        from PySide6.QtWidgets import QCheckBox, QFileDialog
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        row = QHBoxLayout()
        self._vault_edit = QLineEdit(self.config.obsidian_vault or "")
        self._vault_edit.setPlaceholderText("Your vault folder")
        browse = QPushButton("Browse…")

        def pick():
            d = QFileDialog.getExistingDirectory(self, "Choose your Obsidian vault",
                                                 self._vault_edit.text() or "")
            if d:
                self._vault_edit.setText(d)
        browse.clicked.connect(pick)
        row.addWidget(self._vault_edit, 1)
        row.addWidget(browse)
        lay.addWidget(QLabel("Vault folder:"))
        lay.addLayout(row)

        self._use_notes = QCheckBox("Use my other notes as a source")
        self._use_notes.setChecked(self.config.obsidian_use_notes)
        lay.addWidget(self._use_notes)

        sync_row = QHBoxLayout()
        sync_btn = QPushButton("Update now")
        sync_btn.setObjectName("primaryBtn")
        self._obsidian_status = QLabel("")
        self._obsidian_status.setObjectName("noteLabel")
        self._obsidian_status.setWordWrap(True)
        self._obsidian_status.hide()                 # shown once there's something to say
        sync_btn.clicked.connect(self._sync_obsidian_now)
        sync_btn.setEnabled(self._obsidian_sync is not None)
        sync_row.addWidget(sync_btn, 0, Qt.AlignLeft)
        sync_row.addWidget(self._obsidian_status, 1)
        lay.addLayout(sync_row)

        about = QLabel(
            "Open Graph view in Obsidian to see the map.\n\n"
            "Me: what it knows about you. Change the properties there and it picks the change up.\n\n"
            "One note per section, linking that section's chats and the topics in them.\n\n"
            "Your own notes are never changed. With the box ticked, the knowledge sections can use "
            "them, and the Prometheus section reads a note when you mention it by name.\n\n"
            "It also updates when you close Prometheus."
        )
        about.setObjectName("noteLabel")
        about.setWordWrap(True)
        lay.addWidget(about)
        lay.addStretch()
        return w

    def _sync_obsidian_now(self):
        from core.library import obsidian
        self._save_user_fields()
        self.config.obsidian_vault = self._vault_edit.text().strip()
        self.config.obsidian_use_notes = self._use_notes.isChecked()
        obsidian.set_vault(self.config.obsidian_vault, self.config.obsidian_use_notes)
        msg = self._obsidian_sync() if self._obsidian_sync else ""
        n = obsidian.note_count() if self.config.obsidian_use_notes else 0
        if obsidian.vault_path() and self.config.obsidian_use_notes:
            msg += f" {n} of your notes available as a source."
        self._obsidian_status.setText(msg)
        self._obsidian_status.setVisible(bool(msg))
        self._refresh_user_fields()

    def _build_assistant_tab(self) -> QWidget:
        """
        Who's talking: pick a voice, and give that voice its own name and
        personality. Each voice remembers its own; switching voices here
        brings back that voice's name and personality.
        """
        from PySide6.QtWidgets import QPlainTextEdit
        import copy
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(12)

        # Step 1: the voice (from voices/ — one folder per character)
        self._profiles = copy.deepcopy(self.config.voice_profiles)
        self._voice_combo = QComboBox()
        from core.voice.voice_manager import VoiceManager
        voices = VoiceManager().all_voices()
        if voices:
            for v in voices:
                self._voice_combo.addItem(v.name)
            idx = self._voice_combo.findText(self.config.tts_voice)
            self._voice_combo.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self._voice_combo.addItem("No voices found")
            self._voice_combo.setEnabled(False)
        form.addRow("Voice:", self._voice_combo)
        self._shown_voice = self._current_voice()

        # Step 2: which character it plays — separate from the voice (owner, 2026-12-10:
        # "interchange voice personalities to be separate to the voices"): the voice's
        # own, any of the characters on any voice, or your own words
        from core.voice.personas import PERSONAS
        self._character = QComboBox()
        self._character.addItem("This voice's own", "own")
        for key, p in PERSONAS.items():
            self._character.addItem(p["name"], key)
        self._character.addItem("My own (write it below)", "custom")
        form.addRow("Character:", self._character)

        # Step 3: that voice's name and personality
        self._assistant_name = QLineEdit(self.config.assistant_name or "Prometheus")
        self._assistant_name.setPlaceholderText("Prometheus")
        self._assistant_name.setMaxLength(40)
        form.addRow("Name:", self._assistant_name)

        self._assistant_persona = QPlainTextEdit(self.config.assistant_persona or "")
        self._assistant_persona.setPlaceholderText(
            "How this voice comes across — leave empty for a plain, easy-going friend.\n"
            "e.g. a calm old sailor who's seen a lot and doesn't rush you\n"
            "e.g. dry sense of humour, straight talker, loves a tangent"
        )
        self._assistant_persona.setFixedHeight(96)
        form.addRow("Personality:", self._assistant_persona)
        self._show_character()
        self._character.activated.connect(self._pick_character)
        self._assistant_persona.textChanged.connect(self._show_character)
        self._voice_combo.currentTextChanged.connect(self._swap_profile)

        note = QLabel(
            "The name shows in the header and on the chat tab. Personality shapes\n"
            "how it talks to you; library answers stay factual."
        )
        note.setObjectName("noteLabel")
        from PySide6.QtWidgets import QSizePolicy
        note.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        form.addRow(note)
        return w

    @staticmethod
    def _built_in_for(voice: str):
        from core.voice.personas import built_in
        return built_in(voice)

    def _pick_character(self, _index=None):
        """A character picked: its name and manner fill the fields (they stay editable);
        "My own" keeps what's typed, or empties a character's text to write your own."""
        from core.voice.personas import PERSONAS, built_in, character
        key = self._character.currentData()
        if key == "own":
            prof = self._built_in_for(self._current_voice())
            if prof is None:                         # a voice with no character: plain
                self._assistant_persona.setPlainText("")
                return
        elif key == "custom":
            if character(self._assistant_persona.toPlainText()):
                self._assistant_persona.setPlainText("")
            self._assistant_persona.setFocus()
            return
        else:
            prof = built_in(key)
        self._assistant_name.setText(prof["name"])
        self._assistant_persona.setPlainText(prof["persona"])

    def _show_character(self):
        """The list shows which character the personality text is (or "My own")."""
        from core.voice.personas import character
        key = character(self._assistant_persona.toPlainText())
        own = self._built_in_for(self._current_voice())
        if key and own and own["persona"] == self._assistant_persona.toPlainText().strip():
            key = "own"
        i = self._character.findData(key or ("own" if not self._assistant_persona.toPlainText().strip()
                                              and own is None else "custom"))
        self._character.blockSignals(True)
        self._character.setCurrentIndex(max(0, i))
        self._character.blockSignals(False)

    def _current_voice(self) -> str:
        return self._voice_combo.currentText() if self._voice_combo.isEnabled() else ""

    def _keep_profile(self):
        """The fields as typed → the profile of the voice they belong to."""
        if self._shown_voice:
            self._profiles[self._shown_voice] = {
                "name": self._assistant_name.text().strip() or "Prometheus",
                "persona": self._assistant_persona.toPlainText().strip()}

    def _swap_profile(self, voice: str):
        """Voice changed: keep what was typed for the old one, show the new one's."""
        self._keep_profile()
        self._shown_voice = voice
        prof = self._profiles.get(voice)
        if not prof:
            from core.voice.personas import built_in      # a character voice's own personality
            prof = built_in(voice) or {"name": voice or "Prometheus", "persona": ""}   # else plain, its own name
        if prof:
            self._assistant_name.setText(prof.get("name") or "Prometheus")
            self._assistant_persona.setPlainText(prof.get("persona", ""))
        # a voice with no profile yet starts from what's showing — edit it from there
        self._show_character()

    def _build_model_tab(self) -> QWidget:
        """
        Pick the models. Each box lists what's installed in Ollama, and
        you can also type any model name (get it first with python -m core.ai.ollama_local --pull).
        """
        from core.ai.llm import LLMEngine

        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(12)

        self._ollama_url = QLineEdit(self.config.ollama_url)
        self._ollama_url.setPlaceholderText("http://localhost:11434")
        form.addRow("Ollama address:", self._ollama_url)

        # Pick from what Ollama has installed — no typing.
        # Two models work together: the speaker talks to you; the librarian
        # only reads the library and passes the speaker the facts.
        self._fast_model = QComboBox()            # the speaker
        form.addRow("Speaker (talks to you):", self._fast_model)

        self._companion_model = QComboBox()       # the librarian
        form.addRow("Librarian (reads the library):", self._companion_model)

        # The model that writes apps (core/apps.py) — "" = the speaker. A coding model writes
        # them better (qwen2.5-coder:7b passed a supplies tracker the 4B general model couldn't)
        self._app_model = QComboBox()
        form.addRow("Writes apps:", self._app_model)

        self._two_models = QCheckBox("Use the librarian (the speaker only states facts it found)")
        self._two_models.setChecked(self.config.two_models)
        self._two_models.toggled.connect(self._companion_model.setEnabled)
        self._companion_model.setEnabled(self.config.two_models)
        form.addRow(self._two_models)

        # Performance: Automatic picks full or low power from the hardware
        self._power = QComboBox()
        for label, value in (("Automatic (recommended)", "auto"), ("Full", "full"),
                             ("Low power — leaner, quicker answers on slow computers", "low")):
            self._power.addItem(label, value)
        self._power.setCurrentIndex(max(0, self._power.findData(self.config.power_mode)))
        form.addRow("Performance:", self._power)
        self._think = QCheckBox("Think it through on hard questions (slower, more careful)")
        self._think.setToolTip("Steps, explanations and diagnosis: the speaker reasons first, then answers.\n"
                               "Adds a few seconds on a graphics card, much more on a processor —\n"
                               "never used in low-power mode.")
        self._think.setChecked(getattr(self.config, "think_hard", False))
        form.addRow(self._think)
        self._ai_tools = QCheckBox("Let it use the app's tools itself (map, sky, journal, people, notes…)")
        self._ai_tools.setToolTip("It looks things up when a question needs them — how far to a place, sunset,\n"
                                  "your journal, a person's card — and saves things only when you ask\n"
                                  "(each with Undo). Never in an emergency or on low power.")
        self._ai_tools.setChecked(getattr(self.config, "ai_tools", True))
        form.addRow(self._ai_tools)
        # The sandboxed code interpreter — off until ticked, then only when asked
        from core import sandbox
        self._sandbox = QCheckBox("Allow Prometheus to write and test code (sandboxed)")
        tip = ("Only when you ask: the </> button by the message box, or words like\n"
               "\"calculate\", \"simulate\", \"write a script\" or a .csv file.\n"
               "You see the code and press Run first. Runs in: ")
        self._sandbox.setToolTip(tip + "…")
        # Asking Docker can take seconds (installed but not running): on a thread
        self._sandbox_probe = _Probe(sandbox.what_it_runs_in,
                                     lambda words, box=self._sandbox: box.setToolTip(tip + words))
        self._sandbox.setChecked(getattr(self.config, "sandbox_enabled", False))
        form.addRow(self._sandbox)
        self._sandbox_auto = QCheckBox("Run its code without asking (the code still shows first)")
        self._sandbox_auto.setChecked(getattr(self.config, "sandbox_auto_run", False))
        self._sandbox_auto.setEnabled(self._sandbox.isChecked())
        self._sandbox.toggled.connect(self._sandbox_auto.setEnabled)
        form.addRow(self._sandbox_auto)
        from core import code_styles
        self._code_style = QComboBox()
        for key, style in code_styles.STYLES.items():
            self._code_style.addItem(style.label, key)
        self._code_style.setToolTip("Or ask in the message for one answer: \"do it functional style\",\n"
                                    "\"use OOP\", \"make it pythonic\", \"safety-critical\", \"explain every step\"")
        i = self._code_style.findData(getattr(self.config, "code_style", "procedural"))
        self._code_style.setCurrentIndex(max(0, i))
        form.addRow("Code it writes:", self._code_style)
        # Battery saver: two levels, only while on battery
        self._battery_saver = QCheckBox("Battery saver (only while on battery)")
        self._battery_saver.setChecked(getattr(self.config, "battery_saver", True))
        form.addRow(self._battery_saver)
        self._battery_low = QSpinBox()
        self._battery_low.setRange(5, 90)
        self._battery_low.setSuffix(" %")
        self._battery_low.setValue(getattr(self.config, "battery_low_at", 30))
        form.addRow("Low-power mode at or under:", self._battery_low)
        self._battery_off = QSpinBox()
        self._battery_off.setRange(0, 80)
        self._battery_off.setSuffix(" %")
        self._battery_off.setValue(getattr(self.config, "battery_ai_off_at", 10))
        self._battery_off.setToolTip("The AI's model is unloaded; guides, the map and the tools still work.")
        form.addRow("AI off at or under:", self._battery_off)
        for box in (self._battery_low, self._battery_off):        # (not "w": that's this tab's widget)
            box.setEnabled(self._battery_saver.isChecked())
            self._battery_saver.toggled.connect(box.setEnabled)
        found = getattr(self.config, "hardware_summary", "")
        why = getattr(self.config, "power_reason", "")
        now = "low power" if getattr(self.config, "low_power_active", False) else "full"
        detected = QLabel((f"This computer: {found}.\n" if found else
                           "This computer: checked once the models have loaded.\n") +
                          f"Now using: {now}" + (f" — {why}." if why else "."))
        detected.setObjectName("noteLabel")
        detected.setWordWrap(True)
        form.addRow(detected)

        row = QHBoxLayout()
        refresh = QPushButton("Check Ollama")
        refresh.clicked.connect(self._refresh_models)
        self._ollama_status = QLabel("")
        self._ollama_status.setObjectName("infoLabel")
        self._ollama_status.setWordWrap(True)
        row.addWidget(refresh)
        row.addWidget(self._ollama_status, 1)
        form.addRow(row)

        self._max_tokens = QSpinBox()
        self._max_tokens.setMinimum(50)
        self._max_tokens.setMaximum(2000)
        self._max_tokens.setValue(self.config.max_tokens)
        form.addRow("Max response length:", self._max_tokens)

        self._rag_results = QSpinBox()
        self._rag_results.setMinimum(1)
        self._rag_results.setMaximum(10)
        self._rag_results.setValue(self.config.rag_results)
        form.addRow("Library passages used:", self._rag_results)

        from core.ai import ollama_local
        if ollama_local.has_local_models():
            where = ("Models are kept in prometheus\\models. To add one:\n"
                     "    python -m core.ai.ollama_local --pull <model name>\n"
                     "then press Check Ollama.")
        else:
            where = ("The lists show the models installed in Ollama. To keep them in\n"
                     "the prometheus folder instead:  python -m core.ai.ollama_local --move")
        note = QLabel(where + "\nSuggested: speaker qwen3:1.7b, librarian LFM2.5 1.2B.")
        note.setObjectName("noteLabel")
        form.addRow(note)

        self._llm_probe = LLMEngine(self.config)
        self._refresh_models()
        return w

    def _refresh_models(self):
        """
        Ask Ollama which models are installed — on a background thread, so the
        window opens straight away and never freezes while Ollama answers.

        Step 1: show the current choices immediately (marked "checking…")
        Step 2: probe the typed address in the background
        Step 3: fill both lists with what's installed
        """
        from core.app.config import Config as _C
        from PySide6.QtCore import QThread, Signal

        current = (self._fast_model.currentData() or self.config.speaker_model,
                   self._companion_model.currentData() or self.config.librarian_model)

        # Step 1
        self._ollama_status.setText("Checking Ollama…")
        if self._fast_model.count() == 0:
            self._fill_model_boxes([], current)

        # Step 2
        probe = self._llm_probe
        saved = {k: v for k, v in self.config.__dict__.items() if k in _C.__dataclass_fields__}
        probe.config = _C(**{**saved,
                             "ollama_url": self._ollama_url.text().strip() or self.config.ollama_url})

        class _Probe(QThread):
            done = Signal(dict)
            def run(inner):
                ok = probe.is_available()
                inner.done.emit({"ok": ok, "error": getattr(probe, "last_error", ""),
                                 "installed": probe.list_models() if ok else []})

        if getattr(self, "_probe_thread", None) and self._probe_thread.isRunning():
            return
        self._probe_thread = _Probe(self)
        self._probe_thread.done.connect(lambda r, cur=current: self._on_models(r, cur))
        self._probe_thread.start()

    def _on_models(self, result: dict, current):
        # Step 3
        installed = result["installed"]
        if result["ok"]:
            self._ollama_status.setText(
                f"Connected — {len(installed)} model(s) installed." if installed
                else "Connected, but no models yet. Run: python -m core.ai.ollama_local --pull <model name>"
            )
        else:
            self._ollama_status.setText(
                f"Can't reach Ollama ({result['error']}). Open the Ollama app, "
                f"or run: ollama serve"
            )
        # Keep whatever was picked while the check ran
        current = (self._fast_model.currentData() or current[0],
                   self._companion_model.currentData() or current[1])
        self._fill_model_boxes(installed, current)

    def _fill_model_boxes(self, installed, current):
        """Each item's data is the exact Ollama name. A saved model that isn't
        installed stays visible (marked) so you can see what's set."""
        from core.ai.llm import LLMEngine as _L
        checking = not installed and self._ollama_status.text().startswith("Checking")
        for box, value in ((self._fast_model, current[0]), (self._companion_model, current[1])):
            box.blockSignals(True)
            box.clear()
            for m in installed:
                box.addItem(m, m)
            match = next((m for m in installed if _L._has_model([m], value)), None)
            if match:
                box.setCurrentIndex(box.findData(match))
            elif value:
                note = "checking…" if checking else "not installed"
                box.addItem(f"{value}  ({note})", value)
                box.setCurrentIndex(box.count() - 1)
            box.setEnabled(box.count() > 0)
            box.blockSignals(False)
        # Apps: the speaker unless another model is chosen
        want = getattr(self.config, "app_model", "") if not hasattr(self, "_app_model_set") else \
            (self._app_model.currentData() or "")
        self._app_model_set = True
        self._app_model.blockSignals(True)
        self._app_model.clear()
        self._app_model.addItem("The speaker", "")
        for m in installed:
            self._app_model.addItem(m, m)
        if want:
            match = next((m for m in installed if _L._has_model([m], want)), None)
            if match:
                self._app_model.setCurrentIndex(self._app_model.findData(match))
            else:
                self._app_model.addItem(f"{want}  ({'checking…' if checking else 'not installed'})", want)
                self._app_model.setCurrentIndex(self._app_model.count() - 1)
        self._app_model.blockSignals(False)

    def _refresh_speakers(self):
        """The speaker list read again; the chosen one stays chosen if it's still there."""
        import os as _os
        from core.voice.tts import refresh_devices
        chosen = self._tts_output.currentData() or ""
        names = refresh_devices()
        self._tts_output.blockSignals(True)
        self._tts_output.clear()
        self._tts_output.addItem("Windows default" if _os.name == "nt" else "System default", "")
        for name in names:
            self._tts_output.addItem(name, name)
        if chosen and self._tts_output.findData(chosen) < 0:
            self._tts_output.addItem(f"{chosen} (not connected)", chosen)
        self._tts_output.setCurrentIndex(max(0, self._tts_output.findData(chosen)))
        self._tts_output.blockSignals(False)
        self._voice_said.setText(f"Found {len(names)} speaker{'s' if len(names) != 1 else ''}"
                                 + (": " + ", ".join(names[:4]) if names else
                                    " — none listed; the system default is used."))
        self._voice_said.show()

    def _test_voice(self):
        """A sentence in the chosen voice, through the chosen speakers (what's typed here, not yet saved)."""
        tts = getattr(self, "tts", None)
        if tts is None or not getattr(tts, "available", True):
            self._voice_said.setText("The voice isn't set up on this computer (Settings › Updates › This copy › Voice).")
            self._voice_said.show()
            return
        # (speech is made and played on its own threads: the choice must stay set —
        # the Settings page saves it anyway as soon as it's picked)
        self.config.tts_output = self._tts_output.currentData() or ""
        tts.begin_reply()
        tts.on_token("Testing. This is how I sound through these speakers.")
        tts.flush()
        self._voice_said.setText("Playing a test sentence… Heard nothing? Pick the speakers above, or press "
                                 "the refresh button after plugging them in.")
        self._voice_said.show()

    def _build_voice_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(12)

        self._voice_enabled = QCheckBox("Enable text-to-speech")
        self._voice_enabled.setChecked(self.config.voice_enabled)
        form.addRow(self._voice_enabled)

        # Which speakers replies are spoken through (a PC with virtual sound
        # devices can have a default that plays nowhere)
        import os as _os
        from core.voice.tts import output_devices
        self._tts_output = QComboBox()
        self._tts_output.addItem("Windows default" if _os.name == "nt" else "System default", "")
        for name in output_devices():
            self._tts_output.addItem(name, name)
        chosen = getattr(self.config, "tts_output", "") or ""
        if chosen and self._tts_output.findData(chosen) < 0:
            self._tts_output.addItem(f"{chosen} (not connected)", chosen)
        self._tts_output.setCurrentIndex(max(0, self._tts_output.findData(chosen)))
        # Refresh: speakers plugged in since Prometheus started; Test: hear it now
        out_row = QHBoxLayout()
        out_row.setSpacing(theme.GAP)
        out_row.addWidget(self._tts_output, 1)
        refresh = QPushButton()
        refresh.setObjectName("smallBtn")
        icons.put(refresh, "refresh-cw", tip="Look for speakers again (plugged in since it started)")
        theme.fix_square(refresh, "row")
        refresh.clicked.connect(self._refresh_speakers)
        out_row.addWidget(refresh)
        test = QPushButton("Test")
        icons.put(test, "volume-2")
        theme.fix_height(test, "row")
        test.clicked.connect(self._test_voice)
        out_row.addWidget(test)
        form.addRow("Play through:", out_row)
        self._voice_said = QLabel("")
        self._voice_said.setObjectName("hint")
        self._voice_said.setWordWrap(True)
        self._voice_said.hide()
        form.addRow("", self._voice_said)
        # Less robotic (core/voice/polish.py) — the voices themselves stay as they are
        from core.voice import polish as _polish
        self._tts_sound = QComboBox()
        for key, words in _polish.SOUNDS.items():
            self._tts_sound.addItem(words, key)
        self._tts_sound.setToolTip("Studio: rumble and hiss cut, a gentle EQ, even loudness within each\n"
                                   "sentence and softer \"s\" sounds — the voice itself is unchanged.")
        self._tts_sound.setCurrentIndex(max(0, self._tts_sound.findData(getattr(self.config, "tts_sound", "studio"))))
        form.addRow("Voice sound:", self._tts_sound)
        self._tts_expression = QComboBox()
        self._tts_expression.addItem("The voice's own (clearest)", "steady")
        self._tts_expression.addItem("Livelier (can blur some words)", "livelier")
        self._tts_expression.setCurrentIndex(max(0, self._tts_expression.findData(
            getattr(self.config, "tts_expression", "steady"))))
        form.addRow("Expression:", self._tts_expression)
        self._tts_delivery = QCheckBox("Characters speak their own way (pace, pauses, how even)")
        self._tts_delivery.setToolTip("Cave Johnson fast with barely a breath, Optimus Prime slow with weight,\n"
                                      "Data and the PDA level and even… Your speed setting still applies on top.")
        self._tts_delivery.setChecked(getattr(self.config, "tts_character_delivery", True))
        form.addRow(self._tts_delivery)

        self._stt_enabled = QCheckBox("Enable voice input (microphone)")
        self._stt_enabled.setChecked(self.config.stt_enabled)
        form.addRow(self._stt_enabled)
        name = (getattr(self.config, "assistant_name", "") or "Prometheus").strip()
        self._wake = QCheckBox(f"Listen for its name, \u201c{name}\u201d (hands-free)")
        self._wake.setToolTip(f"Say \"{name}, how do I…\" — or just \"{name}\", then your question.\n"
                              f"\"{name}, stop\" cuts the voice. Uses the microphone and some of the\n"
                              "processor all the time it's on. The name follows Settings › Assistant.")
        self._wake.setChecked(getattr(self.config, "wake_listen", False))
        form.addRow(self._wake)

        self._stt_model = QComboBox()
        self._stt_model.addItems(["tiny", "base", "small", "medium"])
        self._stt_model.setCurrentText(self.config.stt_model)
        form.addRow("Whisper model:", self._stt_model)

        # Voice input set up from here — no command to type (owner, 2026-12-11)
        in_row = QHBoxLayout()
        in_row.setSpacing(theme.GAP)
        self._voice_in_state = QLabel("")
        self._voice_in_state.setWordWrap(True)
        in_row.addWidget(self._voice_in_state, 1)
        self._voice_in_btn = QPushButton("Set up voice input")
        icons.put(self._voice_in_btn, "mic", tip="Installs the speech recogniser and its model "
                                                 "(about 75 MB for tiny — needs internet once)")
        theme.fix_height(self._voice_in_btn, "row")
        self._voice_in_btn.clicked.connect(self._setup_voice_input)
        in_row.addWidget(self._voice_in_btn)
        form.addRow("Voice input:", in_row)
        self._voice_in_said = QLabel("")
        self._voice_in_said.setObjectName("infoLabel")
        self._voice_in_said.setWordWrap(True)
        self._voice_in_said.hide()
        form.addRow("", self._voice_in_said)
        self._voice_runner = None

        # Status note
        from core.voice.voice_manager import VoiceManager
        status = VoiceManager().status_summary()
        note = QLabel(
            f"{status}\n\n"
            "Add voices by placing each character in its own\n"
            "subfolder under voices/ containing the .onnx model."
        )
        note.setObjectName("noteLabel")
        form.addRow(note)
        self._voice_note = note
        # No Piper: the whole voice setup (Piper, voices, then a test) from a button too
        vm = VoiceManager()
        if not vm.piper_available():
            self._voice_out_btn = QPushButton("Set up spoken replies")
            icons.put(self._voice_out_btn, "volume-2", tip="Fetches Piper (the voice program) and checks "
                                                            "the voices — needs internet once")
            theme.fix_height(self._voice_out_btn, "row")
            self._voice_out_btn.clicked.connect(lambda: self._setup_voice_input(whole=True))
            form.addRow("", self._voice_out_btn)
        self._show_voice_input_state()

        return w

    def _show_voice_input_state(self):
        """Ready / not set up yet, from the speech recogniser itself when the window gave it."""
        stt = getattr(self, "stt", None)
        if stt is not None and getattr(stt, "available", False):
            words, ready = "Ready — the mic button by the message box listens.", True
        else:
            import importlib.util
            from core.app.paths import PROJECT_DIR
            size = self._stt_model.currentText() or "tiny"
            has_pkg = importlib.util.find_spec("faster_whisper") is not None
            has_model = (PROJECT_DIR / "models" / "whisper" / size / "model.bin").is_file()
            ready = has_pkg and has_model
            words = ("Set up — starts working once it has loaded." if ready else
                     "Not set up yet." if not has_pkg else f"The \u201c{size}\u201d model isn't downloaded yet.")
        self._voice_in_state.setText(words)
        busy = self._voice_runner is not None and self._voice_runner.running()
        self._voice_in_btn.setText("Stop" if busy else ("Set up again" if ready else "Set up voice input"))
        out = getattr(self, "_voice_out_btn", None)
        if out is not None:
            out.setText("Stop" if busy else "Set up spoken replies")

    def _setup_voice_input(self, whole: bool = False):
        """Runs tools/setup_voice.py --input (whole: all of it, Piper too) as its own
        process; its last line shows here."""
        from ui.panels.import_bar import IngestRunner
        if self._voice_runner is not None and self._voice_runner.running():
            self._voice_runner.stop()
            return
        self.config.stt_model = self._stt_model.currentText()     # the size chosen above
        self.config.save()
        runner = IngestRunner(self._voice_in_btn)
        runner.line.connect(self._voice_setup_line)
        runner.done.connect(self._voice_setup_done)
        self._voice_runner = runner
        self._voice_in_said.setText("Starting…")
        self._voice_in_said.show()
        runner.start([] if whole else ["--input"], script="tools/setup_voice.py")
        self._show_voice_input_state()

    def _voice_setup_line(self, line: str):
        self._voice_in_said.setText(line.replace("[OK] ", "").replace("[..] ", "").replace("[X]  ", "")
                                    .replace("[!]  ", "").replace(" (see above)", ""))

    def _voice_setup_done(self, ok: bool, code: int):
        """Finished (or not): load whatever got set up — the window then says what works."""
        self._voice_runner = None
        last = self._voice_in_said.text()
        if code == -1:
            self._voice_in_said.setText("Couldn't start Python to set it up.")
        else:
            self._voice_in_said.setText("Done — loading it now…" if ok else
                                        f"It didn't finish: {last}" if last and last != "Starting…"
                                        else "It didn't finish (no internet?).")
            ready = getattr(self, "voice_input_ready", None)
            if ready is not None:
                ready.emit()
            tts = getattr(self, "tts", None)
            if tts is not None and hasattr(tts, "refresh"):
                tts.refresh()                    # Piper fetched: spoken replies without a restart
            from core.voice.voice_manager import VoiceManager
            vm = VoiceManager()
            self._voice_note.setText(vm.status_summary() + "\n\n" + self._voice_note.text().split("\n\n", 1)[-1])
            out = getattr(self, "_voice_out_btn", None)
            if out is not None and vm.piper_available():
                out.hide()
        self._show_voice_input_state()

    def _build_appearance_tab(self) -> QWidget:
        """Dark or light, and how big the text is."""
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(12)
        self._theme = QComboBox()
        self._theme.addItem("Match this device (dark or light)", "auto")
        for value, info in theme.THEME_INFO.items():
            self._theme.addItem(info["label"], value)
        chosen = getattr(self.config, "theme", "auto")
        self._theme.setCurrentIndex(max(0, self._theme.findData(theme.REPLACED.get(chosen, chosen))))
        form.addRow("Theme:", self._theme)
        self._text_scale = QComboBox()
        for label, value in (("Normal", 100), ("Larger", 115), ("Largest", 130)):
            self._text_scale.addItem(label, value)
        self._text_scale.setCurrentIndex(max(0, self._text_scale.findData(getattr(self.config, "text_scale", 100))))
        form.addRow("Text size:", self._text_scale)
        # Scan lines: over any theme, on by default
        self._scanlines = QCheckBox("Scan lines (like an old screen)")
        self._scanlines.setChecked(getattr(self.config, "scanlines", True))
        form.addRow(self._scanlines)
        # (The map's wireframe switch is on the Map screen itself.)
        return w

    def _build_hub_tab(self) -> QWidget:
        """
        This computer as the Hub: a phone asks it (the same answers, the same chats — they
        show up here too) and the two can text with the AI off. Same WiFi, or over the
        internet through Tailscale.
        Step 1: the switches  Step 2: the port and the token  Step 3: the QR code the phone
        scans (every address, the port and the token), and the same in words
        """
        from PySide6.QtWidgets import QSpinBox
        from core.hub import net
        w = QWidget()
        form = QFormLayout(w)
        form.setSpacing(12)
        self._hub_on = QCheckBox("Let a phone use this computer (be the Hub)")
        self._hub_on.setChecked(bool(getattr(self.config, "hub_on", False)))
        form.addRow(self._hub_on)
        self._hub_ai = QCheckBox("Answer the phone's questions with the AI (off: walkie-talkie only)")
        self._hub_ai.setChecked(bool(getattr(self.config, "hub_ai", True)))
        form.addRow(self._hub_ai)
        self._hub_port = QSpinBox()
        self._hub_port.setRange(1024, 65535)
        self._hub_port.setValue(int(getattr(self.config, "hub_port", 8080) or 8080))
        form.addRow("Port:", self._hub_port)
        from core.hub import spinners
        self._spinner = QComboBox()
        for key, words in spinners.NAMES.items():
            self._spinner.addItem(words, key)
        self._spinner.setCurrentIndex(max(0, self._spinner.findData(getattr(self.config, "walkie_spinner", "loop"))))
        form.addRow("Typing spinner:", self._spinner)
        row = QHBoxLayout()
        self._hub_token = QLineEdit(getattr(self.config, "hub_token", "") or "")
        self._hub_token.setPlaceholderText("Made when the Hub first starts")
        row.addWidget(self._hub_token, 1)
        again = QPushButton("New token")
        again.setObjectName("quietBtn")
        icons.put(again, "refresh-cw", tip="A new token — the phone needs the new one too")
        again.clicked.connect(self._new_hub_token)
        row.addWidget(again)
        form.addRow("Token:", row)
        # The code the phone scans: every address, the port and the token in one go
        from ui.qr_view import QrView
        code_row = QHBoxLayout()
        code_row.setSpacing(16)
        code_col = QVBoxLayout()
        code_col.setSpacing(8)
        self._hub_code = QrView(280)                 # bigger reads better through a phone camera
        code_col.addWidget(self._hub_code)
        # the same as words, to send to the phone in any app (then Paste the Hub link there)
        self._hub_copy = QPushButton("Copy the Hub link")
        icons.put(self._hub_copy, "copy", tip="The code's text — send it to yourself, then Paste the Hub link on the phone")
        theme.fix_height(self._hub_copy, "row")
        self._hub_copy.clicked.connect(self._copy_hub_link)
        code_col.addWidget(self._hub_copy)
        code_col.addStretch()
        code_row.addLayout(code_col)
        self._hub_where = QLabel()
        self._hub_where.setObjectName("infoValue")
        self._hub_where.setWordWrap(True)
        self._hub_where.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._hub_where.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        code_row.addWidget(self._hub_where, 1)
        form.addRow(code_row)
        self.hub_status = QLabel("")                 # set by the window: running, or why not
        self.hub_status.setObjectName("infoLabel")
        self.hub_status.setWordWrap(True)
        form.addRow(self.hub_status)
        # Windows: a network it calls Public may keep the phone out (checked on a thread)
        self._hub_public = QFrame()
        self._hub_public.setObjectName("checkNote")
        public_row = QHBoxLayout(self._hub_public)
        public_row.setContentsMargins(12, 8, 8, 8)
        self._hub_public_words = QLabel("")
        self._hub_public_words.setWordWrap(True)
        public_row.addWidget(self._hub_public_words, 1)
        self._hub_private_btn = QPushButton("Make it Private")
        icons.put(self._hub_private_btn, "shield", tip="Windows asks first; then the phone can reach the Hub")
        theme.fix_height(self._hub_private_btn, "row")
        self._hub_private_btn.clicked.connect(self._make_network_private)
        public_row.addWidget(self._hub_private_btn, 0, Qt.AlignTop)
        self._hub_public.hide()
        form.addRow(self._hub_public)
        self._check_public_network()
        note = QLabel("Anyone with the token (or a photo of the code) can ask this computer, so only show it "
                      "to people you trust; New token shuts out everyone who had the old one. Without a "
                      "screen (a Pi): python main.py --headless prints the code in the console.")
        note.setObjectName("noteLabel")
        note.setWordWrap(True)
        form.addRow(note)
        self._addresses = net.local_addresses()
        for box in (self._hub_port,):
            box.valueChanged.connect(lambda *_: self._show_hub_where())
        self._hub_token.textChanged.connect(lambda *_: self._show_hub_where())
        self._show_hub_where()
        return w

    def _copy_hub_link(self):
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setText(getattr(self, "_hub_link_text", ""))
        self._hub_copy.setText("Copied — send it to the phone")
        QTimer.singleShot(4000, lambda: self._hub_copy.setText("Copy the Hub link"))

    def _check_public_network(self):
        """Step 1: ask Windows which networks it calls Public (PowerShell, on a thread)."""
        from ui.threads import keep_alive
        keep_alive(getattr(self, "_public_job", None))
        self._public_job = _PublicCheck()
        self._public_job.found.connect(self._show_public_network)
        self._public_job.start()

    def _show_public_network(self, public: list):
        """Step 2: say so (a warning bar, plain words) with the one-click fix."""
        if not public:
            self._hub_public.hide()
            return
        self._public_alias = public[0]["alias"]
        name = public[0]["name"] or self._public_alias or "this network"
        self._hub_public_words.setText(
            f"Windows calls the network \u201c{name}\u201d Public. If Prometheus was only allowed through the "
            "firewall on Private networks, the phone can't reach the Hub on it (a phone's hotspot usually "
            "counts as Public). Make it Private — Windows asks first — or, by hand: the WiFi icon › this "
            "network's Properties › Private network.")
        self._hub_private_btn.setEnabled(bool(self._public_alias))
        self._hub_public.show()

    def _make_network_private(self):
        alias = getattr(self, "_public_alias", "")
        if not alias:
            return
        self._hub_private_btn.setEnabled(False)
        self._hub_public_words.setText("Waiting for Windows (it asks whether to allow the change)…")
        from ui.threads import keep_alive
        keep_alive(getattr(self, "_private_job", None))
        self._private_job = _MakePrivate(alias)
        self._private_job.done.connect(self._made_private)
        self._private_job.start()

    def _made_private(self, problem: str):
        if problem:
            self._hub_public_words.setText(f"Windows didn't change it: {problem}")
            self._hub_private_btn.setEnabled(True)
            return
        self._check_public_network()

    def _new_hub_token(self):
        from core.hub.server import new_token
        self._hub_token.setText(new_token())
        self._hub_token.editingFinished.emit()

    def _show_hub_where(self):
        """
        The QR code and the same in words. Step 1: which addresses (WiFi first, then
        Tailscale for over the internet) Step 2: the code — only once there's a token.
        """
        from core.hub import net
        port = self._hub_port.value()
        token = self._hub_token.text().strip()
        wifi = [a for a in self._addresses if net.kind(a) != "internet"]
        far = [a for a in self._addresses if net.kind(a) == "internet"]
        lines = ["Scan this with the Prometheus phone app (Settings › Scan the Hub's code). No luck with "
                 "the camera? Copy the Hub link, send it to yourself in any app, and Paste the Hub link "
                 "on the phone." if token else "Turn the Hub on (or press New token) to make its code."]
        lines.append("On this WiFi: " + (", ".join(wifi) if wifi else "this computer isn't on a network"))
        if far:
            lines.append("Over the internet (Tailscale): " + ", ".join(far))
        else:
            lines.append("Over the internet: install Tailscale (free) on this computer and the phone and "
                         "sign in to the same account on both — its address shows here and goes in the code.")
        if port != 8080:
            lines.append(f"Port: {port}")
        lines.append(f"Token: {token or '(made when the Hub starts)'}")
        self._hub_where.setText("\n".join(lines))
        name = getattr(self.config, "assistant_name", "") or "Prometheus"
        self._hub_link_text = net.hub_link(self._addresses, port, token, name) if token and self._addresses else ""
        self._hub_code.set_text(self._hub_link_text)
        self._hub_code.setVisible(bool(self._hub_link_text))
        self._hub_copy.setVisible(bool(self._hub_link_text))

    def _build_about_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setAlignment(Qt.AlignTop)

        about = QLabel(
            "<h2>Prometheus</h2>"
            "<p>A complete offline AI companion for survival, "
            "rebuilding and human connection.</p>"
            "<p><b>Fully offline. Completely unlimited. Forever free.</b></p>"
            "<p>No internet. No subscription. No servers.<br>"
            "No token limits. No rate limits. No data leaving your device.</p>"
            "<p>Built on:<br>"
            "• LFM2.5 1.2B Instruct by default, any Ollama model (Settings → Model)<br>"
            "• Piper TTS<br>"
            "• Faster-Whisper STT<br>"
            "• ChromaDB + sentence-transformers<br>"
            "• PySide6</p>"
            "<p><i>\"The sum of everything a human needs to know<br>"
            "to go from nothing to thriving civilization.\"</i></p>"
        )
        about.setWordWrap(True)
        about.setTextFormat(Qt.RichText)
        layout.addWidget(about)

        return w

    def _save(self):
        self._save_user_fields()
        self.config.obsidian_vault = self._vault_edit.text().strip()
        self.config.obsidian_use_notes = self._use_notes.isChecked()
        self._save_rest()

    def _save_user_fields(self):
        # Save user settings
        u = self.memory.data["user"]
        u["name"] = self._name_edit.text().strip() or None
        u["location_estimate"] = self._location_edit.text().strip() or None
        u["day_count"] = self._day_spin.value()

        # Lists: comma-separated, notes: ";"-separated. An empty box clears it.
        def items(text, sep=","):
            return [s.strip() for s in text.split(sep) if s.strip()]
        u["known_skills"]     = items(self._skills_edit.text())
        u["work"]             = self._work_edit.text().strip() or None
        u["mentioned_people"] = items(self._people_edit.text())
        u["likes"]            = items(self._likes_edit.text())
        u["dislikes"]         = items(self._dislikes_edit.text())
        u["notes"]            = items(self._notes_edit.text(), ";")
        self.config.notice_facts = self._notice.isChecked()
        self.config.journal_for_ai = self._journal_ai.isChecked()

    def _save_rest(self):

        # Save model settings
        speaker = (self._fast_model.currentData() or self.config.speaker_model).strip()
        self.config.speaker_model   = speaker
        self.config.librarian_model = (self._companion_model.currentData()
                                       or self.config.librarian_model).strip()
        self.config.app_model       = (self._app_model.currentData() or "").strip()
        self.config.two_models      = self._two_models.isChecked()
        self.config.power_mode      = self._power.currentData() or "auto"
        self.config.think_hard      = self._think.isChecked()
        self.config.ai_tools        = self._ai_tools.isChecked()
        self.config.sandbox_enabled = self._sandbox.isChecked()
        self.config.sandbox_auto_run = self._sandbox_auto.isChecked()
        self.config.code_style = self._code_style.currentData() or "procedural"
        self.config.battery_saver = self._battery_saver.isChecked()
        self.config.battery_low_at = self._battery_low.value()
        self.config.battery_ai_off_at = min(self._battery_off.value(), self._battery_low.value())
        self.config.theme           = self._theme.currentData() or "auto"
        self.config.text_scale      = self._text_scale.currentData() or 100
        self.config.scanlines       = self._scanlines.isChecked()
        if hasattr(self, "_hub_on"):
            self.config.hub_on    = self._hub_on.isChecked()
            self.config.hub_ai    = self._hub_ai.isChecked()
            self.config.hub_port  = self._hub_port.value()
            self.config.hub_token = self._hub_token.text().strip()
            self.config.walkie_spinner = self._spinner.currentData() or "loop"

        # Assistant
        # Assistant: every voice's profile, then switch to the chosen voice
        self._keep_profile()
        self.config.voice_profiles = self._profiles
        voice = self._current_voice()
        self.config.store_profile(voice, self._assistant_name.text().strip(),
                                  self._assistant_persona.toPlainText().strip())
        self.config.use_voice(voice or self.config.tts_voice)
        self.config.ollama_url      = self._ollama_url.text().strip() or "http://localhost:11434"
        self.config.max_tokens = self._max_tokens.value()
        self.config.rag_results = self._rag_results.value()

        # Save voice settings
        self.config.voice_enabled = self._voice_enabled.isChecked()
        self.config.tts_output    = self._tts_output.currentData() or ""
        self.config.tts_sound     = self._tts_sound.currentData() or "studio"
        self.config.tts_expression = self._tts_expression.currentData() or "steady"
        self.config.tts_character_delivery = self._tts_delivery.isChecked()
        self.config.stt_enabled   = self._stt_enabled.isChecked()
        self.config.wake_listen   = self._wake.isChecked()
        self.config.stt_model     = self._stt_model.currentText()

        self._saved()


class _Probe(QObject):
    """Runs a slow check on a thread and hands its words back on the UI thread."""
    done = Signal(str)

    def __init__(self, fn, then):
        super().__init__()

        def safely(words):
            try:
                then(words)
            except RuntimeError:                      # the field was closed meanwhile
                pass
        self.done.connect(safely)
        import threading

        def work():
            try:
                words = fn()
            except Exception:
                return
            try:
                self.done.emit(words)
            except RuntimeError:                      # Settings closed meanwhile
                pass
        threading.Thread(target=work, daemon=True, name="settings-probe").start()


class FileReader(QThread):
    """core/you/about_file.proposals off the UI thread (the small model may read the file)."""
    read = Signal(object)

    def __init__(self, text: str, llm=None):
        super().__init__()
        self.text, self.llm = text, llm

    def run(self):
        from core.you import about_file
        complete = None
        if self.llm is not None:
            cfg = self.llm.config
            model = cfg.librarian_model if getattr(cfg, "two_models", True) else cfg.speaker_model
            complete = lambda s, p: self.llm.complete(s, p, model=model, temperature=0.0, max_tokens=300,
                                                      timeout=90)
        try:
            self.read.emit(about_file.proposals(self.text, complete))
        except Exception:
            self.read.emit([])


class ChooseFacts(QDialog):
    """What a file says about you, each with a tick (all ticked); Fill in saves the ticked ones."""

    def __init__(self, name: str, found, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"From {name}")
        self._found = found
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(6)
        head = QLabel(f"{name} says this about you. Untick anything that's wrong:")
        head.setWordWrap(True)
        lay.addWidget(head)
        self._ticks = []
        for p in found:
            t = QCheckBox(p.words())
            t.setChecked(True)
            if p.how == "model":
                t.setToolTip("Read by the small model from your sentences — check it")
            self._ticks.append(t)
            lay.addWidget(t)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        ok = QPushButton("Fill in")
        ok.setObjectName("primaryBtn")
        ok.setDefault(True)
        for b in (cancel, ok):
            theme.fix_height(b, "action")
            row.addWidget(b)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        lay.addLayout(row)

    def chosen(self):
        return [p for p, t in zip(self._found, self._ticks) if t.isChecked()]


class SettingsDialog(SettingsForms, QDialog):
    def __init__(self, config: Config, memory: Memory, parent=None, obsidian_sync=None):
        super().__init__(parent)
        self.config = config
        self.memory = memory
        self._obsidian_sync = obsidian_sync     # MainWindow._obsidian_sync

        self.setWindowTitle("Prometheus — Settings")
        from core.app.platform_info import PHONE_LAYOUT
        self.setMinimumWidth(360 if PHONE_LAYOUT else 880)     # every tab fits, typewriter letters too
        self.setMinimumHeight(400)

        layout = QVBoxLayout(self)

        tabs = QTabWidget()

        for build, name, icon in self.SECTIONS:
            page = QScrollArea()                  # a long tab scrolls inside, the buttons stay put
            page.setWidgetResizable(True)
            page.setFrameShape(QScrollArea.NoFrame)
            page.setWidget(getattr(self, build)())
            tabs.addTab(page, icons.icon(icon), name)
        size = theme.icon_px("button")
        tabs.setIconSize(QSize(size, size))

        layout.addWidget(tabs)

        btns = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("quietBtn")
        theme.fix_height(cancel, "action")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("primaryBtn")
        theme.fix_height(save, "action")
        save.setDefault(True)                     # Enter saves, Esc cancels
        save.clicked.connect(self._save)
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(save)
        layout.addLayout(btns)
        theme.fit_controls(self)

    def _saved(self):
        self.accept()


class SettingsPage(SettingsForms, QWidget):
    """
    Settings as a page: one section at a time (the window's left bar picks
    it), each with its heading and "Changes are kept as you make them".
    Step 1: every section's form built once (fresh each time the page opens,
            so it shows what memory holds now)
    Step 2: any field changing starts a short wait; then everything is saved
            and `changed` is sent
    Extra sections (Map data, Developer, Reset) come from the window.
    """
    changed = Signal()
    voice_input_ready = Signal()            # Set up voice input finished: the window loads it

    def __init__(self, config: Config, memory: Memory, obsidian_sync=None, parent=None):
        super().__init__(parent)
        self.config = config
        self.memory = memory
        self._obsidian_sync = obsidian_sync
        self._sections = {}                 # key → index in the stack
        self._names = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(400)
        self._later.timeout.connect(self._save)
        self._building = True
        for build, words, icon in self.SECTIONS:
            if build == "_build_about_tab":
                continue                    # added last, after the window's own sections
            form = getattr(self, build)()
            self.add_section(build, words, icon, form)
            self._watch(form)
        self._building = False
        theme.fit_controls(self)

    def sections(self):
        return [(key, self._names[key][0], self._names[key][1]) for key in self._names]

    # The intro line under each section's name (ui/page_frame rule 1)
    INTROS = {
        "_build_user_tab": "What Prometheus knows about you — it uses this when it answers.",
        "_build_assistant_tab": "Its voice, name and personality. Each voice keeps its own name and personality.",
        "_build_model_tab": "Which AI models answer, how hard they think, and what they're allowed to do.",
        "_build_voice_tab": "Reading replies aloud and listening to you.",
        "_build_appearance_tab": "Theme, text size and scan lines — it changes straight away.",
        "_build_obsidian_tab": "Keep a Prometheus folder in your Obsidian vault, and use your own notes as a source.",
        "_build_hub_tab": "Let a phone ask this computer — on the same WiFi, or over the internet with Tailscale — and text between the two.",
        "developer": "What happened behind each answer, the patterns it saw, and the checks.",
        "reset": "These can't be undone. A backup is saved first.",
        "updates": "Get the newest version, and see what this copy has and what it's missing.",
        "_build_about_tab": "",
    }

    def add_section(self, key: str, words: str, icon: str, widget: QWidget, note: bool = None):
        """A section: the shared page header (ui/page_frame), the widget, scrolling inside."""
        from ui import page_frame
        page = QWidget()
        v = page_frame.body_layout(page)
        intro = self.INTROS.get(key, "")
        if note if note is not None else key.startswith("_build_") and key != "_build_about_tab":
            intro = (intro + " " if intro else "") + "Changes are kept as you make them."
        v.addWidget(page_frame.PageHeader(words, icon, intro))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        widget.setMaximumWidth(page_frame.READ_WIDTH)
        scroll.setWidget(widget)
        v.addWidget(scroll, 1)
        self._sections[key] = self.stack.addWidget(page)
        self._names[key] = (words, icon)

    def add_about(self):
        self.add_section("_build_about_tab", "About", "info", self._build_about_tab(), note=False)

    def show_section(self, key: str):
        if key in self._sections:
            self.stack.setCurrentIndex(self._sections[key])

    def _watch(self, form: QWidget):
        """Step 2: whatever kind of field it is, a change means save soon."""
        soon = lambda *_: None if self._building else self._later.start()
        for w in form.findChildren(QLineEdit):
            w.editingFinished.connect(soon)
        for w in form.findChildren(QPlainTextEdit):
            w.textChanged.connect(soon)
        for w in form.findChildren(QComboBox):
            w.currentIndexChanged.connect(soon)
        for w in form.findChildren(QCheckBox):
            w.toggled.connect(soon)
        for w in form.findChildren(QSpinBox):
            w.valueChanged.connect(soon)

    def refresh(self):
        """The page opened again: show what memory holds now (a chat or a
        Review may have changed it) — without counting that as a change."""
        self._building = True
        try:
            self._refresh_user_fields()
            self._show_voice_input_state()
        finally:
            self._building = False

    def flush(self):
        """Leaving the page: anything still waiting is saved now."""
        if self._later.isActive():
            self._later.stop()
            self._save()

    def _saved(self):
        self.changed.emit()


class _PublicCheck(QThread):
    """core.hub.net.public_networks() off the UI thread (PowerShell takes a second or two)."""
    found = Signal(list)

    def run(self):
        from core.hub import net
        try:
            self.found.emit(net.public_networks())
        except Exception:
            self.found.emit([])


class _MakePrivate(QThread):
    """core.hub.net.make_private(alias): Windows' own "allow changes?" box, then the change."""
    done = Signal(str)

    def __init__(self, alias: str):
        super().__init__()
        self.alias = alias

    def run(self):
        from core.hub import net
        self.done.emit(net.make_private(self.alias))
