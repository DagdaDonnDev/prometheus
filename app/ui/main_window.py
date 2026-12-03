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

        # First launch: no popup. Each empty tab shows a welcome panel
        # (Survival offers the situation check). The cursor starts in the
        # message box so you can just type.
        QTimer.singleShot(0, self.input_bar.focus_input)

    def _show_assessment(self):
        """Show situation assessment mode."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Situation check")
        size_dialog(dialog, 700, 600, 800, 700)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)

        assessment = AssessmentWidget(self.memory, self.tab_manager, dialog)
        assessment.assessment_complete.connect(
            lambda answers: dialog.accept()
        )
        assessment.navigate_to_tab.connect(
            lambda tab_id: (dialog.accept(), self._load_tab(tab_id))
        )
        layout.addWidget(assessment)
        dialog.exec()
        self.sidebar.refresh()
        self._day_label.setText(self._get_day_string())
        # Show what the check filled in, and drop the "situation check" card
        if self._has_situation_data() and not PHONE_LAYOUT and not self.sidebar.isVisible():
            self._toggle_sidebar()
        if not self._generating:
            self._load_tab(self.tab_manager.active_tab_id)

    def _show_skill_tree(self):
        """Show civilization skill tree."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Skills")
        size_dialog(dialog, 700, 600, 800, 700)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)

        skill_tree = SkillTreeWidget(self.memory, dialog)
        skill_tree.navigate_to_tab.connect(
            lambda tab_id: (dialog.accept(), self._load_tab(tab_id))
        )
        layout.addWidget(skill_tree)

        from ui.layout_helpers import close_row
        layout.addWidget(close_row(dialog))

        dialog.exec()
        self.sidebar.refresh()

    def _generate_print_reference(self):
        """Generate printable emergency reference PDF."""
        self._say("Generating printable reference...", 0)
        try:
            from generate_reference import generate_pdf
            generate_pdf()
            self._say(
                "✓ Prometheus_Emergency_Reference.pdf generated — ready to print", 5000
            )
        except Exception as e:
            self._say(f"PDF generation failed: {e}", 5000)

    def _show_map(self):
        """
        The Map, inside the window in place of the conversation (it used to
        open a window of its own). The Map button again, or any section in
        the rail, goes back.
        """
        if getattr(self, "_map_widget", None) is not None and self._map_widget.isVisible():
            self._load_tab(self.tab_manager.active_tab_id)        # the Map button again: back
            return
        if PHONE_LAYOUT and self.nav.isVisible():
            self.nav.hide()
            self._chats_btn.setChecked(False)
        self._hide_messages_panel()
        self._hide_wiki_panel()
        self._hide_review_panel()
        first = getattr(self, "_map_widget", None) is None
        if first:
            self._map_widget = MapWidget(self.map_engine, self, globe_style=self.config.globe_style,
                                         grid=self.config.map_grid)
            self._map_widget.navigate_to_tab.connect(
                lambda tab_id, query: (self._load_tab(tab_id), self._on_send(query)))
            self._map_widget.location_set.connect(self._set_my_location)
            self._map_widget.grid_changed.connect(self._remember_grid)
            self.splitter.insertWidget(1, self._map_widget)
        self._map_widget.globe.style_name = self.config.globe_style       # Settings may have changed it
        self._chat_pane.hide()
        self.input_bar.hide()
        self.nav.show_section(None)                                       # no chat list beside the map
        self._map_widget.show()
        if first:
            # Centre on where they are: the spot they set on the map, else the place they named
            here = self._my_point()
            if here:
                self._map_widget.go_to_location(*here)
        if getattr(self, "_map_btn", None):
            self._map_btn.setChecked(True)
        self.setWindowTitle(f"{self.config.assistant_name or 'Prometheus'} — Map")

    def _hide_map_panel(self):
        if getattr(self, "_map_widget", None) is not None:
            self._map_widget.hide()
        if getattr(self, "_map_btn", None):
            self._map_btn.setChecked(False)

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

    def _remember_grid(self, on: bool):
        self.config.map_grid = on
        self.config.save()

    def _show_doc_context(self):
        """Show personal document context manager."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Personal documents")
        size_dialog(dialog, 600, 550, 650, 600)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)

        doc_widget = DocumentContextWidget(dialog)
        doc_widget.documents_updated.connect(
            lambda: self._say(
                "✓ Personal documents updated", 3000
            )
        )
        layout.addWidget(doc_widget)

        from ui.layout_helpers import close_row
        layout.addWidget(close_row(dialog))

        dialog.exec()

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

        # Content area (splitter: menu | chat | sidebar)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setHandleWidth(1)

        # Left menu: sections on top, this section's chats underneath
        # (replaces the old row of tabs; same API, so self.tab_bar still works)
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
        self.splitter.addWidget(self.nav)

        # Chat view (welcome panel questions send straight away)
        self.chat_view = ChatView()
        self.chat_view.check_pending = lambda: not self.memory.data["user"].get("assessment_done")
        self.chat_view.suggestion_clicked.connect(self._on_send)
        self.chat_view.message_action.connect(self._on_message_action)
        self.chat_view.assessment_requested.connect(self._show_assessment)
        # The conversation and its message box sit together, right of the menu
        self._chat_pane = QWidget()
        self._chat_pane.setObjectName("chatPane")
        self._chat_pane_lay = QVBoxLayout(self._chat_pane)
        self._chat_pane_lay.setContentsMargins(0, 0, 0, 0)
        self._chat_pane_lay.setSpacing(0)
        self._chat_pane_lay.addWidget(self.chat_view, 1)
        self.splitter.addWidget(self._chat_pane)

        # Sidebar (situation, inventory, map)
        self.sidebar = Sidebar(self.memory, where=self._my_point)
        self.sidebar.setMaximumWidth(280)
        self.sidebar.setMinimumWidth(200)
        self.splitter.addWidget(self.sidebar)

        self.splitter.setSizes([310, 760, 280])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        if PHONE_LAYOUT:
            self.nav.hide()                    # phone: ☰ swaps it in
        self._chats_btn.setChecked(not self.nav.isHidden())

        # Phone: the situation panel takes the whole width when opened,
        # so start with it closed
        self.sidebar.close_requested.connect(self._toggle_sidebar)
        if PHONE_LAYOUT:
            self.sidebar.setMaximumWidth(16777215)
            self.sidebar.hide()
        elif self.config.info_open is False or (self.config.info_open is None and not self._has_situation_data()):
            # Desktop: as you left it; the first time, a panel of empty "—"
            # rows is just noise on a fresh start
            self.sidebar.hide()
        self._sidebar_btn.setChecked(not self.sidebar.isHidden())

        main_layout.addWidget(self.splitter, 1)   # chat takes all spare height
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
        self._summary_bridge = _SummaryBridge()
        self._summary_bridge.done.connect(self._summary_ready)
        self._power_bridge = _PowerBridge()
        self._power_bridge.decided.connect(self._apply_power)
        # What the model check at startup found (a model that always thinks first)
        self._notice_bridge = _NoticeBridge()
        self._notice_bridge.said.connect(self._show_model_notice)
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

    def _build_header(self) -> QWidget:
        """
        Header: name and day on the left; the few things people use often
        on the right; everything else in the More menu.
        """
        from PySide6.QtWidgets import QMenu

        from ui import icons, theme
        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(theme.height("action") + 16)

        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(4)

        # Left: the menu button (sections and chats), icon, name and day
        self._chats_btn = QPushButton()
        self._chats_btn.setObjectName("menuBtn")
        self._chats_btn.setCheckable(True)
        theme.fix_square(self._chats_btn, "action")
        self._chats_btn.setCursor(Qt.PointingHandCursor)
        icons.put(self._chats_btn, "menu", kind="toolbar", tip="Sections and chats")
        self._chats_btn.clicked.connect(self._toggle_chats)
        layout.addWidget(self._chats_btn)
        layout.addSpacing(10)
        icon_path = os.path.join("assets", "icon.png")
        if os.path.exists(icon_path):
            from PySide6.QtGui import QPixmap
            logo = QLabel()
            logo.setObjectName("headerLogo")
            pix = QPixmap(icon_path)
            dpr = self.devicePixelRatioF() or 1.0
            pix = pix.scaled(int(26 * dpr), int(26 * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pix.setDevicePixelRatio(dpr)
            logo.setPixmap(pix)
            layout.addWidget(logo)
            layout.addSpacing(8)
        name = (self.config.assistant_name or "Prometheus").strip()
        title = QLabel(name)
        self._title_label = title
        title.setObjectName("headerTitle")
        layout.addWidget(title)

        self._day_label = QLabel(self._get_day_string())
        self._day_label.setObjectName("headerDay")
        layout.addWidget(self._day_label)
        if PHONE_LAYOUT:
            self._day_label.hide()            # room for the buttons; the Info panel shows the day
        layout.addStretch()

        def header_button(text, tip, slot, checkable=False, icon=None):
            btn = QPushButton(text)
            btn.setObjectName("headerBtn")
            btn.setToolTip(tip)
            btn.setCheckable(checkable)
            btn.setCursor(Qt.PointingHandCursor)
            theme.fix_height(btn, "action")
            if icon:
                icons.put(btn, icon)
            if PHONE_LAYOUT and icon:
                # Phone: icon only (tooltip + accessible name say what it is)
                btn.setText("")
                btn.setAccessibleName(text)
                theme.fix_square(btn, "action")
            if slot:
                btn.clicked.connect(slot)
            layout.addWidget(btn)
            return btn

        # Right: everyday actions (on a phone these move into More)
        if not PHONE_LAYOUT:
            header_button("Situation check", "Five quick questions, then a priority list",
                          self._show_assessment, icon="clipboard-check")
            header_button("Skills", f"Rebuild progress — {self._skill_count()} skills",
                          self._show_skill_tree, icon="layers")
            self._map_btn = header_button("Map", "Offline world map", self._show_map, checkable=True,
                                          icon="map")
        self._sidebar_btn = header_button("Info", "Show or hide your situation panel (Ctrl+I)",
                                          self._toggle_sidebar, checkable=True, icon="panel-right")
        header_button("Settings", "Name, model, voice", self._show_settings, icon="settings")

        # More: occasional and advanced actions
        more = header_button("More", "More actions", None, icon="ellipsis")
        menu = QMenu(more)
        if PHONE_LAYOUT:
            menu.addAction(icons.icon("clipboard-check"), "Situation check", self._show_assessment)
            menu.addAction(icons.icon("layers"), "Skills", self._show_skill_tree)
            menu.addAction(icons.icon("map"), "Map", self._show_map)
            menu.addSeparator()
        menu.addAction(icons.icon("paperclip"), "Personal documents…", self._show_doc_context)
        menu.addAction(icons.icon("printer"), "Print emergency reference (PDF)", self._generate_print_reference)
        menu.addSeparator()
        menu.addAction(icons.icon("rotate-ccw", "danger"), "Reset…", self._show_reset_dialog)
        menu.addSeparator()
        menu.addAction(icons.icon("terminal"), "Developer panel   Ctrl+D", self._show_dev_panel)
        more.setMenu(menu)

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
        send_shortcut = QShortcut(QKeySequence("Return"), self)
        send_shortcut.activated.connect(self.input_bar.submit)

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

    def _show_dev_panel(self):
        """Show observability dev panel."""
        dialog = QDialog(self)
        dialog.setWindowTitle("Developer panel")
        size_dialog(dialog, 800, 500, 900, 600)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        panel = DevPanel(dialog, training_graph=self.training_graph)
        panel.closed.connect(dialog.accept)
        layout.addWidget(panel)
        dialog.exec()

    def _check_ollama(self):
        """Start a background Ollama check (never blocks the window)."""
        from ui.workers import OllamaCheckWorker
        if getattr(self, "_ollama_worker", None) and self._ollama_worker.isRunning():
            return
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
        if not result["reachable"]:
            if PHONE_LAYOUT:
                msg = (f"⚠ Can't reach Ollama at {url}. Set your computer's "
                       "address in Settings → Model.")
            else:
                msg = (f"⚠ Can't reach Ollama at {url} ({result['error']}). "
                       "Open the Ollama app or run: ollama serve — checking again every 10 s")
            self._say(msg, 0)
            self._ollama_timer.start()
            return

        if result["missing"]:
            from core.ai import ollama_local
            here = set(ollama_local.local_models())
            if here and all(m in here for m in result["missing"]):
                # The models ARE in app\models — the Ollama that answered isn't
                # the one reading them (the owner saw this after the move)
                msg = (f"⚠ Your models are in app\\models, but the Ollama at {url} isn't reading "
                       "them. Close Prometheus and open it again; if this stays, hold Shift while "
                       "opening Prometheus.exe for a debug log — checking again every 10 s")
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
            if self.tab_manager.active_tab_id == "prometheus" and not self._generating:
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
                mode, why = hardware.recommend(hw, hardware.ollama_on_gpu(self.llm.base_url))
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

    def _apply_power_limits(self):
        """Library passages per answer: 2 shorter ones in low power, else as set."""
        low = getattr(self.config, "low_power_active", False)
        wanted = max(1, int(self.config.rag_results or 3))
        self.knowledge.prompt_passages = min(wanted, 2) if low else wanted
        self.knowledge.passage_words = 90 if low else 130

    def _start_background_init(self):
        """Initialize heavy components in background after UI shown."""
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

        # Wikipedia tab — search and read, not a chat
        if tab_id == "wikipedia":
            self._show_wiki_panel()
            return

        # Review tab — confirm what it picked up about you, not a chat
        if tab_id == "review":
            self._show_review_panel()
            return

        self._hide_messages_panel()
        self._hide_wiki_panel()
        self._hide_review_panel()
        self._hide_map_panel()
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

        self.setWindowTitle(f"Prometheus — {tab.name}")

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
        """
        ☰ — desktop: show or hide the left menu.
        Phone: the menu takes the whole screen; ☰ again (or picking a section
        or a chat) goes back to what was open.
        """
        opening = self.nav.isHidden()
        if PHONE_LAYOUT:
            if opening:
                for w in (self._chat_pane, self.sidebar, getattr(self, "_map_widget", None),
                          getattr(self, "_wiki_widget", None), getattr(self, "_review_widget", None)):
                    if w is not None:
                        w.hide()
                self._sidebar_btn.setChecked(False)
                self.nav.show()
            else:
                self.nav.hide()
                self._load_tab(self.tab_manager.active_tab_id)
        else:
            self.nav.setVisible(opening)
        self._chats_btn.setChecked(opening)
        if opening:
            self.chats_panel.refresh(self.tab_manager.get_active_tab())

    def _after_chat_change(self, tab):
        self.tab_manager.save()
        self.chat_view.load_tab(tab)
        self._stop_editing()
        self.input_bar.set_recall([m["content"] for m in tab.history if m.get("role") == "user"])
        self.chats_panel.refresh(tab)
        if PHONE_LAYOUT and self.nav.isVisible():
            self._toggle_chats()             # phone: back to the conversation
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

    def _show_wiki_panel(self):
        from ui.panels.library_panel import LibraryPanel
        self._hide_messages_panel()
        self._hide_review_panel()
        self._hide_map_panel()
        if not hasattr(self, "_wiki_widget"):
            self._wiki_widget = LibraryPanel(self.knowledge, self._library_tree,
                                             self._library_chapters, self._library_used)
            self._wiki_widget.ask_about.connect(self._ask_about_article)
            self._wiki_widget.ask_in.connect(self._ask_about_passage)
            self._wiki_widget.open_chat.connect(self._open_chat_in)
            self.splitter.insertWidget(1, self._wiki_widget)
        self._chat_pane.hide()
        self.input_bar.hide()
        self.chats_panel.hide()            # Wikipedia isn't a chat
        self._wiki_widget.show()
        self._wiki_widget.focus_search()
        self.setWindowTitle(f"{self.config.assistant_name or 'Prometheus'} — Library")

    # ── The library mind map's data ───────────────────────────────────────

    def _library_tree(self):
        """Sections → folders → books, plus your notes, documents and Wikipedia."""
        from core.library import library_map, obsidian, titles, wiki_lookup
        from core.you.tabs import CROSS_TAB_DOMAINS
        index = getattr(self.knowledge, "index", None)
        counts = library_map.book_counts(
            index.path if index is not None and index.ready() else None,
            getattr(self.knowledge, "_fallback_chunks", None))
        try:
            from ui.dialogs.doc_context import PersonalDocIndex
            docs = [d.get("original_name", "") for d in PersonalDocIndex().all_docs()]
        except Exception:
            docs = []
        return library_map.build(self.tab_manager.tabs, counts, titles.title_for, obsidian.note_titles(),
                                 docs, wiki_lookup.article_count(), CROSS_TAB_DOMAINS)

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

    def _show_review_panel(self):
        from ui.panels.review_panel import ReviewPanel
        self._hide_messages_panel()
        self._hide_wiki_panel()
        self._hide_map_panel()
        if not hasattr(self, "_review_widget"):
            self._review_widget = ReviewPanel(self.memory)
            self._review_widget.changed.connect(self._on_review_changed)
            self.splitter.insertWidget(1, self._review_widget)
        self._chat_pane.hide()
        self.input_bar.hide()
        self.chats_panel.hide()
        self._review_widget.refresh()
        self._review_widget.show()
        self.setWindowTitle(f"{self.config.assistant_name or 'Prometheus'} — Review")

    def _hide_review_panel(self):
        if hasattr(self, "_review_widget"):
            self._review_widget.hide()

    def _on_review_changed(self, waiting: int = -1):
        """Tab label shows how many are waiting; accepted facts reach the side panel."""
        from core.you import claims
        if waiting < 0:
            waiting = claims.pending_count()
        self.tab_bar.set_label("review", f"Review ({waiting})" if waiting else "Review")
        self.sidebar.refresh()

    def _hide_wiki_panel(self):
        if hasattr(self, "_wiki_widget"):
            self._wiki_widget.hide()

    def _ask_about_article(self, title: str):
        """'Ask about this' in the Library → the chat section, asking about it."""
        if not title or self._generating:
            return
        self._load_tab("prometheus")
        self._on_send(f"Tell me about {title}")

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
            self.splitter.insertWidget(1, self._messages_widget)

        self._chat_pane.hide()
        self._messages_widget.show()
        self.input_bar.hide()
        self.setWindowTitle("Prometheus — Messages")

        # Update P2P name if user has set their name
        name = self.memory.data["user"].get("name")
        if name:
            self.p2p.identity.set_name(name)

    def _hide_messages_panel(self):
        if hasattr(self, '_messages_widget'):
            self._messages_widget.hide()
        self._chat_pane.show()
        self.input_bar.show()

    def _on_tab_selected(self, tab_id: str):
        if self._generating:
            self.tab_bar.set_active(self.tab_manager.active_tab_id)
            return  # Don't switch while generating
        if PHONE_LAYOUT and self.nav.isVisible():
            from ui.chat.nav_panel import NOT_CHATS
            if tab_id not in NOT_CHATS:
                # Phone: the menu stays open on this section's chats — tapping
                # one (or New chat) opens it; ☰ goes back to its open chat
                tab = self.tab_manager.get_tab(tab_id)
                self.tab_manager.set_active(tab_id)
                self.tab_bar.set_active(tab_id)
                self.chats_panel.refresh(tab)
                return
            self.nav.hide()                   # Library / Review: their own screen
            self._chats_btn.setChecked(False)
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
            if routing_plan.use_training_path:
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
        self._prepare_worker = PrepareWorker(self.pipeline, tab, user_input, routing_plan, trace)
        self._prepare_worker.progress.connect(
            lambda text: gen == self._generation_id and self.chat_view.show_researching(text))
        self._prepare_worker.prepared.connect(
            lambda prepared: gen == self._generation_id and self._answer_prepared(tab, prepared, trace))
        self._prepare_worker.failed.connect(
            lambda err: gen == self._generation_id and self._on_error(err))
        self._prepare_worker.start()

    def _answer_prepared(self, tab: Tab, prepared, trace):
        """The prompt is ready: show a clarifying question, or let the speaker talk."""
        self.chat_view.hide_researching()
        # Images and source names belong to THIS answer (never leftovers)
        self._answer_media = (prepared.images, prepared.sources)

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

        self._llm_worker = LLMWorker(
            self.llm, messages, prepared.system_prompt,   # fixed instructions only
            tab_id=tab.id,
            intent=prepared.intent,
        )
        self._llm_worker.token_received.connect(self._on_token)
        self._llm_worker.thinking.connect(lambda: self.chat_view.show_researching("Thinking it through"))
        self._llm_worker.response_done.connect(
            lambda full: self._on_response_done(tab, full)
        )
        self._llm_worker.error_occurred.connect(self._on_error)
        self._llm_worker.start()

    def _on_token(self, token: str):
        """Handle incoming token from LLM stream."""
        tracer.record_first_token()   # speak-start — only the first call counts
        self.chat_view.hide_researching()   # "Thinking it through…" ends with the first word
        self.chat_view.append_token(token)
        self.tts.on_token(token)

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
        self.tts.flush()
        trace = tracer.get_current()
        if trace and self.llm.last_stats:
            for k, v in self.llm.last_stats.items():
                setattr(trace, k, v)
        images, sources = getattr(self, "_answer_media", ([], []))
        self._answer_media = ([], [])
        if trace:   # which pictures went with the reply, for the log
            trace.images = [os.path.basename(p) for p in images or []]
        timing = self._finish_trace(full_response, tab)
        self.chat_view.replace_reply(full_response)
        self.chat_view.finish_assistant_message(
            image_paths=images or None, sources=sources or None, **timing
        )
        tab.add_message("assistant", full_response)
        if sources:
            tab.history[-1]["sources"] = list(sources)    # which books it drew on (Library mind map)
        self.chat_view.attach_last(tab.history[-1])
        if self.context_mgr.should_summarize(tab):
            QTimer.singleShot(1000, lambda: self._background_summarize(tab))
        self.tab_manager.save()
        self.chats_panel.refresh(tab)
        self._end_generation()
        note = getattr(self, "_learned_note", "")
        self._learned_note = ""
        self._say(note, 8000 if note else 0)
        self._notice_facts(getattr(self, "_last_user_text", ""))
        # The models kept swapping in and out of the graphics card → say so once
        if getattr(self.llm, "thrashing", False) and not getattr(self, "_told_thrashing", False):
            self._told_thrashing = True
            self._say(
                "Graphics card memory is nearly full (other programs are using it) — "
                "using one model for now so replies stay quick", 15000)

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

    def _on_error(self, error: str):
        tracer.discard()
        self.chat_view.hide_researching()
        self.chat_view.finish_assistant_message()
        self.chat_view.add_error(error)
        self._end_generation()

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
            self._say(self.stt.error or "Voice input isn't set up — run: python tools/setup_voice.py", 6000)
        else:
            self._voice_mode = True
            self._say("Voice conversation on — just talk. Click the mic to end it.", 6000)

    def _end_voice_mode(self):
        self._voice_mode = False
        if self.stt.listening:
            self.stt.cancel_listening()
        self._say("Voice conversation off", 3000)

    def _start_push_to_talk(self):
        """Send button held: listen until it's let go."""
        if self._voice_mode and self.stt.listening:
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

    def _show_quick_access(self):
        """Show quick access panel as overlay dialog."""
        from PySide6.QtWidgets import QDialog
        dialog = QDialog(self)
        dialog.setWindowTitle("Quick help")
        size_dialog(dialog, 500, 650, 560, 700)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)

        quick = QuickAccessWidget(dialog)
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

    def _show_reset_dialog(self):
        """Show reset options dialog."""
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel

        from ui import icons, theme
        from ui.layout_helpers import size_dialog
        dialog = QDialog(self)
        dialog.setWindowTitle("Reset")
        size_dialog(dialog, 400, 0, 420, 0)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(theme.GAP)
        layout.setContentsMargins(20, 20, 20, 20)

        title = icons.heading("What would you like to reset?", "rotate-ccw")
        layout.addWidget(title)

        note = QLabel(
            "These actions cannot be undone.\n"
            "A backup is saved automatically before clearing."
        )
        note.setObjectName("noteLabel")
        note.setWordWrap(True)
        layout.addWidget(note)

        # Reset current tab conversation
        tab = self.tab_manager.get_active_tab()
        tab_name = tab.name if tab else "section"

        # Every one of these destroys something: all marked as danger
        for text, icon, slot in ((f"Clear this {tab_name} chat", "trash-2", self._reset_tab),
                                 ("Clear all chats in every section", "trash-2", self._reset_all_tabs),
                                 ("Reset user memory", "brain", self._reset_memory),
                                 ("Full reset — wipe everything", "triangle-alert", self._reset_everything)):
            btn = QPushButton(text)
            btn.setObjectName("dangerBtn")
            icons.put(btn, icon, "danger")
            theme.fix_height(btn, "action")
            btn.clicked.connect(lambda _=False, f=slot: f(dialog))
            layout.addWidget(btn)

        layout.addSpacing(theme.GAP)
        foot = QHBoxLayout()
        foot.addStretch()
        cancel_btn = QPushButton("Cancel")
        theme.fix_height(cancel_btn, "action")
        cancel_btn.clicked.connect(dialog.reject)
        foot.addWidget(cancel_btn)
        layout.addLayout(foot)

        dialog.exec()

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
        visible = self.sidebar.isVisible()
        self.sidebar.setVisible(not visible)
        self._sidebar_btn.setChecked(not visible)
        if not PHONE_LAYOUT:
            self.config.info_open = not visible        # remembered next time
            self.config.save()
        if PHONE_LAYOUT:
            # Phone: Info swaps the chat for the situation panel
            self._chat_pane.setVisible(visible)
            self.input_bar.setVisible(visible)
            from ui import icons
            # Icon only on a phone: the panel icon, or the chat icon to go back
            icons.put(self._sidebar_btn, "message-circle" if not visible else "panel-right",
                      tip="Back to the chat" if not visible else "Show your situation panel")

    def _show_settings(self):
        from ui.dialogs.settings_dialog import SettingsDialog
        dialog = SettingsDialog(self.config, self.memory, self, obsidian_sync=self._obsidian_sync)
        dialog.exec()
        self.memory.save()
        self.config.save()
        from core.library import obsidian
        obsidian.set_vault(self.config.obsidian_vault, self.config.obsidian_use_notes)
        # Performance may have changed (Automatic keeps the hardware's last choice)
        self._apply_power(self.config.power_last or "full", self.config.power_reason,
                          self.config.hardware_summary, tell=False)
        # Apply changes now — no restart needed
        self._apply_assistant_name()
        self.llm.base_url = self.config.ollama_url.rstrip("/")
        self._check_ollama()
        if self.config.tts_voice:
            self.tts.set_voice(self.config.tts_voice)
        self._day_label.setText(self._get_day_string())
        # Dark or light, and the text size: the whole app redraws now
        from ui import theme
        from PySide6.QtWidgets import QApplication
        wanted = (theme.resolve(self.config.theme), self.config.text_scale, self.config.scanlines)
        if wanted != (theme.state.name, theme.state.scale, theme.state.scanlines):
            theme.apply(QApplication.instance(), self.config.theme, self.config.text_scale,
                        self.config.scanlines)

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
