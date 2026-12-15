"""
Main window for Prometheus.
PySide6 UI - clean, readable, functional.
"""

import os
import sys
from datetime import datetime, date
from typing import Optional

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QStatusBar, QLabel, QPushButton,
    QScrollArea, QFrame, QSizePolicy, QDialog,
    QLineEdit, QComboBox, QMessageBox
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize, QObject
from PySide6.QtGui import QFont, QKeySequence, QShortcut

from core.app.config import Config
from core.you.memory import Memory
from core.you.tabs import TabManager, Tab
from core.library.rag import KnowledgeBase
from core.ai.llm import LLMEngine
from core.voice.tts import TTSEngine
from ui.threads import keep_alive
from core.voice.stt import STTEngine
from core.ai.context_manager import ContextManager

from ui.chat.chat_view import ChatView
from ui.chat.input_bar import InputBar
from ui.panels.sidebar import Sidebar
from ui.workers import LLMWorker, InitWorker, TrainingWorker
from ui.dialogs.assessment import AssessmentWidget
from ui.dialogs.skill_tree import SkillTreeWidget
from ui.panels.quick_access import QuickAccessWidget
from core.you.backup import BackupManager
from ui.dialogs.doc_context import DocumentContextWidget
from core.app.map_engine import MapEngine
from ui.dialogs.map_view import MapWidget
from core.app.p2p import P2PEngine
from ui.panels.messages_view import MessagesWidget
from core.you.tabs import suggest_redirect
from core.answers.tracer import tracer
from ui.dialogs.dev_panel import DevPanel
from core.answers.pipeline import QueryPipeline
from core.app.platform_info import PHONE_LAYOUT
from ui.layout_helpers import size_dialog
from core.training import TrainingGraph, DerivationEngine, TrainingSession


class MainWindow(QMainWindow):
    # The sandbox card's Run (owner's spec): code → SandboxWorker
    run_sandboxed_code = Signal(str)

    def __init__(self, config: Config):
        super().__init__()
        self.config = config

        # Core systems
        self.memory = Memory()
        self.tab_manager = TabManager()
        # Obsidian: take any edits made to Me.md while the app was closed
        from core.library import obsidian
        obsidian.set_vault(config.obsidian_vault, config.obsidian_use_notes)
        try:
            obsidian.read_back_only(self.memory)
        except Exception:
            pass
        self.knowledge = KnowledgeBase()
        self.llm = LLMEngine(config)
        self.tts = TTSEngine(config)
        self.stt = STTEngine(config)
        self.context_mgr   = ContextManager(self.llm)
        self.backup        = BackupManager()
        self.map_engine    = MapEngine()
        # Decision layers (router, gates, bounds) — shared with Android
        self.pipeline      = QueryPipeline(self.memory, self.knowledge, self.llm, self.map_engine)
        self.p2p           = P2PEngine(self.memory)
        from core.app.features import P2P_ENABLED
        if P2P_ENABLED:          # off until ready — nothing listens on the network
            self.p2p.start()

        # Training Path (v22) — first-principles derivation for deductive tabs
        self.training_graph   = TrainingGraph()
        self.training_engine  = DerivationEngine(self.training_graph, self.knowledge, self.llm)
        self.training_session = TrainingSession(self.training_graph)

        # Verify memory files on startup — restore from backup if broken
        ok, broken = self.backup.verify_primary_files()
        if not ok:
            self.backup.restore_latest()

        # State
        self._generating = False
        self._llm_worker: Optional[LLMWorker] = None
        self._training_worker: Optional[TrainingWorker] = None
        self._generation_id = 0   # bumped on every query and on force-stop

        self._setup_ui()
        self._apply_assistant_name()
        self._on_review_changed()           # "Review (n)" if anything is waiting
        self._setup_shortcuts()
        self._check_ollama()
        self._start_background_init()
        self._start_updates()
        # Phone and Hub (core/hub): a phone on the WiFi may use this computer
        self._hub = None
        self._hub_live = None                 # (section, chat id) the window is showing live
        QTimer.singleShot(0, self._apply_hub)
        # A new copy (the small download): the setup screen first (ui/panels/setup_page.py)
        QTimer.singleShot(0, self._maybe_setup)

        # First launch: no popup. Each empty tab shows a welcome panel
        # (Survival offers the situation check). The cursor starts in the
        # message box so you can just type.
        QTimer.singleShot(0, self.input_bar.focus_input)

    def _generate_print_reference(self):
        """
        You › Print › Emergency reference: six A4 pages of the essentials,
        black on white for printing and laminating → saved in the app folder
        and opened (print it from there).
        It imported `generate_reference` — the file has lived in tools/ since the
        November tidy-up (owner, 2026-12-04: "no module named generate_reference").
        """
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from core.app.paths import PROJECT_DIR
        try:
            from tools.generate_reference import generate_pdf
            path = generate_pdf(str(PROJECT_DIR / "Prometheus_Emergency_Reference.pdf"))
        except Exception as e:
            self._say(f"⚠ Couldn't make the PDF: {e}", 8000)
            return
        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self._say(f"✓ Emergency reference saved: {path}" + (" — opened for printing" if opened else ""), 10000)

    # ── Pages (layout "C", owner picked 2026-12-03) ────────────────────────
    #
    # Along the top: Chat, Library, Map, You, Settings. Each page has its own
    # left bar (its name, a fold button, its sub pages). Chat's bar is the
    # sections rail and chats (NavPanel); the others are PageBars. Pages are
    # made the first time they're opened.

    def _show_page(self, name: str, sub: str = None):
        """Open a page (and, optionally, one of its sub pages)."""
        self._show_page_frame(name)
        who = self.config.assistant_name or "Prometheus"
        if name == "Chat":
            tab = self.tab_manager.get_active_tab()
            if tab is None or tab.id in ("wikipedia", "review", "messages"):
                self._load_tab("prometheus")
                return
            self.setWindowTitle(f"{who} — {tab.name}")
            self.input_bar.focus_input()
            return
        else:
            self.setWindowTitle(f"{who} — {name}")
        if sub:
            self._open_sub(name, sub)
        elif name == "Library":
            self._library_widget.focus_search()
        elif name == "Settings":
            self._settings_page.refresh()
        elif name == "You" and self._you_stack.currentIndex() < 0:
            self._open_sub("You", "status")
        elif name == "Tools":
            self._open_sub("Tools", self._bars["Tools"].checked() or "calc")

    def _show_page_frame(self, name: str):
        """The page's button, its left bar and the page itself showing."""
        if getattr(self, "_page", None) == "Settings" and name != "Settings":
            self._settings_page.flush()                # anything still waiting is saved
        self._page = name
        for n, b in self._page_btns.items():
            b.setChecked(n == name)
        widget = self._page_widget(name)
        bar = self._bar(name)
        for n, other in self._bars.items():
            other.setVisible(other is bar)
        self._pages.setCurrentWidget(widget)
        # The Info panel belongs with Chat and You; the others need the width
        self.sidebar.setVisible(self._info_on and name in ("Chat", "You"))
        # A running app sits beside the chat
        self.app_panel.setVisible(name == "Chat" and self.app_panel.has_app())
        # The Info button: the situation panel on Chat and You; on Map it's the
        # place panel on the right (owner, 2026-12-04: "the side bar doesn't close
        # when pressing the sidebar button on the top right")
        self._sidebar_btn.setEnabled(name in ("Chat", "You", "Map"))
        if name == "Map":
            self._sidebar_btn.setChecked(self.config.map_info_open)
            if getattr(self, "_map_widget", None) is not None:
                self._map_widget.info_panel.setVisible(self.config.map_info_open)
        else:
            self._sidebar_btn.setChecked(self._info_on)

    def _remember_fold(self, page: str, folded: bool):
        folds = dict(getattr(self.config, "bar_folded", {}) or {})
        folds[page] = folded
        self._remember_map("bar_folded", folds)

    def _new_bar(self, page: str, icon: str):
        from ui.page_bar import PageBar
        bar = PageBar(page, icon, folded=bool((getattr(self.config, "bar_folded", {}) or {}).get(page)))
        bar.fold_changed.connect(lambda f, n=page: self._remember_fold(n, f))
        self._body.insertWidget(len(self._bars), bar)
        self._bars[page] = bar
        return bar

    def _bar(self, page: str):
        """The page's left bar (made the first time)."""
        if page in self._bars:
            return self._bars[page]
        icon = dict(self.PAGES)[page]
        bar = self._new_bar(page, icon)
        if page == "Library":
            bar.add_group("", [("search", "Search", "search"), ("map", "Mind map", "network"),
                               ("docs", "Personal documents", "paperclip"),
                               ("study", "Study a topic", "graduation-cap")], "one")
            bar.add_group("Books", [("add", "Add books", "book-plus")], "action")
            bar.set_checked("search")
            bar.picked.connect(lambda k: self._open_sub("Library", k))
            bar.acted.connect(lambda k: self._add_books())
            QTimer.singleShot(0, self._show_gap_count)          # "Study a topic (3 gaps)"
        elif page == "Map":
            from ui.dialogs.flat_map import LAYERS
            shown = self.config.map_layers or {}
            bar.add_group("", [("flat", "Flat map", "map"), ("globe", "Globe", "earth")], "one")
            bar.set_checked("flat")
            bar.add_group("Show", [("wire", "Wireframe", "spline", self.config.globe_style == "wireframe")]
                          + [(k, w, i, shown.get(k, True)) for k, w, i in LAYERS]
                          + [("grid", "Grid", "grid-3x3", self.config.map_grid)], "switch")
            bar.add_group("You", [("home", "Go to where I am", "map-pin"),
                                  ("waypoints", "Waypoints", "flag"),
                                  ("weather", "Report weather", "cloud-sun")], "action")
            bar.picked.connect(lambda k: self._open_sub("Map", k))
            bar.toggled.connect(self._map_switch)
            bar.acted.connect(self._map_action)
        elif page == "You":
            bar.add_group("", [("status", "Status", "gauge"), ("journal", "Journal", "notebook-pen"),
                               ("people", "People", "contact"), ("rota", "Rota", "calendar-days"),
                               ("check", "Situation check", "clipboard-check"), ("skills", "Skills", "layers"),
                               ("review", "Review", "inbox" if self._has_icon("inbox") else "list-checks")], "one")
            bar.add_group("Print", [("print", "Emergency reference (PDF)", "printer")], "action")
            self._you_bar = bar
            self._show_rota_if_group()
            bar.picked.connect(lambda k: self._open_sub("You", k))
            bar.acted.connect(lambda k: self._generate_print_reference())
            self._on_review_changed()
        elif page == "Tools":
            from ui.panels.tools_page import TOOLS
            bar.add_group("", TOOLS, "one")
            bar.set_checked("calc")
            bar.picked.connect(lambda k: self._open_sub("Tools", k))
            QTimer.singleShot(0, self._fill_tools_bar)              # apps installed from chats
        elif page == "Settings":
            bar.add_group("", [(k, w, i) for k, w, i in self._settings_page.sections()], "one")
            first = self._settings_page.sections()[0][0]
            bar.set_checked(first)
            bar.picked.connect(lambda k: self._open_sub("Settings", k))
        return bar

    @staticmethod
    def _has_icon(name: str) -> bool:
        return os.path.exists(os.path.join("assets", "icons", name + ".svg"))

    def _page_widget(self, page: str):
        """The page itself (made the first time)."""
        if page in self._page_widgets:
            return self._page_widgets[page]
        if page == "Library":
            from PySide6.QtWidgets import QStackedWidget
            from ui.panels.library_panel import LibraryPanel
            from core.library import obsidian
            self._library_widget = LibraryPanel(self.knowledge, self._library_tree,
                                                self._library_chapters, self._library_used,
                                                obsidian.vault_path)
            self._library_widget.mind_map.said.connect(lambda t: self._say(t, 8000))
            self._library_widget.mind_map.trash_changed.connect(self._trash_changed)
            self._library_widget.use_outside_switch()
            self._library_widget.importer.imported.connect(self._books_added)
            self._library_widget.tts = self.tts
            self._library_widget.ask_about.connect(self._ask_about_article)
            self._library_widget.ask_in.connect(self._ask_about_passage)
            self._library_widget.open_chat.connect(self._open_chat_in)
            self._wiki_widget = self._library_widget              # (the old name, still used)
            docs = DocumentContextWidget()
            docs.documents_updated.connect(lambda: self._say("✓ Personal documents updated", 3000))
            self._library_stack = QStackedWidget()
            self._library_stack.addWidget(self._library_widget)
            self._library_stack.addWidget(docs)
            # Study a topic (core/library/study.py): reads online, writes notes the library keeps
            from ui.panels.study_page import StudyPage
            from core.library import obsidian
            self._study_page = StudyPage(self.llm, self.config, ai_ready=lambda: getattr(self, "_ai_ready", False),
                                         vault=obsidian.vault_path, filler=self._gap_filler_ready,
                                         fill_now=self.fill_gaps_now)
            self._study_page.studied.connect(self._studied)
            self._study_page.gaps_changed.connect(self._show_gap_count)
            # Forgotten notes leave the library index (ingest --tidy, like the Trash)
            # (the whole study shelf again: forgetting can move a shared note to another subject)
            self._study_page.forgotten.connect(lambda n: self._trash_changed(True, ["--source", "study"]))
            self._library_stack.addWidget(self._study_page)
            widget = self._library_stack
        elif page == "Map":
            self._map_widget = MapWidget(self.map_engine, self, globe_style=self.config.globe_style,
                                         grid=self.config.map_grid, layers=self.config.map_layers,
                                         compact=True)
            self._map_widget.navigate_to_tab.connect(
                lambda tab_id, query: (self._load_tab(tab_id), self._on_send(query)))
            self._map_widget.location_set.connect(self._set_my_location)
            self._map_widget.grid_changed.connect(self._remember_grid)
            self._map_widget.style_changed.connect(lambda v: self._remember_map("globe_style", v))
            self._map_widget.layers_changed.connect(lambda v: self._remember_map("map_layers", v))
            self._map_widget.set_where(self._my_point)   # distances start where you are
            here = self._my_point()                   # centre on where they are
            if here:
                self._map_widget.go_to_location(*here)
            widget = self._map_widget
        elif page == "You":
            from PySide6.QtWidgets import QStackedWidget
            self._you_stack = QStackedWidget()
            self._you_widgets = {}
            widget = self._you_stack
        elif page == "Tools":
            # Calculators that work without the AI (roadmap item 2)
            from ui.panels.tools_page import ToolsPage
            self._tools_page = ToolsPage(where=self._my_point)
            self._tools_page.ask.connect(self._ask_in_section)
            self._tools_page.app_panel.installed.connect(self._app_installed)
            widget = self._tools_page
        elif page == "Settings":
            from ui.dialogs.settings_dialog import SettingsPage
            self._settings_page = SettingsPage(self.config, self.memory, obsidian_sync=self._obsidian_sync)
            self._settings_page.tts = self.tts                # Settings › Voice › Test
            self._settings_page.llm = self.llm                # Settings › You › Fill in from a file
            self._settings_page.stt = self.stt                # Settings › Voice › Set up voice input
            self._settings_page.voice_input_ready.connect(self._load_voice_input)
            self._settings_page.changed.connect(self._after_settings)
            QTimer.singleShot(0, self._tell_settings_hub)
            self._add_settings_extras()
            widget = self._settings_page
        else:
            widget = self._chat_stack
        self._pages.addWidget(widget)
        self._page_widgets[page] = widget
        return widget

    def _open_sub(self, page: str, key: str):
        """A sub page picked in a left bar (or opened from elsewhere)."""
        if self._page != page:
            self._show_page(page)
        bar = self._bar(page)
        if page == "Library":
            bar.set_checked(key)
            if key == "docs":
                self._library_stack.setCurrentIndex(1)
            elif key == "study":
                self._library_stack.setCurrentIndex(2)
                self._study_page.refresh()
            else:
                self._library_stack.setCurrentIndex(0)
                self._library_widget.show_view(1 if key == "map" else 0)
        elif page == "Map":
            bar.set_checked(key)
            self._map_widget.view_switch.setCurrentIndex(1 if key == "globe" else 0)
        elif page == "You":
            bar.set_checked(key)
            self._you_stack.setCurrentWidget(self._you_page(key))
        elif page == "Tools":
            bar.only(key)                               # the built-in tools and Your tools: one chosen
            self._tools_page.show_tool(key)
        elif page == "Settings":
            bar.set_checked(key)
            self._settings_page.show_section(key)
            if key == "updates" and self._this_copy.report is None:
                self._this_copy.refresh()              # first look: check what's here
            if key == "updates":                       # seen: the dot on Settings goes
                self._page_btns["Settings"].dot = False
                self._page_btns["Settings"].setToolTip("Settings")
                self._page_btns["Settings"].update()

    def _you_page(self, key: str):
        """Situation check and Skills start fresh each time; Review is kept."""
        old = self._you_widgets.get(key)
        if key == "status":
            # One glance: where, daylight, weather, water, priorities, battery, waypoints
            if old is None:
                from ui.panels.status_page import StatusPage
                old = StatusPage(self.memory, self._my_point, self.map_engine, self.config)
                old.open_map.connect(lambda: self._show_page("Map"))
                old.open_check.connect(lambda: self._open_sub("You", "check"))
                self._you_stack.addWidget(old)
                self._you_widgets[key] = old
            else:
                old.refresh()
            return old
        if key == "journal":
            # What happened, typed or spoken (memory/journal.sqlite)
            if old is None:
                from ui.panels.journal_page import JournalPage
                u = self.memory.data["user"]
                old = JournalPage(stt=self.stt, tts=self.tts, day=lambda: u.get("day_count", 0),
                                  place=lambda: u.get("location_estimate") or "", where=self._my_point,
                                  weather=self._weather_words)
                self._you_stack.addWidget(old)
                self._you_widgets[key] = old
            else:
                old.refresh()
            return old
        if key == "rota":
            # Night watch, chores, who's out (only offered once there's a group)
            if old is None:
                from ui.panels.rota_page import RotaPage
                u = self.memory.data["user"]
                old = RotaPage(day=lambda: u.get("day_count", 0), me=lambda: u.get("name") or "")
                self._you_stack.addWidget(old)
                self._you_widgets[key] = old
            else:
                old.refresh()
            return old
        if key == "people":
            # One card per person in the group (memory/people/<Name>.md)
            if old is None:
                from ui.panels.people_page import PeoplePage
                old = PeoplePage()
                old.changed.connect(self._show_rota_if_group)
                self._you_stack.addWidget(old)
                self._you_widgets[key] = old
            else:
                old.refresh()
            return old
        if key == "review":
            if old is None:
                from ui.panels.review_panel import ReviewPanel
                old = ReviewPanel(self.memory)
                old.changed.connect(self._on_review_changed)
                self._review_widget = old
                self._you_stack.addWidget(old)
                self._you_widgets[key] = old
            old.refresh()
            return old
        if old is not None:
            self._you_stack.removeWidget(old)
            old.deleteLater()
        if key == "check":
            w = AssessmentWidget(self.memory, self.tab_manager)
            w.assessment_complete.connect(lambda answers: self._after_assessment())
            w.navigate_to_tab.connect(lambda tab_id: (self._after_assessment(), self._load_tab(tab_id)))
        else:
            w = SkillTreeWidget(self.memory)
            w.navigate_to_tab.connect(self._load_tab)
        self._you_stack.addWidget(w)
        self._you_widgets[key] = w
        return w

    def _show_assessment(self):
        """Situation check (the welcome panel's offer, and You › Situation check)."""
        self._open_sub("You", "check")

    def _after_assessment(self):
        self.sidebar.refresh()
        self._day_label.setText(self._get_day_string())
        # Show what the check filled in
        if self._has_situation_data() and not self._info_on:
            self._toggle_sidebar()

    def _show_skill_tree(self):
        self._open_sub("You", "skills")

    def _show_doc_context(self):
        self._open_sub("Library", "docs")

    def _show_dev_panel(self):
        self._open_sub("Settings", "developer")

    def _show_map(self):
        self._show_page("Map")

    def _show_settings(self):
        self._show_page("Settings")

    def _show_wiki_panel(self):
        self._show_page("Library")

    def _show_review_panel(self):
        self._open_sub("You", "review")

    def _map_switch(self, key: str, on: bool):
        """Map › Show: wireframe, each layer, the grid."""
        m = self._map_widget
        if key == "wire":
            m.wire_btn.setChecked(on)
        elif key == "grid":
            m.grid_btn.setChecked(on)
            m._toggle_grid()
        elif key in m.layer_btns:
            m.layer_btns[key].setChecked(on)

    def _map_action(self, key: str):
        here = self._my_point()
        if key == "home":
            if here:
                self._map_widget.go_to_location(*here)
            else:
                self._say("💡 Tap the map where you are, then This is where I am", 6000)
        elif key == "waypoints":
            from PySide6.QtGui import QCursor
            self._map_widget.waypoint_menu(QCursor.pos())
        elif key == "weather":
            spot = self._map_widget.canvas.marker or here
            if not spot:
                self._say("💡 Tap the map first: the report is for that spot", 6000)
                return
            self._map_widget.info_panel.update_location(*spot)
            self._map_widget.info_panel._report_weather()

    def _add_settings_extras(self):
        """Settings sections that aren't forms: Map data, Developer, Reset."""
        from ui import icons, theme
        page = self._settings_page
        # This copy: what's here, what's missing, a button for each missing part
        # (it replaced "Map data", which only gave the command line to type)
        from ui.panels.this_copy import ThisCopyPanel
        self._this_copy = ThisCopyPanel(where=self._my_point, whisper_size=self.config.stt_model or "tiny")
        self._this_copy.restart_requested.connect(self._restart_app)
        # Developer: the developer panel itself (Ctrl+D comes here)
        dev = DevPanel(None, training_graph=self.training_graph)
        dev.embed()
        page.add_section("developer", "Developer", "terminal", dev, note=False)
        # Reset: every one destroys something, so each asks first
        r = QWidget()
        rv = QVBoxLayout(r)
        rv.setSpacing(theme.GAP)
        for text, icon, slot in (("Clear the open chat", "trash-2", self._reset_tab),
                                 ("Clear all chats in every section", "trash-2", self._reset_all_tabs),
                                 ("Reset what it knows about you", "brain", self._reset_memory),
                                 ("Full reset — wipe everything", "triangle-alert", self._reset_everything)):
            btn = QPushButton(text)
            btn.setObjectName("dangerBtn")
            icons.put(btn, icon, "danger")
            theme.fix_height(btn, "action")
            btn.clicked.connect(lambda _=False, f=slot: f())
            rv.addWidget(btn, 0, Qt.AlignLeft)
        rv.addStretch()
        page.add_section("reset", "Reset", "rotate-ccw", r, note=False)
        # Updates: from GitHub, when there's a connection (core/app/updater.py)
        from ui.panels.updates_panel import UpdatesPanel
        self._updates_panel = UpdatesPanel(self.config.auto_update_check)
        self._updates_panel.update_requested.connect(self._start_update)
        self._updates_panel.undo_requested.connect(lambda: self._start_update("", undo=True))
        self._updates_panel.auto_changed.connect(lambda on: self._remember_map("auto_update_check", on))
        if getattr(self, "_update_found", None) is not None:
            self._updates_panel.show_result(self._update_found)
        # This copy sits under the update check (owner, 2026-12-04: "move the 'this copy'
        # section to the updates section") — what's here and what's missing
        both = QWidget()
        bv = QVBoxLayout(both)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(16)
        bv.addWidget(self._updates_panel)
        setup_btn = QPushButton("Open setup")
        icons.put(setup_btn, "package", tip="The first-launch checklist: get what this copy hasn't got")
        theme.fix_height(setup_btn, "action")
        setup_btn.clicked.connect(self._show_setup)
        bv.addWidget(setup_btn, 0, Qt.AlignLeft)
        bv.addSpacing(8)
        bv.addWidget(icons.heading("This copy", "package", "title"))
        bv.addWidget(self._this_copy)
        page.add_section("updates", "Updates", "refresh-cw", both, note=False)
        page.add_about()                               # last in the list

    # ── Updates (core/app/updater.py) ─────────────────────────────────────

    def _start_updates(self):
        """
        Once a day, the first time there's a connection: a quiet check on a
        thread (owner, 2026-12-04). Tried 20 s after opening, then every 15
        minutes until today's check has reached GitHub. Never installs anything
        by itself — it says an update is ready.
        Also: what the last update did, said once after the restart.
        """
        from core.app import updater
        state = updater.read_state()
        if state.get("now") and not state.get("shown"):
            if state.get("ok"):
                n = state.get("changes", 0)
                what = "Undone: back to the version before" if state.get("undo") else \
                    f"Updated ({n} update{'s' if n != 1 else ''})"
                if state.get("packages") and not state.get("packages_ok", True):
                    what += " — some new packages didn't install (Settings › Updates)"
                self._say(f"✓ {what}", 10000)
            else:
                self._say(f"⚠ The update didn't finish, nothing changed: {state.get('error', '')[:120]}", 12000)
            state["shown"] = True
            updater._write_state(state)
        self._update_timer = QTimer(self)
        self._update_timer.setInterval(15 * 60 * 1000)
        self._update_timer.timeout.connect(self._daily_update_check)
        self._update_timer.timeout.connect(self._gap_tick)
        self._update_timer.start()
        QTimer.singleShot(20000, self._daily_update_check)
        QTimer.singleShot(5 * 60 * 1000, self._gap_tick)
        self._show_gap_count()

    def _daily_update_check(self):
        from core.app import updater
        if not self.config.auto_update_check or not updater.due_today() or updater.top_dir() is None:
            return
        if getattr(self, "_update_thread", None) is not None and self._update_thread.isRunning():
            return
        from ui.panels.updates_panel import UpdateCheck
        self._update_thread = UpdateCheck(self)
        self._update_thread.done.connect(self._update_checked)
        self._update_thread.start()

    def _update_checked(self, c):
        from core.app import updater
        if not c.ok:
            return                              # offline (or GitHub unreachable): try again later
        updater.remember_check(c)
        self._update_found = c
        if getattr(self, "_updates_panel", None) is not None:
            self._updates_panel.show_result(c)
        if c.available:
            self._page_btns["Settings"].dot = True
            self._page_btns["Settings"].setToolTip("Settings — an update is ready")
            self._page_btns["Settings"].update()
            self._say(f"💡 {c.commits} update{'s' if c.commits != 1 else ''} waiting — Settings › Updates", 10000)

    # ── First-launch setup (ui/panels/setup_page.py) ──────────────────────

    def _maybe_setup(self):
        """A copy that hasn't been set up opens on the setup screen; one already in use
        only hears about a library zip found beside it."""
        if not self.config.setup_seen:
            self._show_setup()
            return
        from core.app import packs
        from core.app.paths import PROJECT_DIR
        try:
            waiting = packs.waiting(PROJECT_DIR)
        except Exception:
            waiting = []
        if waiting:
            self._say(f"💡 {waiting[0].words()} is beside this copy — Settings › Updates › Open setup brings it in",
                      12000)

    def _show_setup(self):
        """The setup screen over the pages (no page button: it isn't a place to come back to)."""
        if getattr(self, "_setup_page", None) is None:
            from ui.panels.setup_page import SetupPage
            self._setup_page = SetupPage(where=self._my_point, whisper_size=self.config.stt_model or "tiny")
            self._setup_page.skipped.connect(self._setup_closed)
            self._setup_page.finished.connect(lambda restart: self._setup_closed())
            self._setup_page.restart_requested.connect(self._setup_restart)
            self._pages.addWidget(self._setup_page)
        elif not self._setup_page.busy():
            self._setup_page.look()
        if getattr(self, "_page", None) == "Settings":
            self._settings_page.flush()
        self._page = "Setup"
        for b in self._page_btns.values():
            b.setChecked(False)
        for bar in self._bars.values():
            bar.setVisible(False)
        self.sidebar.setVisible(False)
        self.app_panel.setVisible(False)
        self._pages.setCurrentWidget(self._setup_page)
        self.setWindowTitle(f"{self.config.assistant_name or 'Prometheus'} — Set up")

    def _setup_closed(self):
        if not self.config.setup_seen:
            self._remember_map("setup_seen", True)
        if getattr(self, "_setup_page", None) is not None and self._setup_page.busy():
            return
        self._reopen_index()                       # a library brought in: search it now
        self._show_page("Chat")

    def _setup_restart(self):
        """Setup's Restart: with a newer version fetched (its first row), the helper puts it
        in while the window is closed and reopens it; else just close and reopen."""
        self._remember_map("setup_seen", True)
        from core.app import updater
        state = updater.read_state()
        if updater.top_dir() is not None and state.get("waiting") and state.get("latest"):
            self._start_update(state["latest"])
        else:
            self._restart_app()

    def _restart_app(self):
        """Close and open again (after Settings › This copy fetched something the
        running app only sees at start). A helper waits for this window to close
        — Ollama stopped, everything saved — then opens Prometheus."""
        from core.app import updater
        if any(getattr(self, n, None) is not None and getattr(self, n).busy() for n in ("_this_copy", "_setup_page")):
            self._say("⚠ Wait for the download to finish (or stop it) first", 6000)
            return
        if updater.start(restart_only=True):
            self.close()
        else:
            self._say("⚠ Couldn't restart by itself — close Prometheus and open it again", 10000)

    def _start_update(self, sha: str, undo: bool = False):
        """Update and restart: a helper waits for this window to close (everything
        saved), brings the code to that version, and opens Prometheus again."""
        from core.app import updater
        if not updater.start(sha, undo=undo):
            self._say("⚠ Couldn't start the update (logs/update.log)", 8000)
            return
        self._say("Updating — Prometheus will open again by itself", 0)
        QTimer.singleShot(300, self.close)

    def _after_settings(self):
        """A setting changed on the Settings page: apply it now (no restart)."""
        self.memory.save()
        self.config.save()
        from core.library import obsidian
        obsidian.set_vault(self.config.obsidian_vault, self.config.obsidian_use_notes)
        # Performance may have changed (Automatic keeps the hardware's last choice)
        self._apply_power(self.config.power_last or "full", self.config.power_reason,
                          self.config.hardware_summary, tell=False)
        self._apply_assistant_name()
        url = self.config.ollama_url.rstrip("/")
        if url != getattr(self, "_settings_url", url) or url != self.llm.base_url.rstrip("/"):
            self.llm.base_url = url
            self._check_ollama()
        self._settings_url = url
        self.input_bar.set_code_available(getattr(self.config, "sandbox_enabled", False))
        if self.config.tts_voice and self.config.tts_voice != getattr(self, "_settings_voice", None):
            self.tts.set_voice(self.config.tts_voice)
            self._settings_voice = self.config.tts_voice
        # Phone and Hub: started, stopped or restarted when its settings change
        self._apply_hub()
        if getattr(self, "_walkie_view", None) is not None:
            self._walkie_view.spinner_style = self.config.walkie_spinner
        # Speech switched on or off, Piper installed since: now, not after a restart
        self.tts.refresh()
        self._day_label.setText(self._get_day_string())
        # Dark or light, and the text size: the whole app redraws now
        from ui import theme
        from PySide6.QtWidgets import QApplication
        wanted = (theme.resolve(self.config.theme), self.config.text_scale, self.config.scanlines)
        if wanted != (theme.state.name, theme.state.scale, theme.state.scanlines):
            theme.apply(QApplication.instance(), self.config.theme, self.config.text_scale,
                        self.config.scanlines)

    def _weather_words(self) -> str:
        """The weather reported where they are in the last 12 hours, in a few words ("" if none)."""
        point = self._my_point()
        if not point:
            return ""
        try:
            from core.app import weather
            latest = weather.here(point[0], point[1], weather.WeatherLog()).latest()
            return latest.words() if latest else ""
        except Exception:
            return ""

    def _my_point(self):
        """(lat, lon) of where they are: set on the Map, else the place they named, else None."""
        u = self.memory.data["user"]
        point = u.get("location_point")
        if point and len(point) == 2:
            return float(point[0]), float(point[1])
        loc = u.get("location_estimate")
        if loc and getattr(self, "map_engine", None):
            try:
                results = self.map_engine.search_locations(loc, limit=1)
                if results:
                    return results[0].lat, results[0].lon
            except Exception:
                pass
        return None

    def _set_my_location(self, lat: float, lon: float, name: str):
        """Map → "This is where I am": they chose it, so it goes straight into memory."""
        u = self.memory.data["user"]
        u["location_point"] = [round(lat, 5), round(lon, 5)]
        u["location_estimate"] = name
        self.memory.save()
        self.sidebar.refresh()
        # Each spot you set is a point on your trail (there's no GPS on a PC)
        from core.app.waypoints import Waypoints
        Waypoints().walked(lat, lon)
        if getattr(self, "_map_widget", None) is not None:
            self._map_widget.refresh_overlays()

    def _remember_grid(self, on: bool):
        self._remember_map("map_grid", on)

    def _remember_map(self, name: str, value):
        """The map's switches are kept for next time."""
        setattr(self.config, name, value)
        self.config.save()

    def _setup_ui(self):
        self.setWindowTitle("Prometheus")
        if not PHONE_LAYOUT:
            self.setMinimumSize(800, 600)
            self.resize(1100, 750)

        # Central widget
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header — on a phone the buttons scroll sideways instead of overflowing
        header = self._build_header()
        if PHONE_LAYOUT:
            header_scroll = QScrollArea()
            header_scroll.setWidget(header)
            header_scroll.setWidgetResizable(True)
            header_scroll.setFixedHeight(header.height() + 6)
            header_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            header_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            header_scroll.setFrameShape(QFrame.NoFrame)
            header_scroll.setObjectName("tabScroll")
            main_layout.addWidget(header_scroll)
        else:
            main_layout.addWidget(header)

        # Body (layout "C", 2026-12-03): the open page's left bar, then the
        # page itself, then the Info panel (Chat and You pages)
        #   ┌ bar ┬──────── page ────────┬ info ┐
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._body = body
        self._bars = {}                       # page → its left bar (one shows at a time)
        self._page_widgets = {}               # page → its widget in self._pages

        # Chat page's bar: the sections rail and the open section's chats
        from ui.chat.chats_panel import ChatsPanel
        from ui.chat.nav_panel import NavPanel
        self.chats_panel = ChatsPanel()
        self.chats_panel.new_chat_requested.connect(self._new_chat)
        self.chats_panel.open_requested.connect(self._open_chat)
        self.chats_panel.delete_requested.connect(self._delete_chat)
        self.chats_panel.rename_requested.connect(self._rename_chat)
        self.nav = NavPanel(self.tab_manager, self.chats_panel)
        self.tab_bar = self.nav
        self.nav.tab_selected.connect(self._on_tab_selected)
        self.nav.tab_add_requested.connect(self._on_add_tab)
        self.nav.tab_remove_requested.connect(self._on_remove_tab)
        self.nav.tab_icon_requested.connect(self._on_change_tab_icon)
        self.nav.tab_rename_requested.connect(self._on_rename_tab)
        self.nav.quick_access_requested.connect(self._show_quick_access)
        self.nav.walkie_requested.connect(self._show_walkie)
        body.addWidget(self.nav)
        self._bars["Chat"] = self.nav

        # Chat view (welcome panel questions send straight away)
        self.chat_view = ChatView()
        self.chat_view.check_pending = lambda: not self.memory.data["user"].get("assessment_done")
        self.chat_view.suggestion_clicked.connect(self._on_send)
        self.chat_view.message_action.connect(self._on_message_action)
        self.chat_view.source_clicked.connect(self._open_source)
        self.chat_view.app_clicked.connect(self._open_app_slug)
        self.chat_view.assessment_requested.connect(self._show_assessment)
        # The conversation and its message box sit together
        self._chat_pane = QWidget()
        self._chat_pane.setObjectName("chatPane")
        self._chat_pane_lay = QVBoxLayout(self._chat_pane)
        self._chat_pane_lay.setContentsMargins(0, 0, 0, 0)
        self._chat_pane_lay.setSpacing(0)
        self._chat_pane_lay.addWidget(self.chat_view, 1)

        # The pages, one showing at a time; the Info panel beside them
        from PySide6.QtWidgets import QStackedWidget
        self._pages = QStackedWidget()
        # (Chat: the conversation, or walkie-talkie — Phone and Hub)
        self._chat_stack = QStackedWidget()
        self._chat_stack.addWidget(self._chat_pane)
        self._walkie_view = None
        self._pages.addWidget(self._chat_stack)
        self._page_widgets["Chat"] = self._chat_stack
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.addWidget(self._pages)
        # An app Prometheus wrote, running beside the chat (core/apps.py)
        from ui.panels.app_panel import AppPanel
        self.app_panel = AppPanel(beside_chat=True)
        self.app_panel.setMinimumWidth(320)
        self.app_panel.closed.connect(self._app_closed)
        self.app_panel.installed.connect(self._app_installed)
        self.app_panel.hide()
        self.splitter.addWidget(self.app_panel)
        self.sidebar = Sidebar(self.memory, where=self._my_point)
        self.sidebar.setMaximumWidth(280)
        self.sidebar.setMinimumWidth(200)
        self.splitter.addWidget(self.sidebar)
        self.splitter.setSizes([900, 0, 280])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setStretchFactor(2, 0)
        body.addWidget(self.splitter, 1)

        # The Info panel: as you left it; the first time, a panel of empty
        # "—" rows is just noise on a fresh start
        self.sidebar.close_requested.connect(self._toggle_sidebar)
        self._info_on = not (self.config.info_open is False or
                             (self.config.info_open is None and not self._has_situation_data()))
        self.sidebar.setVisible(self._info_on)
        self._sidebar_btn.setChecked(self._info_on)

        main_layout.addLayout(body, 1)            # the page takes all spare height
        # Retro themes: scan lines over the whole window, status line included
        # (hidden in the other themes, or when switched off)
        from ui.crt_overlay import CrtOverlay
        self._crt = CrtOverlay(self)

        # Input bar
        self.input_bar = InputBar(self.stt)
        self.input_bar.message_submitted.connect(self._on_send)
        self.input_bar.mic_clicked.connect(self._on_mic_clicked)
        self.input_bar.talk_started.connect(self._start_push_to_talk)
        self.input_bar.talk_finished.connect(lambda: self.stt.finish_listening())
        self.input_bar.stop_requested.connect(self._force_stop)
        # Voice: words heard on a background thread come back here
        self._voice_mode = False          # back-and-forth voice conversation
        self._heard = _HeardBridge()
        self._heard.heard.connect(self._on_heard)
        self._heard.wake.connect(self._on_wake_heard)
        self._wake_until = 0.0            # after "Yes?": the next thing said is the question
        self._reply_text = ""             # what the voice is saying now (its own echo isn't a question)
        self._summary_bridge = _SummaryBridge()
        self._summary_bridge.done.connect(self._summary_ready)
        self._power_bridge = _PowerBridge()
        self._power_bridge.decided.connect(self._apply_power)
        # What the model check at startup found (a model that always thinks first)
        self._notice_bridge = _NoticeBridge()
        self._notice_bridge.said.connect(self._show_model_notice)
        # Spoken replies that couldn't be played (player thread → here, once each)
        self._speech_bridge = _NoticeBridge()
        self._speech_bridge.said.connect(self._speech_problem)
        self.tts.on_problem = self._speech_bridge.said.emit
        self.run_sandboxed_code.connect(self._on_run_sandboxed_code)
        # Battery saver: checked every minute (core/app/battery.saver_level)
        self._battery_level = "normal"
        self._battery_timer = QTimer(self)
        self._battery_timer.setInterval(60_000)
        self._battery_timer.timeout.connect(self._battery_tick)
        self._battery_timer.start()
        QTimer.singleShot(5000, self._battery_tick)
        self.input_bar.set_code_available(getattr(self.config, "sandbox_enabled", False))
        self._noticed_bridge = _NoticedBridge()
        self._noticed_bridge.found.connect(self._on_noticed)
        self._speech_timer = QTimer(self)
        self._speech_timer.setInterval(120)
        self._speech_timer.timeout.connect(self._voice_tick)
        self._speech_timer.start()
        self.input_bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self._chat_pane_lay.addWidget(self.input_bar)

        # Status bar
        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.status_bar.setFixedHeight(28)
        self._status_line = StatusLine()
        self.status_bar.addWidget(self._status_line, 1)
        self.setStatusBar(self.status_bar)


        # Load active tab
        self._load_tab(self.tab_manager.active_tab_id)

    # The pages along the top, left to right
    PAGES = [("Chat", "message-circle"), ("Library", "library-big"), ("Map", "map"),
             ("Tools", "calculator"), ("You", "user"), ("Settings", "settings")]

    def _build_header(self) -> QWidget:
        """
        Header (layout "C"): the logo, then the pages — Chat, Library, Map,
        You, Settings; on the right the day, Quick help (always one click
        away) and the Info panel switch.
        """
        from ui import icons, theme
        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(theme.height("action") + 16)

        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(4)

        # Step 1: the logo (the assistant's name is its tooltip)
        icon_path = os.path.join("assets", "icon.png")
        self._title_label = QLabel()                   # (kept: the name shows in the window title)
        if os.path.exists(icon_path):
            logo = QLabel()
            logo.setObjectName("headerLogo")
            logo.setToolTip(self.config.assistant_name or "Prometheus")
            self._logo = logo

            # The app icon follows the theme (ui/app_icon: a wireframe on the retro themes) —
            # here and on the window / taskbar
            def show_logo():
                from ui import app_icon
                from PySide6.QtWidgets import QApplication
                self._logo.setPixmap(app_icon.pixmap(26, self.devicePixelRatioF() or 1.0))
                QApplication.instance().setWindowIcon(app_icon.icon())
                self.setWindowIcon(app_icon.icon())
            from ui import theme as _theme
            _theme.state.changed.connect(show_logo)
            show_logo()
            layout.addWidget(logo)
            layout.addSpacing(14)

        # Step 2: the pages (chosen one: raised fill + amber icon)
        from ui.chat.nav_panel import PageButton
        self._page_btns = {}
        for name, icon in self.PAGES:
            b = PageButton(name, icon)
            b.clicked.connect(lambda _=False, n=name: self._show_page(n))
            layout.addWidget(b)
            self._page_btns[name] = b
        layout.addStretch()

        # Step 3: the Hub (when on), the day, Quick help, Info
        self._hub_badge = QWidget()
        hb = QHBoxLayout(self._hub_badge)
        hb.setContentsMargins(0, 0, 8, 0)
        hb.setSpacing(6)
        self._hub_icon = QLabel()
        hb.addWidget(self._hub_icon)
        self._hub_words = QLabel()
        self._hub_words.setObjectName("headerDay")
        hb.addWidget(self._hub_words)
        self._hub_badge.hide()
        layout.addWidget(self._hub_badge)
        self._day_label = QLabel(self._get_day_string())
        self._day_label.setObjectName("headerDay")
        layout.addWidget(self._day_label)
        layout.addSpacing(8)

        def header_button(text, tip, slot, checkable=False, icon=None, tone="text_muted"):
            btn = QPushButton(text)
            btn.setObjectName("headerBtn")
            btn.setCheckable(checkable)
            btn.setCursor(Qt.PointingHandCursor)
            theme.fix_height(btn, "action")
            if icon:
                icons.put(btn, icon, tone, tip=tip)
            if not text:
                theme.fix_square(btn, "action")
            if slot:
                btn.clicked.connect(slot)
            layout.addWidget(btn)
            return btn

        header_button("Quick help", "One-tap questions for urgent situations", self._show_quick_access,
                      icon="life-buoy", tone="danger")
        self._sidebar_btn = header_button("", "Show or hide your situation panel (Ctrl+I)",
                                          self._toggle_sidebar, checkable=True, icon="panel-right")
        return header

    @staticmethod
    def _skill_count() -> int:
        """How many skills the Skills screen lists (the tooltip said 55; there are more)."""
        try:
            from ui.dialogs.skill_tree import SKILL_TREE
            return sum(len(stage["skills"]) for stage in SKILL_TREE)
        except Exception:
            return 0

    def _say(self, text: str, ms: int = 0):
        """A message in the status line (ms = for that long, then back)."""
        self._status_line.say(text, ms)

    def _setup_shortcuts(self):
        # No window-wide Return: the message box sends on Return itself, and a
        # window shortcut took Return from every other box too — the map's
        # search never got it (owner, 2026-12-04: "searching on map doesn't work")

        dev_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        dev_shortcut.activated.connect(self._show_dev_panel)

        stop_shortcut = QShortcut(QKeySequence("Escape"), self)
        stop_shortcut.activated.connect(self._force_stop)

        # Getting around: the Info panel, any chat by name, the next / previous chat
        QShortcut(QKeySequence("Ctrl+I"), self).activated.connect(self._toggle_sidebar)
        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(self._show_chat_switcher)
        QShortcut(QKeySequence("Alt+Up"), self).activated.connect(lambda: self._step_chat(-1))
        QShortcut(QKeySequence("Alt+Down"), self).activated.connect(lambda: self._step_chat(+1))

    def _show_chat_switcher(self):
        """Ctrl+K: type a few words, pick any chat in any section."""
        if self._busy():
            return
        from ui.chat.chat_switcher import ChatSwitcher
        picker = ChatSwitcher(self.tab_manager, self)
        if picker.exec() and picker.chosen:
            tab_id, chat_id = picker.chosen
            if tab_id != self.tab_manager.active_tab_id:
                self._load_tab(tab_id)
                self.tab_bar.set_active(tab_id)
            self._open_chat(chat_id)

    def _step_chat(self, step: int):
        """Alt+Up / Alt+Down: the newer / older chat in this section."""
        tab = self.tab_manager.get_active_tab()
        if not tab or self._busy():
            return
        chats = tab.all_chats()
        here = next((i for i, c in enumerate(chats) if c.get("current")), None)
        if here is None or not 0 <= here + step < len(chats):
            return
        self._open_chat(chats[here + step]["id"])

    def _check_ollama(self):
        """Start a background Ollama check (never blocks the window)."""
        from ui.workers import OllamaCheckWorker
        if getattr(self, "_ollama_worker", None) and self._ollama_worker.isRunning():
            return
        if getattr(self, "_battery_level", "normal") == "ai_off":
            return                                       # battery saver: the model stays unloaded
        self._ollama_worker = OllamaCheckWorker(self.llm)
        self._ollama_worker.checked.connect(self._on_ollama_checked)
        self._ollama_worker.start()

    def _on_ollama_checked(self, result: dict):
        """
        Show what's wrong in plain words, and keep re-checking every
        10 seconds until Ollama and the models are ready.
        """
        if not hasattr(self, "_ollama_timer"):
            self._ollama_timer = QTimer(self)
            self._ollama_timer.setInterval(10_000)
            self._ollama_timer.timeout.connect(self._check_ollama)

        url = self.llm.base_url
        self._ai_ready = bool(result["reachable"]) and not result["missing"]
        if not result["reachable"]:
            if PHONE_LAYOUT:
                msg = (f"⚠ Can't reach Ollama at {url}. Set your computer's "
                       "address in Settings → Model.")
            elif str(result.get("error", "")).startswith("Prometheus's own Ollama"):
                msg = (f"⚠ {result['error']} — checking again every 10 s. "
                       "Quick help's step-by-step guides work without it.")
            else:
                msg = (f"⚠ Can't reach Ollama at {url} ({result['error']}). "
                       "Open the Ollama app or run: ollama serve — checking again every 10 s. "
                       "Quick help's step-by-step guides work without it.")
            self._say(msg, 0)
            self._ollama_timer.start()
            return

        if result["missing"]:
            from core.ai import ollama_local
            here = set(ollama_local.local_models())
            if here and all(m in here for m in result["missing"]):
                # The models ARE in app\models — the Ollama that answered isn't
                # the one reading them (the owner saw this after the move)
                why = ollama_local.own_problem()
                msg = (f"⚠ Your models are in app\\models, but Prometheus's own Ollama is {why}, "
                       f"and the Ollama at {url} doesn't have them. Trying again every 10 s; if this "
                       "stays, close Prometheus, run app\\stop_all.bat, then hold Shift while opening "
                       "Prometheus.exe for a debug log")
            else:
                pulls = "   ".join(f"python -m core.ai.ollama_local --pull {m}" for m in result["missing"])
                msg = (f"⚠ Ollama is running but the model isn't installed. Run: {pulls} "
                       "— or pick an installed one in Settings → Model")
            self._say(msg, 0)
            self._ollama_timer.start()
            return

        self._ollama_timer.stop()
        self._warm_up_model()
        voice_name = self.tts.current_voice_name()
        ready = f"✓ Ready · {self.config.speaker_model}"
        if self.config.two_models:
            ready += f" (librarian: {self.config.librarian_model.split('/')[-1]})"
        if getattr(self.config, "low_power_active", False):
            ready += " · low power"
        if voice_name and voice_name != "None":
            ready += f" · Voice: {voice_name}"
        self._say(ready, 6000)

    def _apply_assistant_name(self):
        """Header title and the companion tab use the chosen name."""
        self._apply_power_limits()
        name = (self.config.assistant_name or "Prometheus").strip()
        self._title_label.setText(name)
        tab = self.tab_manager.get_tab("prometheus")
        if tab and tab.name != name:
            tab.name = name
            self.tab_bar.refresh()
            if self.tab_manager.active_tab_id == "prometheus" and not self._generating \
                    and getattr(self, "_page", "Chat") == "Chat":
                self._load_tab("prometheus")
        self._warmed = None          # the companion prompt changed — warm up again

    def _warm_up_model(self):
        """
        Once Ollama is ready: load the model and have it read the companion
        prompt, so the first message doesn't wait for either. Runs once per
        model choice, on a background thread.
        """
        import threading
        key = (self.llm.base_url, self.config.speaker_model, self.config.librarian_model)
        if getattr(self, "_warmed", None) == key:
            return
        self._warmed = key
        plan = self.pipeline.route("hi", "prometheus")
        prompt = self.pipeline._prepare_companion("hi", plan).system_prompt

        def warm():
            # Both models loaded and kept: the speaker reads its chat prompt,
            # the librarian just loads (its prompts change every time)
            self.llm.warm_up(prompt)
            if self.config.two_models and self.config.librarian_model != self.config.speaker_model:
                self.llm.warm_up(model=self.config.librarian_model)
            if getattr(self.llm, "notice", ""):
                self._notice_bridge.said.emit(self.llm.notice)
            # Now the models are loaded, see what this computer can do
            # (Ollama says whether they went onto the graphics card)
            from core.app import hardware
            try:
                hw = hardware.detect()
                on_gpu = hardware.ollama_on_gpu(self.llm.base_url)
                mode, why = hardware.recommend(hw, on_gpu, self.config.power_slow_seen)
                if on_gpu is True:
                    self.config.power_slow_seen = False       # Ollama confirms the card: start afresh
                self._power_bridge.decided.emit(mode, why, hw.summary())
            except Exception:
                pass
        threading.Thread(target=warm, daemon=True).start()

    def _show_model_notice(self, text: str):
        """Once, in the chat: a model choice that will make replies slow."""
        if getattr(self, "_model_notice_shown", "") == text:
            return
        self._model_notice_shown = text
        self.chat_view.add_note(text)
        self._say(text, 15000)

    def _speech_problem(self, why: str):
        """A spoken reply couldn't be heard: say why and where to pick the speakers."""
        self._show_model_notice(f"⚠ Couldn't play the spoken reply — {why}. "
                                "Pick your speakers in Settings › Voice › Play through.")

    def _apply_power(self, auto_choice: str, why: str, summary: str, tell: bool = True):
        """
        Full or low-power mode.

        Step 1: Settings → Model → Performance wins if it's Full or Low power;
                on Automatic, the hardware's choice is used
        Step 2: apply the limits (fewer, shorter library passages)
        Step 3: on Automatic, say so in the chat when the choice changes
                (not every start — only when it differs from last time)
        """
        cfg = self.config
        cfg.hardware_summary, cfg.power_reason = summary, why
        # Step 1
        chosen = cfg.power_mode if cfg.power_mode in ("full", "low") else auto_choice
        cfg.low_power_active = chosen == "low"
        # Step 2
        self._apply_power_limits()
        # Step 3
        if cfg.power_mode == "auto" and auto_choice != cfg.power_last:
            first_time = not cfg.power_last
            cfg.power_last = auto_choice
            cfg.save()
            if tell and (auto_choice == "low" or not first_time):
                note = (f"Low-power mode is on — {why}. Answers are kept leaner so they stay "
                        "quick. Settings → Model → Performance to change it."
                        if auto_choice == "low" else
                        f"Full mode is on — {why}. Settings → Model → Performance to change it.")
                self.chat_view.add_note(note)
                self._say(note, 12000)
                return
        # Step 4: full power on a guess (Ollama couldn't say where the models
        # are) is said every start, in the status line — never silently
        # (review, 2026-12-04). Replies' speed may still switch it (_gpu_measured)
        from core.app import hardware
        if tell and cfg.power_mode == "auto" and chosen == "full" and why.startswith(hardware.UNSURE):
            self._say(f"💡 Full power — {why}", 12000)

    def _battery_tick(self):
        """
        Battery saver (roadmap item 9), every minute:
          normal → low     low-power mode (leaner answers), said once
          → ai_off         the model is unloaded; guides, the map and the tools still work
          back to normal   plugged in (or charged 5 points over the line): the usual mode,
                           and the model starts again
        """
        from core.app import battery
        try:
            b = battery.read()
        except Exception:
            b = None
        cfg = self.config
        want = battery.saver_level(b, int(getattr(cfg, "battery_low_at", 30)),
                                   int(getattr(cfg, "battery_ai_off_at", 10)), self._battery_level,
                                   bool(getattr(cfg, "battery_saver", True)))
        if want == self._battery_level:
            return
        before, self._battery_level = self._battery_level, want
        pct = f"{b.percent}%" if b and b.percent is not None else "low"
        if want == "normal":
            chosen = cfg.power_mode if cfg.power_mode in ("full", "low") else (cfg.power_last or "full")
            cfg.low_power_active = chosen == "low"
            self._apply_power_limits()
            if before == "ai_off":
                self._check_ollama()                       # start the model again
            self._say("✓ Back on power — the usual mode again", 8000)
            return
        cfg.low_power_active = True
        self._apply_power_limits()
        if want == "low":
            note = (f"Battery at {pct} — low-power mode until you plug in (Settings → Model → Battery saver).")
        else:
            note = (f"Battery at {pct} — the AI is off to save what's left. Quick help's guides, the Map and "
                    "the Tools still work, and plain commands (\"how far is…\", \"log that…\") still do. "
                    "Plug in to turn it back on.")
            try:
                from core.ai import ollama_local
                ollama_local.stop()                        # unload the model: that's where the power goes
            except Exception:
                pass
        self.chat_view.add_note(note)
        self._say("⚠ " + note, 15000)

    def _apply_power_limits(self):
        """Library passages per answer: 2 shorter ones in low power, else as set."""
        low = getattr(self.config, "low_power_active", False)
        wanted = max(1, int(self.config.rag_results or 3))
        self.knowledge.prompt_passages = min(wanted, 2) if low else wanted
        self.knowledge.passage_words = 90 if low else 130

    def _start_background_init(self):
        """Initialize heavy components in background after UI shown."""
        keep_alive(getattr(self, "_init_worker", None))
        self._init_worker = InitWorker(
            self.knowledge,
            self.stt,
            self.config
        )
        self._init_worker.status_update.connect(
            lambda msg: self._say(msg, 0)
        )
        # When loading finishes, re-check Ollama so its warning isn't
        # replaced by "ready" while answers still can't be generated
        self._init_worker.finished.connect(self._check_ollama)
        self._init_worker.finished.connect(
            lambda: self.input_bar.set_voice_available(
                self.stt.available,
                self.stt.error if self.config.stt_enabled else "Voice input is off in Settings → Voice"))
        self._init_worker.start()

    def _load_tab(self, tab_id: str):
        """Load a tab into the chat view."""
        tab = self.tab_manager.get_tab(tab_id)
        if not tab:
            return

        self.tab_manager.set_active(tab_id)
        self.tab_bar.set_active(tab_id)

        # Messages tab — show P2P UI instead of chat view
        if tab_id == "messages":
            self._show_messages_panel()
            return

        # Library and Review are pages now (old saved sessions may open on them)
        if tab_id == "wikipedia":
            self._show_page("Library")
            return
        if tab_id == "review":
            self._open_sub("You", "review")
            return

        if getattr(self, "_page", None) != "Chat":
            self._show_page_frame("Chat")
        self._chat_stack.setCurrentWidget(self._chat_pane)
        self.chat_view.load_tab(tab)
        self._stop_editing()
        self.chats_panel.show()               # chat sections list their chats in the menu
        self.chats_panel.refresh(tab)
        self.input_bar.set_recall([m["content"] for m in tab.history if m.get("role") == "user"])

        # Medical tab warning
        if tab_id == "medical":
            self._say(
                "⚕ Medical — reference only. "
                "Always verify critical medical decisions with multiple sources.", 8000
            )

        self.setWindowTitle(f"{self.config.assistant_name or 'Prometheus'} — {tab.name}")

    # ── Message actions (⋯ menu / right-click) ─────────────────────────────

    def _on_message_action(self, action: str, msg: dict):
        """
        copy   → clipboard
        edit   → your message back in the box; sending replaces it and what followed
        retry  → drop the last reply and ask again
        delete → remove that one message
        """
        from PySide6.QtWidgets import QApplication
        tab = self.tab_manager.get_active_tab()
        if action == "copy":
            QApplication.clipboard().setText((msg or {}).get("content", ""))
            self._say("Copied", 2000)
            return
        if not tab or msg is None:
            return
        if self._generating:
            self._say("Wait for the reply to finish (or press Esc to stop it)", 4000)
            return
        idx = next((i for i, m in enumerate(tab.history) if m is msg), None)
        if idx is None:
            return

        if action == "edit":
            self._editing_msg = msg
            self.input_bar.set_text(msg["content"])
            self.input_bar.set_editing(True)
            self.input_bar.focus_input()

        elif action == "delete":
            del tab.history[idx]
            tab.forget_summary_from(idx)
            if getattr(self, "_editing_msg", None) is msg:
                self._stop_editing()
            self.tab_manager.save()
            self.chat_view.load_tab(tab)
            self.input_bar.set_recall([m["content"] for m in tab.history if m.get("role") == "user"])

        elif action == "retry":
            # Only the last reply, and only if a question came before it
            if idx != len(tab.history) - 1 or idx == 0 or tab.history[idx - 1].get("role") != "user":
                return
            question = tab.history[idx - 1]["content"]
            del tab.history[idx]
            tab.forget_summary_from(idx)
            self.tab_manager.save()
            self.chat_view.load_tab(tab)
            self._generate_response(tab, question)

    # ── Chats ──────────────────────────────────────────────────────────────

    def _toggle_chats(self):
        """Fold or open the Chat page's chat list (the rail stays)."""
        if self.nav.column.isHidden():
            self.nav.show_section(self.tab_manager.active_tab_id)
            self.chats_panel.refresh(self.tab_manager.get_active_tab())
        else:
            self.nav.fold()

    def _after_chat_change(self, tab):
        self.tab_manager.save()
        self.chat_view.load_tab(tab)
        self._stop_editing()
        self.input_bar.set_recall([m["content"] for m in tab.history if m.get("role") == "user"])
        self.chats_panel.refresh(tab)
        self.input_bar.focus_input()

    def _busy(self) -> bool:
        if self._generating:
            self._say("Wait for the reply to finish (or press Esc to stop it)", 4000)
        return self._generating

    def _new_chat(self):
        tab = self.tab_manager.get_active_tab()
        if not tab or self._busy():
            return
        tab.new_chat()
        self._after_chat_change(tab)

    def _open_chat(self, chat_id: str):
        tab = self.tab_manager.get_active_tab()
        if not tab or self._busy():
            return
        if tab.open_chat(chat_id):
            self._after_chat_change(tab)

    def _delete_chat(self, chat_id: str):
        tab = self.tab_manager.get_active_tab()
        if not tab or self._busy():
            return
        title = next((c["title"] for c in tab.all_chats() if c["id"] == chat_id), "this chat")
        from ui.layout_helpers import confirm_danger
        if not confirm_danger(self, "Delete chat", f"Delete \u201c{title}\u201d? This can't be undone.",
                              "Delete chat"):
            return
        tab.delete_chat(chat_id)
        self._after_chat_change(tab)

    def _rename_chat(self, chat_id: str, current: str):
        from PySide6.QtWidgets import QInputDialog
        tab = self.tab_manager.get_active_tab()
        if not tab:
            return
        title, ok = QInputDialog.getText(self, "Rename chat", "Name:", text=current)
        if ok:
            tab.rename_chat(chat_id, title)
            self.tab_manager.save()
            self.chats_panel.refresh(tab)

    def _stop_editing(self):
        self._editing_msg = None
        self.input_bar.set_editing(False)

    # ── The library mind map's data ───────────────────────────────────────

    def _library_tree(self):
        """Sections → folders → books, plus your notes, documents and Wikipedia."""
        from core.library import library_map, obsidian, titles, wiki_lookup
        from core.you.tabs import CROSS_TAB_DOMAINS
        index = getattr(self.knowledge, "index", None)
        counts = library_map.book_counts(
            index.path if index is not None and index.ready() else None,
            getattr(self.knowledge, "_fallback_chunks", None))
        from core.library.trash import hidden_books
        hidden = hidden_books()                  # books in the Trash aren't on the map
        counts = {k: n for k, n in counts.items() if k not in hidden}
        try:
            from ui.dialogs.doc_context import PersonalDocIndex
            docs = [d.get("original_name", "") for d in PersonalDocIndex().all_docs()]
        except Exception:
            docs = []
        # Their Obsidian vault as it's laid out: folders, notes, headings, links
        notes = library_map.notes_tree(obsidian.own_notes(), obsidian.vault_path())
        # The study shelf: one branch per subject studied (Library › Study a topic)
        try:
            from core.library import study
            subjects = study.subject_of_notes()
        except Exception:
            subjects = {}
        return library_map.build(self.tab_manager.tabs, counts, titles.title_for, notes,
                                 docs, wiki_lookup.article_count(), CROSS_TAB_DOMAINS, subjects)

    def _trash_changed(self, books_deleted: bool, ingest_args=None):
        """
        Something went in or out of the Library's Trash.
        Step 1: notes moved: the next search lists the vault again
        Step 2: books deleted for good: ingest --tidy takes their passages out
                of the index (until then they're hidden), then the index reopens
        """
        from core.library import obsidian
        obsidian.relist_notes()
        if not books_deleted:
            return
        try:
            from core.library import study
            study.forget_missing()               # study notes thrown away: out of Study's records too
        except Exception:
            pass
        from ui.panels.import_bar import IngestRunner
        if getattr(self, "_tidy_runner", None) is not None and self._tidy_runner.running():
            return
        self._tidy_runner = IngestRunner(self)
        self._tidy_runner.done.connect(self._trash_tidied)
        self._tidy_runner.start(ingest_args or ["--tidy"])

    def _trash_tidied(self, ok: bool, code: int):
        if ok:
            self._reopen_index()
            from core.library.trash import Trash
            from core.library import library_map
            index = getattr(self.knowledge, "index", None)
            if index is not None and index.ready():
                Trash().tidied(set(library_map.book_counts(index.path)))
        else:
            self._say(f"⚠ Taking the deleted books out of the index didn't finish (code {code}) — "
                      "they stay hidden; it's tried again next time", 10000)

    def _library_chapters(self, node):
        """A book's headings, read from its passages in the library index."""
        from core.library import library_map
        import sqlite3
        index = getattr(self.knowledge, "index", None)
        if index is None or not index.ready():
            return []
        try:
            db = sqlite3.connect(f"file:{index.path}?mode=ro", uri=True)
            texts = [r[0] for r in db.execute("SELECT content FROM passages WHERE source = ? LIMIT 600",
                                              (node.data.get("source", ""),))]
            db.close()
        except sqlite3.Error:
            return []
        return library_map.chapters(texts)

    def _library_used(self, title):
        from core.library import library_map
        return library_map.used_in(self.tab_manager, title)

    def _open_chat_in(self, tab_id: str, chat_id: str):
        """A chat picked on the mind map: open its section, then the chat."""
        self._load_tab(tab_id)
        self.tab_bar.set_active(tab_id)
        self._open_chat(chat_id)

    def _on_review_changed(self, waiting: int = -1):
        """How many are waiting: a dot on the You page, the number beside
        Review in its bar; accepted facts reach the side panel."""
        from core.you import claims
        if waiting < 0:
            waiting = claims.pending_count()
        btn = self._page_btns.get("You")
        if btn is not None:
            btn.dot = waiting > 0
            btn.setToolTip(f"You — {waiting} waiting in Review" if waiting else "You")
            btn.update()
        bar = self._bars.get("You")
        if bar is not None:
            bar.set_words("review", f"Review ({waiting})" if waiting else "Review")
        self.sidebar.refresh()

    def _ask_about_article(self, title: str):
        """'Ask about this' in the Library → the chat section, asking about it."""
        if not title or self._generating:
            return
        self._load_tab("prometheus")
        self._on_send(f"Tell me about {title}")

    def _add_books(self):
        """Library › Add books: pick files; they go through the page's import bar."""
        self._show_page("Library")
        self._open_sub("Library", "search")
        self._library_widget.importer.choose(self)

    def _studied(self, notes: int):
        """Study notes are in the library: searchable now (the mind map shows them next time it's built)."""
        self._reopen_index()
        self._say(f"✓ {notes} study note{'s' if notes != 1 else ''} added to the library", 8000)

    def _reopen_index(self):
        """New passages are in: re-open the word index so they're searchable straight away."""
        try:
            self.knowledge.index.close()
            self.knowledge.ensure_index()
        except Exception:
            pass

    def _books_added(self, count: int):
        self._reopen_index()
        self._say(f"✓ {count} book{'s' if count != 1 else ''} added to the library", 8000)

    def _ask_in_section(self, tab_id: str, question: str):
        """A tool hands a question to a chat section (Planting → Farming)."""
        if self._generating or not question:
            return
        tab = self.tab_manager.get_tab(tab_id)
        self._load_tab(tab.id if tab else "prometheus")
        self._on_send(question)

    def _ask_about_passage(self, domain: str, subject: str):
        """'Ask about this' on a book result → the section that reads that folder."""
        if not subject or self._generating:
            return
        # Step 1: a section that reads that folder; Step 2: one that reads a folder
        # of the same family ("plants" → "plants_temperate"); else the chat
        def reads(t, exact):
            ds = [] if t.id == "wikipedia" else (getattr(t, "domains", None) or [])
            return domain in ds if exact else any(d.startswith(domain) or domain.startswith(d.split("_")[0])
                                                  for d in ds)
        tab = next((t for t in self.tab_manager.tabs if reads(t, True)), None) or \
            next((t for t in self.tab_manager.tabs if reads(t, False)), None)
        self._load_tab(tab.id if tab else "prometheus")
        self._on_send(subject if len(subject.split()) > 3 else f"Tell me about {subject}")

    def _show_messages_panel(self):
        """Show P2P messages panel instead of chat view."""
        if not hasattr(self, '_messages_widget'):
            self._messages_widget = MessagesWidget(self.p2p)
            self._pages.addWidget(self._messages_widget)
        self._pages.setCurrentWidget(self._messages_widget)
        self.setWindowTitle("Prometheus — Messages")

        # Update P2P name if user has set their name
        name = self.memory.data["user"].get("name")
        if name:
            self.p2p.identity.set_name(name)

    def _on_tab_selected(self, tab_id: str):
        if self._generating:
            self.tab_bar.set_active(self.tab_manager.active_tab_id)
            return  # Don't switch while generating
        self._load_tab(tab_id)

    def _on_remove_tab(self, tab_id: str):
        """A section the user added → asked first, then gone with its chats."""
        tab = self.tab_manager.get_tab(tab_id)
        if not tab or not tab.custom or self._generating:
            return
        from ui.layout_helpers import confirm_danger
        chats = len([c for c in tab.chats if c.get("history")]) + (1 if tab.history else 0)
        what = f" and its {chats} chat{'s' if chats != 1 else ''}" if chats else ""
        if not confirm_danger(self, "Delete section",
                              f"Delete the section \u201c{tab.name}\u201d{what}? This can't be undone.",
                              "Delete section"):
            return
        was_open = self.tab_manager.active_tab_id == tab_id
        self.tab_manager.remove_custom_tab(tab_id)
        self.tab_bar.refresh()
        if was_open:
            self._load_tab(self.tab_manager.active_tab_id)
        self._say(f"✓ Deleted {tab.name}", 4000)

    def _on_change_tab_icon(self, tab_id: str):
        """A section you added → pick another icon for it."""
        from ui.chat.icon_picker import ChangeIconDialog
        tab = self.tab_manager.get_tab(tab_id)
        if not tab or not tab.custom:
            return
        dlg = ChangeIconDialog(tab.name, icons_name(tab), self)
        if dlg.exec() and dlg.chosen():
            self.tab_manager.set_custom_icon(tab_id, dlg.chosen())
            self.tab_bar.refresh()

    def _on_rename_tab(self, tab_id: str):
        from PySide6.QtWidgets import QInputDialog
        tab = self.tab_manager.get_tab(tab_id)
        if not tab or not tab.custom:
            return
        name, ok = QInputDialog.getText(self, "Rename section", "Name:", text=tab.name)
        if ok and name.strip():
            self.tab_manager.rename_custom_tab(tab_id, name.strip())
            self.tab_bar.refresh()
            if self.tab_manager.active_tab_id == tab_id:
                self.setWindowTitle(f"Prometheus — {name.strip()}")

    def _on_add_tab(self):
        dialog = NewTabDialog(self)
        if dialog.exec() == QDialog.Accepted:
            name, icon, description = dialog.get_values()
            if name:
                tab = self.tab_manager.add_custom_tab(name, icon, description)
                self.tab_bar.refresh()
                self._load_tab(tab.id)

    def _on_send(self, text: str):
        if not text.strip() or self._generating:
            return
        if self._hub_busy():
            # One answer at a time: the phone's question is on the models now
            self._say("⚠ Answering the phone's question — send again in a moment (your words are kept)", 6000)
            return
        # The chat comes first: reading up on gaps stops after the page it's on
        import time as _time
        self._last_sent_at = _time.time()
        if getattr(self, "_gap_filler", None) is not None and self._gap_filler.busy():
            self._gap_filler.stop()

        tab = self.tab_manager.get_active_tab()
        if not tab:
            return

        # Sending an edited message: the conversation continues from there —
        # the original message and everything after it are replaced
        editing = getattr(self, "_editing_msg", None)
        if editing is not None:
            idx = next((i for i, m in enumerate(tab.history) if m is editing), None)
            if idx is not None:
                del tab.history[idx:]
                tab.forget_summary_from(idx)
                self.chat_view.load_tab(tab)
            self._stop_editing()

        # Check domain isolation — suggest redirect if query belongs elsewhere
        redirect = suggest_redirect(text, tab.id)
        if redirect and redirect != tab.id:
            redirect_tab = self.tab_manager.get_tab(redirect)
            if redirect_tab:
                self._say(
                    f"💡 This looks like a {redirect_tab.name} "
                    f"question — that section may answer it better.", 6000
                )

        # Check for tab suggestion (existing fuzzy match)
        suggested = self.tab_manager.suggest_tab(text)
        if (suggested != tab.id and
                suggested != "prometheus" and
                not self._generating):
            self._maybe_suggest_tab(text, suggested)

        # Learn what they say about themselves ("my sister Kate", "I live in
        # Cork") — shown briefly so nothing is learned silently
        from core.you.profile import learn
        # (shown once the reply is done, so the "thinking" status doesn't hide it)
        learned = learn(text, self.memory)
        self._last_user_text = text           # for the model's own look, after the reply
        self._learned_note = ("To confirm in Review: " + "; ".join(learned)) if learned else ""
        if learned:
            self._on_review_changed()

        # Add user message
        tab.add_message("user", text)
        self.chat_view.add_message("user", text)
        self.chat_view.attach_last(tab.history[-1])
        self.input_bar.remember_sent(text)
        self.tab_manager.save()
        self.chats_panel.refresh(tab)

        # Clear input
        self.input_bar.clear_input()

        # Generate response
        self._generate_response(tab, text)

    def _maybe_suggest_tab(self, text: str, suggested_id: str):
        """Show subtle tab suggestion (non-blocking)."""
        suggested_tab = self.tab_manager.get_tab(suggested_id)
        if suggested_tab:
            self._say(
                f"💡 This might fit better in {suggested_tab.name}",
                4000
            )

    def _generate_response(self, tab: Tab, user_input: str):
        """
        Entry point for every query.
        Routes the intent, then forks:
          Training Path  — deductive tabs, explain/assess intents (derive it)
          Knowledge Path — everything else (look it up, 11 steps)
        """
        self.tts.begin_reply()
        self._reply_text = ""
        self._generating = True
        self._generation_id += 1
        self.input_bar.set_generating(True)
        self.tts.stop()

        try:
            # ── Start trace ────────────────────────────────────────────────
            trace = tracer.start(user_input, tab.id)

            # ── Intent routing ─────────────────────────────────────────────
            routing_plan = self.pipeline.route(user_input, tab.id, trace, tab=tab)

            # ── Fork ───────────────────────────────────────────────────────
            # A plain command for the app itself ("how far is …", "take note that
            # John's …", "log that …", "what's 12 x 7") — done at once, no model
            if not routing_plan.is_crisis and self._try_app_tool(tab, user_input, trace):
                return
            # Battery saver: the AI is off — say so (plain commands still worked above)
            if getattr(self, "_battery_level", "normal") == "ai_off":
                text = ("The AI is off to save the battery. Guides (Quick help), the Map and the Tools still "
                        "work, and so do plain commands like \"how far is…\" or \"log that…\". Plug in to "
                        "turn it back on.")
                self.chat_view.start_assistant_message()
                self._on_token(text)
                self.chat_view.finish_assistant_message(**self._finish_trace(text, tab))
                tab.add_message("assistant", text)
                self.tab_manager.save()
                self._end_generation()
                return
            # An app or a game asked for ("make a simple game of snake"): written,
            # checked, tried, reviewed, then run beside the chat (core/apps.py)
            if self._wants_app(tab, user_input, routing_plan):
                self._run_app_path(tab, user_input, trace)
            # Code first, but only when asked (the </> button or a plain
            # "calculate / simulate / write a script / a .csv") and allowed
            elif self._wants_sandbox(user_input, routing_plan):
                self._run_code_path(tab, user_input, routing_plan, trace)
            elif routing_plan.use_training_path:
                self._run_training_path(tab, user_input, routing_plan, trace)
            else:
                self._run_knowledge_path(tab, user_input, routing_plan, trace)

        except Exception as e:
            # Never leave the input locked if something above throws
            self._end_generation()
            self.chat_view.add_error(f"Something went wrong preparing the answer: {e}")

    # ── Training Path ──────────────────────────────────────────────────────

    def _run_training_path(self, tab: Tab, user_input: str, routing_plan, trace):
        """Derive from first principles on a worker thread (never block Qt)."""
        trace.path = "training"
        gen_id = self._generation_id

        # Show what it's working on (cheap keyword match — no model call)
        concept = self.training_engine.get_concept_or_request(user_input, tab.id)
        if concept:
            self.chat_view.show_researching(f"Researching {concept['name']}")

        keep_alive(getattr(self, "_training_worker", None))
        self._training_worker = TrainingWorker(self.training_engine, user_input, tab.id)
        self._training_worker.progress.connect(
            lambda text: self.chat_view.show_researching(text)
            if gen_id == self._generation_id else None
        )
        self._training_worker.derivation_done.connect(
            lambda result: self._on_derivation_done(gen_id, tab, result)
        )
        self._training_worker.fallback_requested.connect(
            lambda result: self._on_training_fallback(gen_id, tab, user_input, routing_plan, trace, result)
        )
        self._training_worker.derivation_error.connect(
            lambda err: self._on_training_fallback(
                gen_id, tab, user_input, routing_plan, trace,
                {"status": "ERROR", "reason": f"Couldn't work it out ({err})."})
        )
        self._training_worker.start()

    def _on_derivation_done(self, gen_id: int, tab: Tab, result: dict):
        if gen_id != self._generation_id:
            return   # stopped or superseded
        trace = tracer.get_current()
        if trace:
            trace.training_status  = result.get("status", "")
            trace.training_concept = result.get("concept_id", "")
            trace.gate_mode        = "direct"

        text = result.get("text", "")
        self.chat_view.hide_researching()
        self.chat_view.start_assistant_message()
        self._on_token(text)          # records speak-start and feeds the voice
        self.tts.flush()

        timing = self._finish_trace(text, tab)
        self.chat_view.finish_assistant_message(**timing)
        tab.add_message("assistant", text)
        self.chat_view.attach_last(tab.history[-1])
        self.tab_manager.save()

        # No verdict asked — the engine's own three-way check already set trust
        self._end_generation()

    def _on_training_fallback(self, gen_id: int, tab: Tab, user_input: str,
                              routing_plan, trace, result: dict):
        """Derivation not possible — answer from the library instead."""
        if gen_id != self._generation_id:
            return
        trace.path = "knowledge"
        trace.training_status = f"fallback: {result.get('status', '')}"
        self.chat_view.hide_researching()
        note = self.pipeline.training_fallback_note(result)
        if note:
            # Shown in the chat so it isn't lost when the status bar updates
            self.chat_view.add_note(note)
        try:
            self._run_knowledge_path(tab, user_input, routing_plan, trace)
        except Exception as e:
            self._end_generation()
            self.chat_view.add_error(f"Something went wrong preparing the answer: {e}")

    # ── Knowledge Path ─────────────────────────────────────────────────────

    def _run_knowledge_path(self, tab: Tab, user_input: str, routing_plan, trace):
        """
        The Knowledge Path. Steps 2–10 run in core/answers/pipeline.py (shared with
        Android); this method only handles the UI and step 11 (streaming).
        """
        # Steps 2–10 run in the background (with two models they include the
        # speaker's library request and the librarian's facts); a late result
        # from a stopped query is ignored
        from ui.workers import PrepareWorker
        gen = self._generation_id
        keep_alive(getattr(self, "_prepare_worker", None))      # an earlier one still going: keep it
        self._prepare_worker = PrepareWorker(self.pipeline, tab, user_input, routing_plan, trace)
        self._prepare_worker.progress.connect(
            lambda text: gen == self._generation_id and self.chat_view.show_researching(text))
        self._prepare_worker.prepared.connect(
            lambda prepared: gen == self._generation_id and self._answer_prepared(tab, prepared, trace))
        self._prepare_worker.failed.connect(
            lambda err: gen == self._generation_id and self._on_error(err))
        self._prepare_worker.start()

    # ── The AI using the app (core/ai/app_tools.py) ───────────────────────────

    def _app_context(self):
        from core.ai.app_tools import AppContext
        from core.app.waypoints import Waypoints
        from core.you.journal import Journal
        from core.you.people import People
        u = self.memory.data["user"]
        return AppContext(where=self._my_point, map_engine=getattr(self, "map_engine", None),
                          people=People(), journal=Journal(), waypoints=Waypoints(),
                          day=lambda: u.get("day_count", 0), place=lambda: u.get("location_estimate") or "",
                          weather=self._weather_words)

    def _try_app_tool(self, tab: Tab, user_input: str, trace) -> bool:
        """
        Step 1: does a fixed pattern recognise it? (No → the normal answer.)
        Step 2: the reply goes in the chat (and the voice) like any other.
        Step 3: Undo / the offered button under it; anything saved refreshes its page.
        """
        from core.ai import app_tools
        result = app_tools.handle(user_input, self._app_context())
        if result is None:
            return False
        trace.path = f"app tool: {result.kind}"
        self._answer_media = ([], [], [])
        self.chat_view.start_assistant_message()
        self._on_token(result.reply)
        self.tts.flush()
        timing = self._finish_trace(result.reply, tab)
        self.chat_view.finish_assistant_message(**timing)
        tab.add_message("assistant", result.reply)
        tab.history[-1]["tool"] = result.kind
        self.chat_view.attach_last(tab.history[-1])
        if result.undo or result.offer:
            from ui.chat.action_row import ActionRow
            row = ActionRow(result)
            row.offered.connect(lambda new: self._app_tool_changed(new.kind))
            self.chat_view.add_card(row)
        if result.wrote:
            self._app_tool_changed(result.kind)
        self.tab_manager.save()
        self._end_generation()
        return True

    def _show_rota_if_group(self):
        """You › Rota only once there's a group: two or more people cards (roadmap item 12)."""
        bar = getattr(self, "_you_bar", None)
        btn = bar.button("rota") if bar is not None else None
        if btn is None:
            return
        try:
            from core.you.people import People
            btn.setVisible(People().count() >= 2)
        except Exception:
            btn.setVisible(False)

    def _app_tool_changed(self, kind: str):
        """Something was saved: the page showing it reads it again when next shown."""
        if kind == "person":
            self._show_rota_if_group()
        key = {"person": "people", "journal": "journal"}.get(kind)
        page = getattr(self, "_you_widgets", {}).get(key) if key else None
        if page is not None and hasattr(page, "refresh"):
            page.refresh()
        if kind == "waypoint" and getattr(self, "_map_widget", None) is not None:
            try:
                self._map_widget.refresh_overlays()
            except Exception:
                pass

    # ── Phone and Hub (core/hub, ui/hub_link.py) ────────────────────────────

    def _apply_hub(self):
        """
        Step 1: Settings › Phone and Hub says on → start the server (again, if its
                settings changed); off → stop it.
        Step 2: the header badge, the walkie-talkie in the rail, the line in Settings.
        """
        c = self.config
        wanted = (c.hub_on, int(c.hub_port or 8080), c.hub_ai, c.hub_token)
        if wanted == getattr(self, "_hub_wanted", None):
            return
        self._hub_wanted = wanted
        if self._hub is None and c.hub_on:
            from ui.hub_link import HubHost
            self._hub = HubHost(self)
            self._hub.message.connect(self._hub_message)
            self._hub.presence.connect(self._hub_presence)
            self._hub.typing.connect(lambda name: self._walkie_view is not None
                                     and self._walkie_view.they_are_typing(name))
            self._hub.asked.connect(self._hub_asked)
            self._hub.token.connect(self._hub_token)
            self._hub.note.connect(self._hub_note)
            self._hub.answered.connect(self._hub_answered)
        why = ""
        if c.hub_on:
            why = self._hub.start(c)
            self._hub_wanted = (c.hub_on, int(c.hub_port or 8080), c.hub_ai, c.hub_token)   # (token made)
            if why:
                self._say(f"⚠ The Hub didn't start: {why}", 10000)
            else:
                from core.hub import net
                self._say(f"✓ Hub on — on the phone, use {net.best_address()}"
                          + (f" port {c.hub_port}" if int(c.hub_port or 8080) != 8080 else ""), 8000)
                self._warn_if_public()
        elif self._hub is not None:
            self._hub.stop()
        on = bool(self._hub and self._hub.running)
        self._hub_why = why
        self.nav.show_walkie(on)
        self._show_hub_badge()
        self._tell_settings_hub()
        if not on and self._chat_stack.currentWidget() is self._walkie_view:
            self._load_tab(self.tab_manager.active_tab_id)

    def _warn_if_public(self):
        """Windows calls this network Public → the phone may be kept out: say it once a start."""
        from ui.dialogs.settings_dialog import _PublicCheck
        from ui.threads import keep_alive
        keep_alive(getattr(self, "_public_job", None))
        self._public_job = _PublicCheck()
        self._public_job.found.connect(lambda public: public and self._say(
            f"⚠ Windows calls \u201c{public[0]['name'] or 'this network'}\u201d a Public network — the phone "
            "may not reach the Hub on it. Settings › Phone and Hub › Make it Private.", 15000))
        self._public_job.start()

    def _tell_settings_hub(self):
        """Settings › Phone and Hub: running or not (and why), and the token in use."""
        page = getattr(self, "_settings_page", None)
        if page is None or not hasattr(page, "hub_status"):
            return
        on = bool(self._hub and self._hub.running)
        why = getattr(self, "_hub_why", "")
        page.hub_status.setText("Running." if on else (f"Not running: {why}" if why else "Off."))
        token = self.config.hub_token
        if token and page._hub_token.text() != token:
            page._hub_token.setText(token)

    def _hub_busy(self) -> bool:
        return bool(self._hub and self._hub.running and self._hub.busy())

    def _show_hub_badge(self):
        """Header: a radio, lit while the phone is there (the words stay neutral)."""
        on = bool(self._hub and self._hub.running)
        self._hub_badge.setVisible(on)
        if not on:
            return
        from ui import icons
        here = self._hub.phone_here
        icons.label(self._hub_icon, "radio", "confirm" if here else "text_faint", "button")
        self._hub_words.setText("Hub · phone connected" if here else "Hub · no phone yet")
        self._hub_badge.setToolTip("Settings › Phone and Hub")

    def _show_walkie(self):
        """Chat › Walkie-talkie: texting with the phone, the AI off."""
        if self._walkie_view is None:
            from ui.chat.walkie_view import WalkieView
            self._walkie_view = WalkieView("hub", self._walkie_name())
            self._walkie_view.send.connect(self._walkie_send)
            self._walkie_view.typing.connect(lambda: self._hub is not None
                                             and self._hub.i_am_typing(self._walkie_name()))
            self._chat_stack.addWidget(self._walkie_view)
        if getattr(self, "_page", None) != "Chat":
            self._show_page_frame("Chat")
        self._chat_stack.setCurrentWidget(self._walkie_view)
        self._walkie_view.set_name(self._walkie_name())
        self._walkie_view.spinner_style = getattr(self.config, "walkie_spinner", "loop")
        if self._hub is not None:
            self._walkie_view.show_messages(self._hub.messages())
            self._walkie_view.set_status("Phone connected" if self._hub.phone_here else "No phone yet")
        self.nav.set_walkie_dot(False)
        self._walkie_view.box.setFocus()

    def _walkie_send(self, text: str):
        if not (self._hub and self._hub.running):
            self._say("⚠ The Hub is off — Settings › Phone and Hub", 6000)
            return
        item = self._hub.send(text, self._walkie_name())
        self._walkie_view.show_messages([item])

    def _walkie_name(self) -> str:
        """The name in front of your walkie-talkie lines: yours (Settings › About you), else "hub"."""
        name = (self.memory.data.get("user", {}).get("name") or "").strip()
        return name.split()[0].lower() if name else "hub"

    def _hub_message(self, item: dict):
        """Walkie-talkie from the phone: on the page if it's open, else a dot and a line."""
        showing = self._walkie_view is not None and self._chat_stack.currentWidget() is self._walkie_view \
            and getattr(self, "_page", None) == "Chat"
        if self._walkie_view is not None:
            # On screen: it types itself out in front of you; off screen: all there when you look
            self._walkie_view.show_messages([item], animate=showing)
        if not showing:
            self.nav.set_walkie_dot(True)
            self._say(f"[{item.get('name') or 'phone'}]> {item['text'][:120]}", 8000)

    def _hub_presence(self, here: bool, address: str):
        self._show_hub_badge()
        if self._walkie_view is not None:
            self._walkie_view.set_status("Phone connected" if here else "No phone yet")
        self._say(("✓ Phone connected" if here else "⚠ Phone disconnected") + (f" ({address})" if address else ""),
                  6000)

    def _hub_asked(self, section: str, chat_id: str, text: str):
        """The phone asked: live here if that chat is the one on screen, else a line."""
        tab = self.tab_manager.get_tab(section)
        on_screen = (getattr(self, "_page", None) == "Chat"
                     and self._chat_stack.currentWidget() is self._chat_pane
                     and tab is not None and self.tab_manager.active_tab_id == section
                     and tab.chat_id == chat_id)
        if on_screen:
            self._hub_live = (section, chat_id)
            self.chat_view.add_message("user", text)
            self.chat_view.attach_last(tab.history[-1])
            self.chat_view.start_assistant_message()
        else:
            self._hub_live = None
            name = tab.name if tab else section
            self._say(f"Phone, in {name}: {text[:100]}", 8000)

    def _hub_token(self, t: str):
        if self._hub_live:
            self.chat_view.append_token(t)

    def _hub_note(self, t: str):
        if self._hub_live:
            self.chat_view.show_researching(t)

    def _hub_answered(self, answer):
        if self._hub_live:
            tab = self.tab_manager.get_tab(self._hub_live[0])
            self.chat_view.hide_researching()
            self.chat_view.finish_assistant_message()
            if tab is not None and tab.history:
                self.chat_view.attach_last(tab.history[-1])
            self._hub_live = None
        active = self.tab_manager.get_active_tab()
        if active is not None and active.id == answer.section:
            self.chats_panel.refresh(active)        # the phone's chat in the list

    # ── The sandboxed code interpreter (core/sandbox.py) ──────────────────────

    def _wants_sandbox(self, user_input: str, routing_plan) -> bool:
        """By request only: allowed in Settings, and the </> button is on or the
        message plainly asks for something computed. Never in an emergency or a crisis."""
        if not getattr(self.config, "sandbox_enabled", False) or getattr(self, "_skip_code", False):
            return False
        if routing_plan.is_crisis or getattr(routing_plan.intent, "value", "") == "emergency":
            return False
        from core import sandbox
        return self.input_bar.code_mode() or sandbox.wants_code(user_input)

    # ── Apps it writes (core/apps.py, ui/panels/app_panel.py) ──────────────

    def _last_app(self, tab) -> dict:
        """The app made in the last few messages of this chat ({} if none)."""
        for m in reversed(tab.history[-6:-1]):
            if m.get("role") == "assistant" and m.get("app"):
                return m["app"]
        return {}

    def _wants_app(self, tab, user_input: str, routing_plan) -> bool:
        if routing_plan.is_crisis or getattr(routing_plan.intent, "value", "") == "emergency":
            return False
        from core import apps
        return apps.wants_app(user_input) or apps.wants_change(user_input, self._last_app(tab))

    def _run_app_path(self, tab: Tab, user_input: str, trace):
        """
        Step 1: AppWriter (thread): written, checked, tried, reviewed (core/apps.make)
        Step 2: _app_made: kept in memory/custom_tools/<name>/, running in the right
                bar, a short reply saying how to use it — or why it isn't running
        """
        from core import apps
        from ui.panels.app_panel import AppWriter
        trace.path = "app"
        gen = self._generation_id
        last = self._last_app(tab)
        earlier = ""
        # A change to the app just made ("make it faster", "add a score") — not a new one
        if last and (not apps.wants_app(user_input) or apps.about_last(user_input)):
            tool = apps.get(last.get("slug", ""))
            earlier = tool.code() if tool else ""
        self.chat_view.show_researching("Writing the app")
        keep_alive(getattr(self, "_app_writer", None))
        self._app_writer = AppWriter(self.llm, self.config, user_input, earlier)
        self._app_writer.progress.connect(lambda t: gen == self._generation_id and self.chat_view.show_researching(t))
        self._app_writer.done.connect(
            lambda made: gen == self._generation_id and self._app_made(tab, user_input, trace, made,
                                                                       last.get("slug", "") if earlier else ""))
        self._app_writer.start()

    def _app_made(self, tab, user_input, trace, made, slug: str = ""):
        from core import apps
        self.chat_view.hide_researching()
        trace.response_text = "; ".join(made.steps)[:600]
        record = None
        if made.ok:
            tool = apps.save(made.title, made.how, made.code, asked=user_input, slug=slug)
            self._open_app(tool)
            checked = {"safe": " It passed the safety check.", "unknown": ""}.get(made.review, "")
            missing = (" Not done yet: " + "; ".join(made.missing) + " — ask again and I'll add "
                       + ("it." if len(made.missing) == 1 else "them.")) if made.missing else ""
            text = (f"{'Changed' if slug else 'Made'} **{made.title}** — it's running on the right. "
                    f"{made.how}{checked}{missing} Press *Install as tool* to keep it on the Tools page.").strip()
            record = {"slug": tool.slug, "title": made.title}
        else:
            text = (f"I wrote it, but it isn't running: {made.problem.splitlines()[0][:300] if made.problem else 'no code came back'}. "
                    "Ask again, maybe a simpler version, and I'll have another go.")
        self.chat_view.start_assistant_message()
        self._on_token(text)
        self.tts.flush()
        self.chat_view.finish_assistant_message(**self._finish_trace(text, tab))
        tab.add_message("assistant", text)
        if record:
            tab.history[-1]["app"] = record
            self.chat_view.add_app_row(record)
        if made.code and not made.ok:
            tab.history[-1]["code"] = {"code": made.code, "output": made.problem[:500]}
        self.chat_view.attach_last(tab.history[-1])
        self.tab_manager.save()
        self._end_generation()

    def _open_app(self, tool):
        """Beside the chat: the panel gets a third of the width."""
        self.app_panel.open(tool)
        if getattr(self, "_page", "Chat") == "Chat":
            self.app_panel.show()
            sizes = self.splitter.sizes()
            total = sum(sizes)
            want = max(360, total // 3)
            if sizes[1] < 300:
                self.splitter.setSizes([max(300, sizes[0] - want), want, sizes[2]])

    def _app_closed(self):
        self.app_panel.hide()

    def _open_app_slug(self, slug: str):
        """"Open <app>" under the reply that made it: back in the right bar."""
        from core import apps
        tool = apps.get(slug)
        if tool is None:
            self._say("⚠ That app isn't kept any more (only the newest 20 not installed are)", 6000)
            return
        if self.app_panel.has_app() and self.app_panel.tool.slug == slug and self.app_panel.isVisible():
            return
        self._open_app(tool)

    def _app_installed(self, slug: str, on: bool):
        self._fill_tools_bar()
        self._say(("✓ On the Tools page now" if on else "Taken off the Tools page"), 5000)

    def _fill_tools_bar(self):
        """Tools › Your tools: the apps installed from chats."""
        bar = self._bars.get("Tools")
        if bar is None:
            return
        from core import apps
        bar.set_group("mine", "Your tools", [(f"app:{t.slug}", t.title, "app-window")
                                             for t in apps.tools(installed_only=True)], "one")

    def _run_code_path(self, tab: Tab, user_input: str, routing_plan, trace,
                       error: str = "", last_code: str = "", attempt: int = 1):
        """
        Step 1: the speaker writes a short program (CodeWriter).
        Step 2: the card shows it — Run code / Cancel (or runs by itself after
                1.5 s with "Run its code without asking").
        Step 3: SandboxWorker runs it; an error gets one fix (attempt 2).
        Step 4: the speaker answers from what it printed.
        """
        from core import sandbox
        from ui.workers import CodeWriter
        trace.path = "sandbox"
        gen = self._generation_id
        self.chat_view.show_researching("Writing the code" if attempt == 1 else "Fixing the code")
        # A file named in the message goes in as input.csv / input.json
        path, head = sandbox.find_input(user_input)
        question = user_input
        if path is not None:
            question += f"\n\n(The file is input{path.suffix.lower()} in the current folder. Its first lines:\n{head})"
        earlier = "\n".join(f"{m['role']}: {str(m.get('content', ''))[:400]}"
                             for m in tab.history[-5:-1] if m.get("role") in ("user", "assistant"))
        # A program from earlier in the chat: a follow-up ("now for 20 m") changes it
        # rather than starting again
        before = sandbox.last_program(tab.history[:-1])
        if before and not error:
            earlier += ("\n\nThe program you ran for them before:\n```python\n" + before["code"].strip()
                        + "\n```\nIt printed: " + (before.get("output") or "").strip()[:400]
                        + "\nIf they're following on from it, change that program rather than starting over.")
        keep_alive(getattr(self, "_code_writer", None))
        self._code_writer = CodeWriter(self.llm, question, earlier, tab.id, error, last_code)
        self._code_writer.written.connect(
            lambda why, code: gen == self._generation_id and self._code_written(
                tab, user_input, routing_plan, trace, attempt, why, code,
                {f"input{path.suffix.lower()}": str(path)} if path is not None else {}))
        self._code_writer.failed.connect(lambda err: gen == self._generation_id and self._on_error(err))
        self._code_writer.start()

    def _code_written(self, tab, user_input, routing_plan, trace, attempt, reasoning, code, inputs):
        from ui.chat.code_card import CodeCard
        self.chat_view.hide_researching()
        if not code.strip():
            self.chat_view.add_note("No program came back — answering without code.")
            self._answer_without_code(tab, user_input, routing_plan, trace)
            return
        who = (self.config.assistant_name or "Prometheus").strip()
        auto = bool(getattr(self.config, "sandbox_auto_run", False)) or attempt > 1
        from core import code_styles
        writer = getattr(self, "_code_writer", None)
        key = getattr(writer, "style_used", "") or self.config.code_style
        style = f"Style: {code_styles.get(key).name}" + (" (as you asked)" if getattr(writer, "style_asked", False)
                                                         else "")
        if key == "any":
            style = ""
        card = CodeCard(who, reasoning, code, auto_run=auto, attempt=attempt, style=style)
        self.chat_view.add_card(card)
        gen = self._generation_id
        self._code_job = dict(tab=tab, user_input=user_input, plan=routing_plan, trace=trace, gen=gen,
                              attempt=attempt, reasoning=reasoning, code=code, card=card, inputs=inputs)
        card.run_clicked.connect(lambda: self.run_sandboxed_code.emit(code))
        card.cancel_clicked.connect(lambda: gen == self._generation_id and self._code_cancelled())

    def _on_run_sandboxed_code(self, code: str):
        """The card's Run (the spec's run_sandboxed_code signal): run it off the UI thread."""
        from ui.workers import SandboxWorker
        job = getattr(self, "_code_job", None)
        if not job or job["code"] != code or job["gen"] != self._generation_id:
            return                                    # stopped (Esc) since the card appeared
        self.chat_view.show_researching("Running the code")
        keep_alive(getattr(self, "_sandbox_worker", None))
        self._sandbox_worker = SandboxWorker(code, job["inputs"])
        gen = job["gen"]
        self._sandbox_worker.done.connect(lambda r: gen == self._generation_id and self._code_ran(r))
        self._sandbox_worker.start()

    def _code_cancelled(self):
        job = self._code_job                            # (the card says "Not run — answering without code.")
        self._answer_without_code(job["tab"], job["user_input"], job["plan"], job["trace"])

    def _answer_without_code(self, tab, user_input, routing_plan, trace):
        """Back to the normal answer (the knowledge path), skipping the sandbox."""
        self._skip_code = True
        try:
            self._run_knowledge_path(tab, user_input, routing_plan, trace)
        finally:
            self._skip_code = False

    def _code_ran(self, result):
        from core.answers.decision_gate import ResponseMode
        from core.answers.pipeline import PreparedAnswer
        job = self._code_job
        self.chat_view.hide_researching()
        job["card"].show_result(result)
        tab, trace = job["tab"], job["trace"]
        # One fix: the error goes back to the speaker (not for network — that never works)
        if not result.ok and job["attempt"] == 1 and result.kind != "network":
            self._run_code_path(tab, job["user_input"], job["plan"], trace,
                                error=(result.says() + "\n" + result.error).strip(),
                                last_code=job["code"], attempt=2)
            return
        if not result.ok:
            text = f"I couldn't work that out with code — {result.says()}"
            self.chat_view.start_assistant_message()
            self._on_token(text)
            self.tts.flush()
            timing = self._finish_trace(text, tab)
            self.chat_view.finish_assistant_message(**timing)
            tab.add_message("assistant", text)
            self.chat_view.attach_last(tab.history[-1])
            self.tab_manager.save()
            self._end_generation()
            return
        # Step 4: answer from the output (the code itself stays in the card)
        system = (self.pipeline.companion_personality() if tab.id == "prometheus"
                  else self.pipeline._tab_system(tab))
        context = ("You worked this out by running a short program in a sandbox; they saw the code and "
                   "its output above.\n"
                   + (f"What it worked out: {job['reasoning']}\n" if job["reasoning"] else "")
                   + result.for_model()
                   + "\nAnswer their message from this output: the result with its units in a sentence or "
                     "two, and anything they should watch out for. Don't repeat the code.")
        self._code_record = {"reasoning": job["reasoning"], "code": job["code"],
                             "output": result.output[:2000], "files": result.files}
        prepared = PreparedAnswer(system_prompt=system, mode=ResponseMode.DIRECT,
                                  intent=getattr(job["plan"].intent, "value", "explain"),
                                  sufficiency="SUFFICIENT", turn_context=context, topic=job["user_input"])
        self._answer_prepared(tab, prepared, trace)

    def _answer_prepared(self, tab: Tab, prepared, trace):
        """The prompt is ready: show a clarifying question, or let the speaker talk."""
        self.chat_view.hide_researching()
        # Images and source names belong to THIS answer (never leftovers)
        self._answer_media = (prepared.images, prepared.sources, getattr(prepared, "source_links", []))
        # A high-risk answer is checked against its passages once it's done (core/answers/verify)
        from core.answers import verify
        self._answer_check = None
        # The library fell short on this one (core/library/gaps): recorded once it's shown
        self._answer_gap = ((prepared.gap, prepared.gap_topic, getattr(self, "_last_user_text", ""), tab.id)
                            if getattr(prepared, "gap", "") else None)
        if verify.high_risk(tab.id, prepared.intent, getattr(self, "_last_user_text", "")) \
                and not getattr(self, "_code_record", None):
            self._answer_check = list(getattr(prepared, "passages", []) or [])

        # Step 9: tell the user about mode and sources
        if prepared.status_text:
            self._say(prepared.status_text, 6000)

        # Step 10: CLARIFY — questions only, no LLM
        if prepared.clarify_text:
            self.chat_view.start_assistant_message()
            self._on_token(prepared.clarify_text)
            self.tts.flush()
            timing = self._finish_trace(prepared.clarify_text, tab)
            self.chat_view.finish_assistant_message(**timing)
            tab.add_message("assistant", prepared.clarify_text)
            self.chat_view.attach_last(tab.history[-1])
            self.tab_manager.save()
            self._end_generation()
            return

        # Step 11: stream the response (tokens go to the chat and the voice).
        # The history is sent exactly as last time and this question's
        # context rides with the newest message, so the model only has to
        # read what's new (see pipeline.with_turn_context)
        from core.answers.pipeline import with_turn_context
        reserve = len(prepared.system_prompt or "") + len(prepared.turn_context or "")
        room = self.llm.reply_room(prepared.intent, self.config.model_for_tab(tab.id))
        history = self.context_mgr.messages_for(tab, reserve, room)
        # Earlier lines on the same subject that have left the model's view go
        # with this question (then the history is fitted around them)
        recall = self.context_mgr.recall(tab, prepared.topic or user_input_of(tab))
        turn_context = prepared.turn_context
        if recall:
            turn_context = (turn_context + "\n\n" + recall).strip()
            history = self.context_mgr.messages_for(tab, reserve + len(recall), room)
            trace.recall = recall[:300]
        messages = with_turn_context(history, turn_context)
        import time as _time
        trace.prep_ms = int((_time.time() - trace.timestamp) * 1000)
        self.llm.last_stats = {}
        self.chat_view.start_assistant_message()

        keep_alive(getattr(self, "_llm_worker", None))
        # The app's tools, when the speaker may use them (core/ai/tool_calls)
        tools, runner = self._tools_for(prepared)
        system = prepared.system_prompt
        if tools:
            from core.ai.tool_calls import GUIDE
            system = (system + "\n\n" + GUIDE).strip()
        self._llm_worker = LLMWorker(
            self.llm, messages, system,   # fixed instructions only
            tab_id=tab.id,
            intent=prepared.intent,
            tools=tools, tool_runner=runner,
        )
        self._llm_worker.token_received.connect(self._on_token)
        self._llm_worker.thinking.connect(lambda: self.chat_view.show_researching("Thinking it through"))
        self._llm_worker.response_done.connect(
            lambda full: self._on_response_done(tab, full)
        )
        self._llm_worker.error_occurred.connect(self._on_error)
        self._llm_worker.start()

    def _check_answer(self, tab, answer: str):
        """
        A high-risk answer, after it's shown: its numbers, doses and safety
        claims looked for in the passages it was given — on a thread (the
        librarian double-checks what the word check can't find). What's not
        there is listed under the answer (and kept with the message).
        """
        passages = getattr(self, "_answer_check", None)
        self._answer_check = None
        if passages is None or not answer.strip():
            return
        import threading
        from core.answers import verify
        complete = None
        if not getattr(self.config, "low_power_active", False):
            model = (self.config.librarian_model if getattr(self.config, "two_models", True)
                     and not getattr(self.llm, "thrashing", False) else self.config.speaker_model)
            complete = lambda system, prompt: self.llm.complete(system, prompt, model=model,
                                                                temperature=0.0, max_tokens=80, timeout=60)
        if not hasattr(self, "_check_bridge"):
            self._check_bridge = _CheckBridge()
            self._check_bridge.done.connect(self._answer_checked)
        message = tab.history[-1]
        gen = self._generation_id
        question = getattr(self, "_last_user_text", "")

        def work():
            try:
                result = verify.check(answer, passages, complete)
            except Exception:
                return
            self._check_bridge.done.emit((gen, tab, message, result, question))
        threading.Thread(target=work, daemon=True).start()

    def _answer_checked(self, payload):
        gen, tab, message, result, question = payload
        note = result.note()
        trace = tracer.get_current()
        if trace is not None:
            trace.unchecked = list(result.unsupported) or (["(no passages)"] if result.no_sources else [])
        if not note:
            return
        self._add_gap(question, tab.id, "unchecked")
        message["unchecked"] = {"note": note, "lines": list(result.unsupported)}
        self.tab_manager.save()
        if tab is self.tab_manager.get_active_tab() and message in tab.history:
            from ui.chat.check_note import CheckNote
            self.chat_view.add_card(CheckNote(note, result.unsupported))

    # ── Gaps in the library (core/library/gaps.py) ─────────────────────────

    def _record_gap(self):
        gap = getattr(self, "_answer_gap", None)
        self._answer_gap = None
        if gap:
            why, topic, question, tab_id = gap
            self._add_gap(question, tab_id, why, topic)

    def _add_gap(self, question: str, tab_id: str, why: str, topic: str = ""):
        try:
            from core.library.gaps import Gaps
            Gaps().add(question, tab_id, why, topic)
        except Exception:
            return
        self._show_gap_count()

    def _show_gap_count(self):
        """Library bar: "Study a topic (3 gaps)"; the Study page's list."""
        try:
            from core.library.gaps import Gaps
            n = Gaps().count()
        except Exception:
            return
        bar = self._bars.get("Library")
        if bar is not None:
            bar.set_words("study", f"Study a topic ({n} gap{'s' if n != 1 else ''})" if n else "Study a topic")
        if getattr(self, "_study_page", None) is not None:
            self._study_page.show_gaps()

    def _gap_filler_ready(self):
        if getattr(self, "_gap_filler", None) is None:
            from ui.panels.gap_filler import GapFiller
            self._gap_filler = GapFiller(self)
            self._gap_filler.done.connect(self._gaps_filled)
            self._gap_filler.said.connect(lambda t: getattr(self, "_study_page", None) is not None
                                          and self._study_page.show_gap_line(t))
        return self._gap_filler

    def _gap_tick(self):
        """
        Every 15 minutes: online, the AI running, nobody chatting for 3 minutes,
        nothing else studying → read up on the questions it couldn't answer
        (each gap at most once a day; the filler checks the connection itself).
        """
        import time as _time
        if not getattr(self.config, "fill_gaps", True) or not getattr(self, "_ai_ready", False):
            return
        if self._generating or getattr(self, "_battery_level", "normal") != "normal":
            return
        if getattr(self.config, "low_power_active", False):
            return
        if _time.time() - getattr(self, "_last_sent_at", 0) < 180:
            return
        page = getattr(self, "_study_page", None)
        if page is not None and page.busy():
            return
        from core.library.gaps import Gaps
        if not Gaps().due():
            return
        self.fill_gaps_now()

    def fill_gaps_now(self) -> bool:
        filler = self._gap_filler_ready()
        from core.library import obsidian
        return filler.start(self.llm, self.config, obsidian.vault_path())

    def _gaps_filled(self, results):
        answered = [r.topic for r in results or [] if r.answered]
        if any(r.read for r in results or []):
            self._reopen_index()
        if answered:
            self._say(f"✓ Read up on {', '.join(answered[:3])} — it can answer that now", 12000)
        page = getattr(self, "_study_page", None)
        if page is not None and results:
            page.show_gap_line(f"Read up on {len(results)}: " + (
                f"{len(answered)} answered by the new notes" if answered else "none answered yet — tried again tomorrow"))
            page.refresh()
        self._show_gap_count()

    def _tools_for(self, prepared):
        """
        Tools for this answer, or (None, None): switched on in Settings, not an
        emergency or a crisis, not low power, not while the models are swapping,
        and not an answer already worked out in the sandbox.
        """
        self._tool_runner = None
        if not getattr(self.config, "ai_tools", True) or getattr(self, "_code_record", None):
            return None, None
        if (prepared.intent or "") in ("emergency", "crisis") or getattr(self.config, "low_power_active", False):
            return None, None
        if getattr(self.llm, "thrashing", False):
            return None, None
        from core.ai import tool_calls
        from ui.workers import ToolRunner
        python = bool(getattr(self.config, "sandbox_enabled", False))
        runner = ToolRunner(self._app_context, allow_write=True, allow_python=python, parent=self)
        gen = self._generation_id
        runner.used.connect(lambda o: gen == self._generation_id and self._tool_used(o))
        self._tool_runner = runner
        return tool_calls.specs(allow_write=True, allow_python=python), runner

    def _tool_used(self, outcome):
        """A tool ran mid-answer: the chat says what it's doing ("Looked at the map…")."""
        self.chat_view.show_researching(outcome.label)
        trace = tracer.get_current()
        if trace is not None:
            used = getattr(trace, "tools", None) or []
            used.append(f"{getattr(outcome, 'name', '')}: {outcome.text[:120]}")
            trace.tools = used

    def _tools_finished(self, tab):
        """
        After the answer: which tools it used goes with the message (the model
        sees them in later turns; a note says so), and each thing it saved gets
        Undo, like the fixed commands.
        """
        runner = getattr(self, "_tool_runner", None)
        self._tool_runner = None
        if runner is None or not runner.outcomes:
            return
        tab.history[-1]["tools"] = [{"name": getattr(o, "name", ""), "args": getattr(o, "args", {}),
                                     "result": o.text[:600], "label": o.label} for o in runner.outcomes]
        labels = list(dict.fromkeys(o.label for o in runner.outcomes))
        self.chat_view.add_note("Used: " + " · ".join(labels))
        from ui.chat.action_row import ActionRow
        for o in runner.outcomes:
            if o.write is not None:
                row = ActionRow(o.write)
                row.offered.connect(lambda new: self._app_tool_changed(new.kind))
                self.chat_view.add_card(row)
                self._app_tool_changed(o.write.kind)

    def _on_token(self, token: str):
        """Handle incoming token from LLM stream."""
        tracer.record_first_token()   # speak-start — only the first call counts
        self.chat_view.hide_researching()   # "Thinking it through…" ends with the first word
        self.chat_view.append_token(token)
        self.tts.on_token(token)
        self._reply_text = (self._reply_text + token)[-2000:]

    def _finish_trace(self, response: str, tab: Tab) -> dict:
        """Close the trace and return its timing for the chat stamp."""
        trace = tracer.get_current()
        tracer.finish(response, self.config.model_for_tab(tab.id))
        if not trace:
            return {}
        return {"first_token_ms": trace.first_token_ms, "response_ms": trace.response_ms,
                "breakdown": trace.breakdown()}

    def _end_generation(self):
        self._generating = False
        self.input_bar.set_generating(False)

    def _on_response_done(self, tab: Tab, full_response: str):
        # No stock closing line ("What do you think?", "Go on.") — shown or saved
        from core.ai.llm_bounds import drop_stock_ending
        from core.ai.reply_format import tame_caps
        full_response = drop_stock_ending(tame_caps(full_response))    # (and not shouted start to finish)
        self.tts.flush()
        trace = tracer.get_current()
        if trace and self.llm.last_stats:
            for k, v in self.llm.last_stats.items():
                setattr(trace, k, v)
        images, sources, links = getattr(self, "_answer_media", ([], [], []))
        self._answer_media = ([], [], [])
        if trace:   # which pictures went with the reply, for the log
            trace.images = [os.path.basename(p) for p in images or []]
        timing = self._finish_trace(full_response, tab)
        self.chat_view.replace_reply(full_response)
        self.chat_view.finish_assistant_message(
            image_paths=images or None, sources=sources or None, links=links or None, **timing
        )
        tab.add_message("assistant", full_response)
        if sources:
            tab.history[-1]["sources"] = list(sources)    # which books it drew on (Library mind map)
        if links:
            tab.history[-1]["source_links"] = list(links)  # still clickable after a restart
        record = getattr(self, "_code_record", None)
        if record:                                        # the sandbox's code and output, kept with it
            tab.history[-1]["code"] = record
            self._code_record = None
        self.chat_view.attach_last(tab.history[-1])
        self._tools_finished(tab)
        self._record_gap()
        self._check_answer(tab, full_response)
        if self.context_mgr.should_summarize(tab):
            QTimer.singleShot(1000, lambda: self._background_summarize(tab))
        self.tab_manager.save()
        self.chats_panel.refresh(tab)
        self._end_generation()
        note = getattr(self, "_learned_note", "")
        self._learned_note = ""
        self._say(note, 8000 if note else 0)
        self._notice_facts(getattr(self, "_last_user_text", ""))
        self._check_gpu_share()
        # The models kept swapping in and out of the graphics card → say so once
        if getattr(self.llm, "thrashing", False) and not getattr(self, "_told_thrashing", False):
            self._told_thrashing = True
            self._say(
                "Graphics card memory is nearly full (other programs are using it) — "
                "using one model for now so replies stay quick", 15000)

    def _check_gpu_share(self):
        """
        After a reply, on a thread: is the speaker all on the graphics card?
        If part of it runs on the processor, say so — once per change, not after
        every reply (owner, 2026-12-04: "why is the models sometimes fast and
        sometimes not"). The reply's own speed is judged too, so it works when
        Ollama can't say where the model is (older Ollama, odd backends).
        """
        import threading
        from core.app import hardware
        url, model = self.llm.base_url, self.config.speaker_model
        slow, how = hardware.speed_verdict(getattr(self.llm, "last_stats", None))
        if not hasattr(self, "_gpu_bridge"):
            self._gpu_bridge = _GpuBridge()
            self._gpu_bridge.measured.connect(self._gpu_measured)

        def work():
            share = hardware.gpu_share(url, model)
            self._gpu_bridge.measured.emit(-1.0 if share is None else share, -1 if slow is None else int(slow), how)
        threading.Thread(target=work, daemon=True).start()

    def _gpu_measured(self, share: float, slow: int, how: str):
        """
        share −1 = Ollama couldn't say; slow −1 = too short to judge.
        Step 1: part of it off the card (Ollama says) → say so, once per change
        Step 2: Ollama silent or partly off, and two slow replies in a row →
                on Automatic, low power (with the chat note saying why); else say it
        """
        from core.app import hardware
        known = share >= 0
        if known:
            was = getattr(self, "_gpu_share", None)
            self._gpu_share = share
            bad, used_to_be_bad = share < 0.95, was is not None and was < 0.95
            if bad and (not used_to_be_bad or abs(share - was) > 0.15):
                self._say(hardware.slow_note(share, had_card=bool(getattr(self.config, "hardware_summary", ""))),
                          20000)
            elif not bad and used_to_be_bad:
                self._say("✓ The AI is back on the graphics card", 6000)
        if slow < 0:
            return
        self._slow_in_a_row = (getattr(self, "_slow_in_a_row", 0) + 1) if slow else 0
        if self._slow_in_a_row < 2 or (known and share >= 0.95) or getattr(self, "_told_slow", False):
            return
        self._told_slow = True
        why = f"replies are running at processor speed ({how})"
        self.config.power_slow_seen = True
        if self.config.power_mode == "auto" and not getattr(self.config, "low_power_active", False):
            self._apply_power("low", why, getattr(self.config, "hardware_summary", ""))
        else:
            self._say(f"⚠ {why[0].upper() + why[1:]}. Settings › Model › Performance can switch to "
                      "Low power for leaner, quicker answers.", 20000)

    def _notice_facts(self, text: str):
        """
        After the reply (never slowing it): the librarian looks for things
        they said about themselves that the fixed patterns missed, on a
        background thread. Anything found waits in the Review tab.
        Off in low-power mode, with one model, or in Settings → You.
        """
        import threading
        cfg = self.config
        if not text or not cfg.notice_facts or not cfg.two_models or \
                getattr(cfg, "low_power_active", False) or getattr(self.llm, "thrashing", False):
            return
        from core.you import notice
        if not notice.worth_asking(text):
            return

        def work():
            from core.you import claims
            try:
                added = claims.stage(notice.notice(self.llm, text), self.memory)
            except Exception:
                added = []
            if added:
                self._noticed_bridge.found.emit([c.note for c in added])
        threading.Thread(target=work, daemon=True).start()

    def _on_noticed(self, notes):
        self._on_review_changed()
        if not self._generating:
            self._say("To confirm in Review: " + "; ".join(notes), 8000)

    def _background_summarize(self, tab: Tab):
        """
        Summarise the oldest messages of a long chat on a background thread
        (it's a model call — it used to run here and freeze the window).
        """
        import threading
        if getattr(self, "_summarising", False):
            return
        self._summarising = True
        old, text = self.context_mgr.summarise_job(tab)

        def work():
            try:
                summary = self.llm.summarize(text)
            except Exception:
                summary = ""
            self._summary_bridge.done.emit(tab, old, summary)
        threading.Thread(target=work, daemon=True).start()

    def _summary_ready(self, tab, old, summary):
        self._summarising = False
        if self.context_mgr.apply_summary(tab, old, summary):
            self.tab_manager.save()

    def _open_source(self, link: dict):
        """
        Source to page (owner, 2026-12-04): a source under an answer, clicked.
          book  → the Library reader at that page, the passage marked; no file
                  any more (deleted, or a guide) → the passage itself
          wiki  → the article in the Library
          note  → their own note, in the reader
        """
        kind = link.get("kind")
        lib = None
        if kind in ("book", "wiki", "note"):
            self._show_page("Library")
            lib = self._library_widget
        if kind == "book":
            from core.library.search_all import book_file
            path = book_file(link.get("domain", ""), link.get("source", ""))
            page = int(link.get("page") or 0)
            if path and lib.open_book(str(path), link.get("title", ""), link.get("domain", ""),
                                      link.get("source", ""), page):
                if lib.reader is not None and link.get("passage"):
                    lib.reader.mark_passage(link["passage"], page - 1 if page else None)
                return
            self._show_source_passage(link)
        elif kind == "wiki":
            from core.library.wiki_lookup import closest_article
            found = closest_article(link.get("title", ""))
            if found:
                lib.show_view(0)
                lib.search._show_article(found[1])
            else:
                self._say(f"⚠ The article {link.get('title', '')} isn't in the library any more", 6000)
        elif kind == "note":
            from core.library.obsidian import note_file
            path = note_file(link.get("title", ""))
            if not (path and lib.open_book(str(path), link.get("title", ""))):
                self._say(f"⚠ Couldn't find the note {link.get('title', '')}", 6000)

    def _show_source_passage(self, link: dict):
        """The book's file isn't here (moved, deleted): the passage the answer used."""
        from PySide6.QtWidgets import QDialog, QTextBrowser
        dlg = QDialog(self)
        dlg.setWindowTitle(link.get("label", "Source"))
        size_dialog(dlg, 420, 320, 560, 420)
        v = QVBoxLayout(dlg)
        note = QLabel("The book's file isn't in the library any more — this is the part the answer used.")
        note.setObjectName("noteLabel")
        note.setWordWrap(True)
        v.addWidget(note)
        text = QTextBrowser()
        text.setPlainText(link.get("passage") or "(no passage was kept for this one)")
        v.addWidget(text, 1)
        from ui.layout_helpers import close_row
        v.addWidget(close_row(dlg))
        dlg.exec()

    def _on_error(self, error: str):
        tracer.discard()
        self.chat_view.hide_researching()
        self.chat_view.finish_assistant_message()
        self.chat_view.add_error(error)
        self._end_generation()
        # The AI couldn't answer: if the question was about something a guide
        # covers, open it — it works without the AI
        from core.app import guides
        tab = self.tab_manager.get_active_tab()
        asked = next((m.get("content", "") for m in reversed(tab.history if tab else [])
                      if m.get("role") == "user"), "")
        guide = guides.match(asked)
        if guide and guide["medical"]:
            self.chat_view.add_note(f"Opening the step-by-step guide: {guide['title']} — it works without the AI.")
            QTimer.singleShot(0, lambda: self._show_quick_access(guide["key"]))
        elif guide:
            self.chat_view.add_note(f"Quick help › {guide['title']} has the steps — it works without the AI.")

    # ── Voice: stop button, hold-to-talk, voice conversation ──────────────

    def _on_mic_clicked(self):
        """
        The mic button:
          while the voice is talking → stop it (a black square)
          in a voice conversation    → end the conversation
          otherwise                  → start one
        """
        if self.tts.is_speaking():
            self._stop_speaking()
        elif self._voice_mode:
            self._end_voice_mode()
        elif not self.input_bar.voice_ok():
            # Not set up: take them to the button that does it
            self._open_sub("Settings", "_build_voice_tab")
            self._say("Voice input isn't set up yet — press Set up voice input.", 6000)
        else:
            self._voice_mode = True
            self._say("Voice conversation on — just talk. Click the mic to end it.", 6000)

    def _load_voice_input(self):
        """Set up voice input finished: load Whisper on a thread, then the mic button works."""
        import threading
        self.config.stt_enabled = True
        self.stt.enabled = True
        bridge = getattr(self, "_voice_load_bridge", None)
        if bridge is None:
            from PySide6.QtCore import QObject, Signal

            class _Loaded(QObject):
                done = Signal()
            bridge = self._voice_load_bridge = _Loaded()
            bridge.done.connect(self._voice_input_loaded)

        def load():
            import importlib
            importlib.invalidate_caches()          # the packages were installed just now
            self.stt.initialize()
            bridge.done.emit()
        threading.Thread(target=load, daemon=True, name="voice-input").start()

    def _voice_input_loaded(self):
        self.input_bar.set_voice_available(self.stt.available, self.stt.error)
        page = getattr(self, "_settings_page", None)
        if page is not None:
            page._show_voice_input_state()
            if self.stt.available and page._voice_in_said.text().startswith("Done"):
                page._voice_in_said.setText("Voice input is ready — press the mic by the message box.")
            elif not self.stt.available and page._voice_in_said.text().startswith("Done"):
                page._voice_in_said.setText(f"It still won't load: {self.stt.error}")
        self._say("✓ Voice input ready." if self.stt.available else
                  f"⚠ Voice input still won't load: {self.stt.error}", 8000)

    def _end_voice_mode(self):
        self._voice_mode = False
        if self.stt.listening:
            self.stt.cancel_listening()
        self._say("Voice conversation off", 3000)

    def _start_push_to_talk(self):
        """Send button held: listen until it's let go."""
        if (self._voice_mode or getattr(self, "_wake_on", False)) and self.stt.listening:
            self.stt.cancel_listening()
        self.tts.stop()
        if self.stt.listen(lambda text: self._heard.heard.emit(text, False), auto_stop=False):
            self._say("Listening — let go to send", 0)
        else:
            self._say(self.stt.error or "Couldn't open the microphone", 6000)

    def _voice_tick(self):
        """
        Runs every 120 ms.

        Step 1: the mic button's look (black square while the voice talks)
        Step 2: in a voice conversation, keep the mic open — even while it
                talks or writes, so you can interrupt
        Step 3: you started talking over it → stop the voice and the reply;
                what you say is sent when you pause
        """
        speaking = self.tts.is_speaking()
        # Step 1
        self.input_bar.set_mic_mode("speaking" if speaking else
                                    "listening" if self._voice_mode else "idle")
        if not self._voice_mode:
            self._wake_tick(speaking)
            return
        busy = speaking or self._generating
        # Step 2
        if not self.stt.listening and not self.stt.transcribing:
            if self.stt.listen(lambda text: self._heard.heard.emit(text, True), auto_stop=True):
                if not busy:
                    self._say("Listening…", 0)
            else:
                self._voice_mode = False
                self._say(self.stt.error or "Couldn't open the microphone", 6000)
                return
        self.stt.set_strict(busy)
        # Step 3
        if busy and self.stt.heard_speech():
            if self._generating:
                self._force_stop(keep_voice_mode=True)
            self.tts.stop()
            self._say("Listening…", 0)

    def _wake_tick(self, speaking: bool):
        """
        Hands-free (Settings › Voice › Listen for its name): the mic stays open in
        the background, each thing said is worked out, and only what's said to
        the assistant by name counts (_on_wake_heard).
        """
        if not getattr(self.config, "wake_listen", False) or not self.input_bar.voice_ok():
            if getattr(self, "_wake_on", False) and self.stt.listening:
                self.stt.cancel_listening()
            self._wake_on = False
            return
        if not self.stt.listening and not self.stt.transcribing:
            if self.stt.listen(lambda text: self._heard.wake.emit(text), auto_stop=True):
                self._wake_on = True
            else:
                self.config.wake_listen = False
                self._say(self.stt.error or "Couldn't open the microphone — hands-free is off", 6000)
                return
        self.stt.set_strict(speaking)            # its own voice is louder in the room

    def _on_wake_heard(self, text: str):
        """
        Something was said while listening for the name.
        Step 1: right after "Yes?" → that's the question
        Step 2: otherwise only words said TO it count (core/voice/wake.addressed)
        Step 3: while it's talking: its own echo is ignored; "<name>, stop" cuts the
                voice; anything else said to it stops this reply and asks that
        Step 4: just the name → "Yes?", and listen for the question
        """
        import time as _time
        from core.voice import wake
        if not text or not getattr(self.config, "wake_listen", False) or self._voice_mode:
            return
        name = (self.config.assistant_name or "Prometheus").strip()
        speaking = self.tts.is_speaking()
        # Step 1
        if _time.time() < self._wake_until and not speaking:
            self._wake_until = 0.0
            self._on_send(text)
            return
        command = wake.addressed(text, name)
        if command is None:
            return
        # Step 3
        if speaking or self._generating:
            if speaking and wake.echo_of(text, self._reply_text):
                return
            self._stop_speaking()
            if self._generating:
                self._force_stop()
            if not command or wake.is_stop(command):
                return
        elif command and wake.is_stop(command):
            return
        # Step 4
        if not command:
            self._wake_until = _time.time() + 10.0
            self.tts.begin_reply()
            self.tts.on_token("Yes?")
            self.tts.flush()
            self._say(f"{name} is listening — ask away", 8000)
            return
        self._on_send(command)

    def _on_heard(self, text: str, voice_mode: bool):
        """Words came back from Whisper → send them."""
        if not text:
            if not voice_mode:
                self._say("Didn't catch that", 3000)
            return
        if voice_mode and not self._voice_mode:
            return                      # conversation ended while it was working
        if self._generating:
            self._force_stop(keep_voice_mode=True)
        self._say("", 0)
        self._on_send(text)

    def _show_quick_access(self, guide: str = ""):
        """Quick help: step-by-step guides (no AI needed) and one-tap questions.
        guide = open that guide straight away."""
        from PySide6.QtWidgets import QDialog
        dialog = QDialog(self)
        dialog.setWindowTitle("Quick help")
        size_dialog(dialog, 560, 680, 640, 760)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)

        quick = QuickAccessWidget(dialog, ai_ready=lambda: getattr(self, "_ai_ready", False))
        if guide:
            quick.open_guide(guide)
        quick.action_triggered.connect(
            lambda prompt, tab_id: (
                dialog.accept(),
                self._load_tab(tab_id),
                self._on_send(prompt)
            )
        )
        layout.addWidget(quick)
        dialog.exec()

    def _stop_speaking(self):
        """Cut the voice now. A reply still being written carries on silently."""
        self.tts.hush(reply_still_coming=self._generating)
        self.input_bar.set_mic_mode("listening" if self._voice_mode else "idle")

    def _force_stop(self, keep_voice_mode: bool = False):
        """
        Force-stop any current generation immediately.
        Resets all state. Used when model is stuck or
        user wants to abort a response in progress.
        Escape while editing a message (and nothing generating) cancels the edit.
        """
        if not self._generating and getattr(self, "_editing_msg", None) is not None:
            self._stop_editing()
            self.input_bar.clear_input()
            return
        # Esc / ⏹ also ends a voice conversation (talking over it doesn't)
        if not keep_voice_mode and getattr(self, "_voice_mode", False):
            self._end_voice_mode()
        # Ignore any late signals from the stopped query
        self._generation_id += 1

        # Kill the LLM and training worker threads
        if self._llm_worker and self._llm_worker.isRunning():
            self._llm_worker.terminate()
            self._llm_worker.wait(500)
        if self._training_worker and self._training_worker.isRunning():
            self._training_worker.terminate()
            self._training_worker.wait(500)
        # The library step can't be cut mid-request; its result is ignored
        # (the generation id moved on) and it finishes in the background
        self.chat_view.hide_researching()
        tracer.discard()

        # Clear TTS queue and stop speech
        self.tts.stop()

        # Finish any open bubble cleanly
        self.chat_view.hide_researching()
        self.chat_view.finish_assistant_message()

        # Reset generation state
        self._generating = False
        self.input_bar.set_generating(False)

        self._say("⏹ Stopped", 3000)

    def _reset_tab(self, parent_dialog=None):
        """Clear current tab's conversation history."""
        tab = self.tab_manager.get_active_tab()
        if not tab:
            return
        from ui.layout_helpers import confirm_danger
        if not confirm_danger(self, "Clear this chat", f"Delete the open {tab.name} chat? "
                              "A backup is saved first.", "Clear chat"):
            return
        self.backup.backup(label="pre_tab_reset")
        self.tab_manager.clear_tab(tab.id)
        self.chat_view.load_tab(tab)
        self.chats_panel.refresh(tab)
        if parent_dialog:
            parent_dialog.accept()
        self._say(
            f"✓ {tab.name} conversation cleared", 3000
        )

    def _reset_all_tabs(self, parent_dialog=None):
        """Clear all tab conversation histories."""
        from ui.layout_helpers import confirm_danger
        if not confirm_danger(self, "Clear all chats", "Delete every chat in every section? "
                              "A backup is saved first.", "Delete every chat"):
            return
        self.backup.backup(label="pre_all_tabs_reset")
        for tab in self.tab_manager.tabs:
            self.tab_manager.clear_tab(tab.id, every_chat=True)
        tab = self.tab_manager.get_active_tab()
        if tab:
            self.chat_view.load_tab(tab)
            self.chats_panel.refresh(tab)
        if parent_dialog:
            parent_dialog.accept()
        self._say("✓ All conversations cleared", 3000)

    def _reset_memory(self, parent_dialog=None):
        """Reset user memory back to defaults."""
        from ui.layout_helpers import confirm_danger
        if not confirm_danger(self, "Reset user memory",
                              "This clears your name, day count, location, inventory and "
                              "situation notes. Your chats are kept.", "Reset memory"):
            return
        self.backup.backup(label="pre_memory_reset")
        self.memory.reset()
        self.sidebar.refresh()
        self._day_label.setText(self._get_day_string())
        if parent_dialog:
            parent_dialog.accept()
        self._say("✓ Memory reset — fresh start", 3000)

    def _reset_everything(self, parent_dialog=None):
        """Full reset — memory, all conversations, situation."""
        from ui.layout_helpers import confirm_danger
        if not confirm_danger(self, "Full reset",
                              "This wipes all memory, all chats, all situation data, "
                              "and everything the Training Path has learned.\n\n"
                              "A backup is saved first.", "Wipe everything"):
            return
        self.backup.backup(label="pre_full_reset")
        self.memory.reset()
        self.training_graph.reset()
        for tab in self.tab_manager.tabs:
            self.tab_manager.clear_tab(tab.id, every_chat=True)
        tab = self.tab_manager.get_active_tab()
        if tab:
            self.chat_view.load_tab(tab)
            self.chats_panel.refresh(tab)
        self.sidebar.refresh()
        self._day_label.setText(self._get_day_string())
        if parent_dialog:
            parent_dialog.accept()
        self._say("✓ Full reset complete", 3000)
        # The welcome panel offers the situation check again

    def _has_situation_data(self) -> bool:
        """True once there's anything worth showing in the situation panel."""
        d = self.memory.data
        u, inv, alerts = d["user"], d["inventory"], d["alerts"]
        return bool(
            u.get("name") or u.get("location_estimate") or
            any(v for v in inv.values()) or any(v for v in alerts.values()) or
            d["progress"].get("completed")
        )

    def _toggle_sidebar(self):
        """Info (Ctrl+I): the situation panel beside Chat and You."""
        page = getattr(self, "_page", "Chat")
        if page == "Map" and getattr(self, "_map_widget", None) is not None:
            self.config.map_info_open = not self.config.map_info_open
            self._map_widget.info_panel.setVisible(self.config.map_info_open)
            self._sidebar_btn.setChecked(self.config.map_info_open)
            self.config.save()
            return
        if page not in ("Chat", "You"):
            return
        self._info_on = not self._info_on
        self.sidebar.setVisible(self._info_on)
        self._sidebar_btn.setChecked(self._info_on)
        self.config.info_open = self._info_on          # remembered next time
        self.config.save()

    def _get_day_string(self) -> str:
        day = self.memory.data["user"]["day_count"]
        name = self.memory.data["user"]["name"]
        if name:
            return f"  {name} · Day {day}  "
        return f"  Day {day}  "

    def _obsidian_sync(self) -> str:
        """Read back Me.md edits, then write the mind map. Returns a status line."""
        from core.library import obsidian
        if not obsidian.vault_path():
            return "Choose your Obsidian vault folder first."
        try:
            msg = obsidian.sync(self.memory, self.tab_manager, self.config.assistant_name or "Prometheus")
        except Exception as e:
            return f"Couldn't write to the vault: {e}"
        self.tab_manager.save()
        self.sidebar.refresh()
        return msg

    def closeEvent(self, event):
        """
        Owner, 2026-12-03: closing "freezes, and doesn't respond".
        Step 1: the window goes at once (the rest happens out of sight)
        Step 2: stop voice and our Ollama, save, Obsidian, backup — each step's
                time goes to logs/close.log, so a slow one can be found
        Step 3: background jobs get 2 s between them (not 2 s each)
        main.py then leaves without Python's slow tidy-up (see there).
        """
        if getattr(self, "_closing", False):          # a second click while closing
            event.accept()
            return
        self._closing = True
        from PySide6.QtWidgets import QApplication
        self.hide()
        QApplication.processEvents()
        import time
        log = []

        def step(name, job):
            started = time.perf_counter()
            try:
                job()
                outcome = ""
            except Exception as e:                  # one failing step mustn't stop the saving
                outcome = f"  failed: {e}"
            log.append(f"{name}: {(time.perf_counter() - started) * 1000:.0f} ms{outcome}")

        from core.ai import ollama_local
        step("voice", self.tts.shutdown)
        step("hub", lambda: getattr(self, "_hub", None) is not None and self._hub.stop())
        step("apps", lambda: (self.app_panel.stop(), getattr(self, "_tools_page", None) is not None
                              and self._tools_page.app_panel.stop()))
        step("p2p", self.p2p.stop)
        step("ollama", ollama_local.stop)             # only the one we started
        step("chats", self.tab_manager.save)
        step("memory", self.memory.save)
        step("settings", self.config.save)
        step("obsidian", self._obsidian_sync)
        step("backup", lambda: self.backup.backup(
            label=f"day{self.memory.data['user']['day_count']}"))
        event.accept()
        step("background jobs", lambda: log.append(self._finish_threads()))
        self._write_close_log(log)

    @staticmethod
    def _write_close_log(lines):
        try:
            os.makedirs("logs", exist_ok=True)
            with open(os.path.join("logs", "close.log"), "w", encoding="utf-8") as f:
                f.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "\n" + "\n".join(map(str, lines)) + "\n")
        except OSError:
            pass

    @staticmethod
    def _finish_threads(wait_ms: int = 2000) -> str:
        """
        Background jobs still running at close (an Ollama check waiting on a
        slow server, the library loading, a reply being written…) crashed the
        app on the way out: "QThread: Destroyed while thread is still running".
        Ask each to stop and give them wait_ms between them. One that can't
        stop (stuck in a network call or a model load) is left: everything is
        saved by now, and main.py leaves without waiting for it.
        Returns what was still running, for logs/close.log.
        """
        import gc
        import time
        import warnings
        from PySide6.QtCore import QThread
        with warnings.catch_warnings():          # touching torch's objects warns (harmless)
            warnings.simplefilter("ignore")
            running = [o for o in gc.get_objects()
                       if isinstance(o, QThread) and o is not QThread.currentThread() and o.isRunning()]
        for t in running:
            t.requestInterruption()
            t.quit()
        deadline = time.monotonic() + wait_ms / 1000
        for t in running:
            t.wait(max(0, int((deadline - time.monotonic()) * 1000)))
        left = [type(t).__name__ for t in running if t.isRunning()]
        return "still running (left behind): " + ", ".join(left) if left else "all stopped"


class _NoticedBridge(QObject):
    """Facts the librarian noticed (staged for Review), back to the window."""
    found = Signal(list)


class _NoticeBridge(QObject):
    """Carries what the startup model check found to the window."""
    said = Signal(str)


class _CheckBridge(QObject):
    """A high-risk answer's check, back from its thread: (generation, tab, message, verify.Check)."""
    done = Signal(object)


class _GpuBridge(QObject):
    """How much of the speaker is on the graphics card (0–1, −1 unknown), whether
    the reply was slow (1/0, −1 can't tell) and how fast, from a thread."""
    measured = Signal(float, int, str)


class _PowerBridge(QObject):
    """Carries the hardware check's choice (full / low power) to the window."""
    decided = Signal(str, str, str)        # choice, why, what was detected


def user_input_of(tab) -> str:
    """The newest thing they said in this tab."""
    return next((m["content"] for m in reversed(tab.history) if m.get("role") == "user"), "")


class _SummaryBridge(QObject):
    """Carries a finished chat summary from its background thread to the window."""
    done = Signal(object, object, str)     # tab, the messages summarised, summary


class _HeardBridge(QObject):
    """Carries Whisper's result from its background thread to the window."""
    heard = Signal(str, bool)      # text, came from voice conversation
    wake = Signal(str)             # what the hands-free listener heard


class NewTabDialog(QDialog):
    """A section of your own: a name, an icon (from a grid) and what it's for."""

    def __init__(self, parent=None):
        from ui import icons, theme
        from ui.layout_helpers import size_dialog
        super().__init__(parent)
        self.setWindowTitle("New section")
        size_dialog(self, 400, 0, 460, 0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(theme.GAP)
        layout.addWidget(icons.heading("New section", "plus"))

        layout.addWidget(QLabel("Name:"))
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("e.g. My Shelter, Community, Animals")
        layout.addWidget(self.name_input)

        layout.addWidget(QLabel("Icon:"))
        from ui.chat.icon_picker import IconGrid
        self.icon_grid = IconGrid("folder")
        layout.addWidget(self.icon_grid)

        layout.addWidget(QLabel("What is it for?"))
        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("e.g. Managing our livestock and animals")
        layout.addWidget(self.desc_input)

        layout.addSpacing(theme.GAP)
        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("quietBtn")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("Create section")
        ok_btn.clicked.connect(self.accept)
        ok_btn.setObjectName("primaryBtn")
        ok_btn.setDefault(True)                 # Enter creates it
        ok_btn.setEnabled(False)                # …once it has a name
        self.name_input.textChanged.connect(lambda t: ok_btn.setEnabled(bool(t.strip())))
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)
        theme.fit_controls(self)
        self.name_input.setFocus()

    def get_values(self):
        return (
            self.name_input.text().strip(),
            self.icon_grid.chosen,
            self.desc_input.text().strip()
        )


def icons_name(tab) -> str:
    """The Lucide name a section is drawn with (old emoji icons → folder)."""
    from ui import icons
    return icons.section_icon(tab.id, tab.icon)


class StatusLine(QWidget):
    """
    The line at the bottom: an icon for what kind of message it is (done,
    warning, stopped, tip) and the words, cut short with … when they don't
    fit (on a phone they ran off the screen). say(text, ms) shows it; after
    ms it goes back to the standing message (the model in use).
    """
    MARKS = {"✓": ("circle-check", "confirm"), "⚠": ("triangle-alert", "warning"),
             "⏹": ("square", "text_muted"), "💡": ("lightbulb", "text_muted"),
             "⚕": ("stethoscope", "danger"), "🚨": ("siren", "danger"),
             "🛡": ("shield-alert", "warning"), "❓": ("circle-help", "text_muted")}

    def __init__(self):
        from PySide6.QtWidgets import QSizePolicy
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(6)
        self._icon = QLabel()
        lay.addWidget(self._icon)
        self._text = QLabel()
        self._text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self._text, 1)
        self._full, self._standing = "", ("", None)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._show(*self._standing))

    def say(self, text: str, ms: int = 0):
        text = (text or "").strip()
        mark = next((m for m in self.MARKS if text.startswith(m)), None)
        if mark:
            text = text[len(mark):].lstrip("\ufe0f").strip()
        if ms:
            self._timer.start(ms)
        else:
            self._timer.stop()
            self._standing = (text, mark)          # what it goes back to
        self._show(text, mark)

    def text(self) -> str:
        return self._full

    def _show(self, text: str, mark):
        from ui import icons
        self._full = text
        if mark:
            name, tone = self.MARKS[mark]
            icons.label(self._icon, name, tone, "chip")
            self._icon.show()
        else:
            self._icon.hide()
        self._elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        fm = self._text.fontMetrics()
        room = self.width() - (self._icon.width() + 18 if self._icon.isVisible() else 12)
        self._text.setText(fm.elidedText(self._full, Qt.ElideRight, max(20, room)))
        self._text.setToolTip(self._full if self._text.text() != self._full else "")
