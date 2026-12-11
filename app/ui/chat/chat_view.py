"""
Chat view - displays conversation messages.
Supports streaming token append and image display.
"""

from pathlib import Path
from typing import List

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QScrollArea, QLabel,
    QFrame, QHBoxLayout, QSizePolicy, QPushButton,
    QDialog
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QPixmap

from core.you.tabs import Tab
from PySide6.QtCore import Signal
from core.app.platform_info import PHONE_LAYOUT
from ui import icons, theme


def icon_line(name: str, text: str, object_name: str, tone: str = "text_muted",
              left: int = 0) -> QWidget:
    """A small line in the chat: an icon, then the words (both from the theme)."""
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(left, 0, 0, 0)
    lay.setSpacing(6)
    ic = icons.label(QLabel(), name, tone, "chip")
    lay.addWidget(ic, 0, Qt.AlignTop)
    words = QLabel(text)
    words.setObjectName(object_name)
    words.setWordWrap(True)
    lay.addWidget(words, 1)
    row.words = words
    row.icon = ic
    return row


class ImagePanel(QFrame):
    """
    What an answer is drawing on, shown under it — always open.

    Step 1: where it's from — a button per source ("Bushcraft Manual,
            p. 112"): a click opens the book at that page with the passage
            marked, the Wikipedia article, or the note (source to page, owner
            2026-12-04). Older answers without records: one "From:" line.
    Step 2: the page image of the top source, shown straight away
    Step 3: up to two more pages as small thumbnails
    Click any image to see it full size.
    """
    source_clicked = Signal(dict)

    KIND_ICONS = {"book": "book-open", "wiki": "globe", "note": "notebook"}

    MAIN_WIDTH  = 260 if PHONE_LAYOUT else 320
    THUMB_WIDTH = 110

    def __init__(self, image_paths: List[str] = None, sources: List[str] = None, parent=None,
                 links: List[dict] = None):
        super().__init__(parent)
        self.setObjectName("imagePanel")
        image_paths = [p for p in (image_paths or []) if Path(p).exists()][:3]

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 0, 8, 6)
        layout.setSpacing(6)

        # Step 1
        openable = [l for l in (links or []) if l.get("kind") in self.KIND_ICONS]
        if openable:
            head = QLabel("From")
            head.setObjectName("sourceLine")
            layout.addWidget(head)
            for link in links:
                if link.get("kind") not in self.KIND_ICONS:
                    layout.addWidget(icon_line("book-open", link.get("label", ""), "sourceLine"))
                    continue
                btn = QPushButton(link.get("label", ""))
                btn.setObjectName("quietBtn")
                btn.setCursor(Qt.PointingHandCursor)
                symbol = self.KIND_ICONS[link.get("kind")]
                tip = {"book": "Open the book at this page", "wiki": "Open the article",
                       "note": "Open the note"}[link.get("kind")]
                icons.put(btn, symbol, "text_muted", tip=tip)
                theme.fix_height(btn, "row")
                btn.clicked.connect(lambda _=False, l=link: self.source_clicked.emit(l))
                layout.addWidget(btn, 0, Qt.AlignLeft)
        elif sources:
            layout.addWidget(icon_line("book-open", "From: " + " · ".join(sources), "sourceLine"))

        if not image_paths:
            return

        # Step 2
        main = self._image_label(image_paths[0], self.MAIN_WIDTH)
        if main:
            layout.addWidget(main, 0, Qt.AlignLeft)

        # Step 3
        if len(image_paths) > 1:
            row = QHBoxLayout()
            row.setSpacing(6)
            for path in image_paths[1:]:
                thumb = self._image_label(path, self.THUMB_WIDTH)
                if thumb:
                    row.addWidget(thumb)
            row.addStretch()
            layout.addLayout(row)

    def _image_label(self, img_path: str, width: int):
        pixmap = QPixmap(img_path)
        if pixmap.isNull():
            return None
        pixmap = pixmap.scaledToWidth(width, Qt.SmoothTransformation)
        lbl = QLabel()
        lbl.setObjectName("sourceImage")
        lbl.setPixmap(pixmap)
        lbl.setFixedSize(pixmap.width(), pixmap.height())
        lbl.setCursor(Qt.PointingHandCursor)
        lbl.setToolTip("Click to see the full page")
        lbl.mousePressEvent = lambda e, p=img_path: self._open_fullsize(p)
        return lbl

    def _open_fullsize(self, img_path: str):
        """Full page in a dark dialog, scaled to fit the screen."""
        from PySide6.QtWidgets import QScrollArea
        dialog = QDialog(self)
        dialog.setWindowTitle("Source page")
        pixmap = QPixmap(img_path)
        if pixmap.isNull():
            return
        screen = self.screen().availableGeometry() if self.screen() else None
        max_w = min(900, (screen.width() - 80) if screen else 900)
        if pixmap.width() > max_w:
            pixmap = pixmap.scaledToWidth(max_w, Qt.SmoothTransformation)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea()
        img_lbl = QLabel()
        img_lbl.setPixmap(pixmap)
        scroll.setWidget(img_lbl)
        layout.addWidget(scroll)
        max_h = (screen.height() - 120) if screen else 900
        dialog.resize(pixmap.width() + 40, min(pixmap.height() + 40, max_h))
        dialog.exec()


class MessageBubble(QFrame):
    """
    One message. Right-click it (press and hold on a phone) for:
      Copy · Edit (your messages) · Retry (the last reply) · Delete
    (There used to be a ⋯ button that appeared on hover — showing it narrowed
    the message, so the text re-wrapped under the pointer. Owner: "not a fan".)
    """
    action = Signal(str, object)          # ("copy"|"edit"|"retry"|"delete", message dict)

    def __init__(self, role: str, content: str = "", parent=None):
        super().__init__(parent)
        self.role = role
        self.msg = None                   # the tab-history entry this bubble shows
        self.can_retry = lambda: False    # set by ChatView: only the last reply
        self.setObjectName(f"bubble_{role}")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)

        self._raw = content                    # the text as written (a reply is shown tidied: for_display)
        self._label = QLabel(self._shown(content))
        self._label.setWordWrap(True)
        self._label.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        self._label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._label.setContextMenuPolicy(Qt.NoContextMenu)   # right-click → our menu
        # Phone: press and hold the message for the menu
        from ui.layout_helpers import press_and_hold
        press_and_hold(self._label, self._show_menu)

        # Replies are shown as formatted text — bold, lists, headings — the way
        # the model writes them (they showed as raw **stars** and ### marks).
        # Yours stay exactly as typed.
        self._label.setTextFormat(Qt.MarkdownText if role == "assistant" else Qt.PlainText)

        # Yours: a soft bubble on the right. Replies: plain text across the
        # column, like a page — easier to read than a box
        if role == "user":
            layout.setContentsMargins(14, 10, 14, 10)
            self._label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
            layout.addWidget(self._label)
        else:
            layout.setContentsMargins(2, 4, 2, 4)
            layout.addWidget(self._label)

    # ── Actions ────────────────────────────────────────────────────────────

    def contextMenuEvent(self, event):
        self._show_menu(event.globalPos())

    def menu_actions(self) -> list:
        """Names of what the menu offers right now (also used by tests)."""
        names = ["copy"]
        if self.msg is not None:
            if self.role == "user":
                names.append("edit")
            elif self.can_retry():
                names.append("retry")
            names.append("delete")
        return names

    def _show_menu(self, where):
        from PySide6.QtWidgets import QMenu
        labels = {"copy": "Copy", "edit": "Edit", "retry": "Retry", "delete": "Delete"}
        marks = {"copy": "copy", "edit": "pencil", "retry": "rotate-ccw", "delete": "trash-2"}
        menu = QMenu(self)
        for name in self.menu_actions():
            if name == "delete":
                menu.addSeparator()
            act = menu.addAction(icons.icon(marks[name], "danger" if name == "delete" else "text_muted"),
                                 labels[name])
            act.triggered.connect(lambda _=False, n=name: self.action.emit(n, self.msg or {"content": self.get_text()}))
        menu.exec(where)

    def fit_width(self, max_width: int):
        """
        Your bubble: as wide as the text (up to max_width), so short messages
        aren't squeezed onto two lines or cut off.
        """
        # The style sheet's font (the reading size) only applies once the label
        # is polished; measured before that, the text was narrower than drawn
        # and a two-word message wrapped onto two lines
        self._label.ensurePolished()
        fm = self._label.fontMetrics()
        longest = max((fm.horizontalAdvance(line) for line in (self._label.text() or " ").split("\n")),
                      default=0)
        inner = max_width - 28
        # A fixed width (text + padding, at most max_width): the words wrap
        # inside it. A minimum width alone cut long messages off at the edge.
        self.setFixedWidth(min(longest + 6, inner) + 28)

    def _shown(self, text: str) -> str:
        # Replies: code without ``` marks is fenced, "# lines" outside code aren't
        # giant headings (owner's snake script, 2026-12-10). Yours: as typed.
        if self.role != "assistant":
            return text
        from core.ai.reply_format import for_display
        return for_display(text)

    def append_text(self, text: str):
        self._raw += text
        self._label.setText(self._shown(self._raw))

    def set_text(self, text: str):
        self._raw = text
        self._label.setText(self._shown(text))

    def get_text(self) -> str:
        return self._raw


class ChatView(QWidget):
    suggestion_clicked   = Signal(str)   # a "try asking" question was tapped
    assessment_requested = Signal()      # the situation-check card was tapped
    message_action       = Signal(str, object)   # copy / edit / retry / delete, message dict
    source_clicked       = Signal(dict)          # a source under an answer: open it there
    app_clicked          = Signal(str)           # "Open <app>" under a reply that made one: its slug

    def __init__(self, parent=None):
        super().__init__(parent)
        self._shown_from = 0              # first message drawn (long chats: the newest only)
        self._earlier_btn = None
        self._current_bubble: MessageBubble = None
        self._welcome = None
        # Set by the window: returns True while the situation check hasn't been done
        self.check_pending = lambda: False
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._tab_info = QLabel("")
        self._tab_info.setObjectName("tabInfo")
        self._tab_info.setAlignment(Qt.AlignCenter)
        self._tab_info.setFixedHeight(30)
        self._tab_info.hide()   # the tab bar already shows which tab is open
        layout.addWidget(self._tab_info)

        self._summary_bar = QPushButton("View conversation summary")
        self._summary_bar.setObjectName("summaryBar")
        icons.put(self._summary_bar, "file-text", kind="chip")
        theme.fix_height(self._summary_bar, "row")
        self._summary_bar.hide()
        self._summary_bar.clicked.connect(self._show_summary)
        layout.addWidget(self._summary_bar)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setObjectName("chatScroll")
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        # Messages sit in a centred reading column (easier on the eyes than
        # lines running the full width of a big window)
        self._messages_widget = QWidget()
        self._messages_widget.setObjectName("messagesWidget")
        centre = QHBoxLayout(self._messages_widget)
        centre.setContentsMargins(0, 0, 0, 0)
        column = QWidget()
        column.setObjectName("messagesColumn")
        if not PHONE_LAYOUT:
            column.setMaximumWidth(820)
        centre.addStretch()
        centre.addWidget(column, 100)
        centre.addStretch()
        self._messages_layout = QVBoxLayout(column)
        self._messages_layout.setContentsMargins(*((12, 12, 12, 12) if PHONE_LAYOUT else (24, 20, 24, 20)))
        self._messages_layout.setSpacing(14)
        self._messages_layout.addStretch()

        self._scroll.setWidget(self._messages_widget)
        layout.addWidget(self._scroll)

        self._current_tab: Tab = None

    def load_tab(self, tab: Tab):
        """Load all messages from a tab."""
        self._current_tab = tab
        self._tab_info.setText(tab.name)

        if tab.summary:
            self._summary_bar.show()
        else:
            self._summary_bar.hide()

        self._clear_messages()

        # Only the newest messages are drawn; "Show earlier messages" adds
        # more. Chats are never cut now, and drawing 200 messages froze the
        # window for ~0.9 s every time the chat was opened.
        self._shown_from = max(0, len(tab.history) - self.SHOW_AT_ONCE)
        for msg in tab.history[self._shown_from:]:
            bubble = self._new_bubble(msg["role"], msg["content"])
            bubble.msg = msg
            self._place(bubble, self._messages_layout.count() - 1)
            self._place_sources(msg, self._messages_layout.count() - 1)
        self._update_earlier_button()

        # Empty tab → welcome panel. The situation check is only offered in
        # Survival, so someone who just wants to chat isn't pushed into it.
        if not tab.history:
            from ui.chat.welcome import WelcomePanel
            self._welcome = WelcomePanel(
                tab, show_check=(tab.id == "survival" and self.check_pending())
            )
            self._welcome.suggestion_clicked.connect(self.suggestion_clicked)
            self._welcome.assessment_requested.connect(self.assessment_requested)
            self._messages_layout.insertWidget(0, self._welcome)

        QTimer.singleShot(50, self._scroll_to_bottom)

    SHOW_AT_ONCE = 40

    def _update_earlier_button(self):
        """The "Show earlier messages" button at the top, while there are any."""
        btn = getattr(self, "_earlier_btn", None)
        if self._shown_from <= 0:
            if btn is not None:
                btn.hide()
                btn.setParent(None)
                btn.deleteLater()
                self._earlier_btn = None
            return
        if btn is None:
            btn = QPushButton()
            btn.setObjectName("earlierBtn")
            theme.fix_height(btn, "row")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(self._show_earlier)
            self._messages_layout.insertWidget(0, btn, 0, Qt.AlignHCenter)
            self._earlier_btn = btn
        btn.setText(f"Show earlier messages ({self._shown_from} more)")

    def _show_earlier(self):
        """Step 1: draw the next older messages above the ones shown.
        Step 2: keep the view where it was (the new ones are above it)."""
        tab = self._current_tab
        if tab is None or self._shown_from <= 0:
            return
        bar = self._scroll.verticalScrollBar()
        before = bar.maximum() - bar.value()
        start = max(0, self._shown_from - self.SHOW_AT_ONCE)
        at = 1                                                     # under the button
        for msg in tab.history[start:self._shown_from]:
            bubble = self._new_bubble(msg["role"], msg["content"])
            bubble.msg = msg
            self._place(bubble, at)
            at += 1 + self._place_sources(msg, at + 1)
        self._shown_from = start
        self._update_earlier_button()
        QTimer.singleShot(0, lambda: bar.setValue(max(0, bar.maximum() - before)))

    def _place_sources(self, msg: dict, index: int) -> int:
        """A saved answer's sources, still clickable after a restart. Returns how
        many widgets went in (0 or 1)."""
        if msg.get("role") != "assistant":
            return 0
        placed = 0
        links = msg.get("source_links")
        if links:
            panel = ImagePanel(None, None, links=links)
            panel.source_clicked.connect(self.source_clicked)
            self._messages_layout.insertWidget(index, panel)
            placed += 1
        # A high-risk answer's check (core/answers/verify), as it was shown
        check = msg.get("unchecked")
        if check and check.get("note"):
            from ui.chat.check_note import CheckNote
            self._messages_layout.insertWidget(index + placed, CheckNote(check["note"], check.get("lines", [])))
            placed += 1
        # An app it made: Open (the right bar can be closed)
        if msg.get("app"):
            self._messages_layout.insertWidget(index + placed, self._app_row(msg["app"]))
            placed += 1
        return placed

    def _app_row(self, record: dict):
        from ui.chat.app_row import AppRow
        row = AppRow(record)
        row.open_requested.connect(self.app_clicked)
        return row

    def add_app_row(self, record: dict):
        """Under the reply that just made an app."""
        return self.add_card(self._app_row(record))

    def _hide_welcome(self):
        """The first message replaces the welcome panel."""
        if self._welcome is not None:
            self._welcome.hide()
            self._welcome.deleteLater()
            self._welcome = None

    def _clear_messages(self):
        self._pending_tokens = ""                 # (words of a reply that was stopped)
        self._welcome = None
        self._earlier_btn = None          # (deleted with the rest below)
        self.hide_researching()
        layout = self._messages_layout
        while layout.count() > 1:
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.hide()                 # off screen now, not after the next event loop
                w.setParent(None)
                w.deleteLater()

    def _new_bubble(self, role: str, content: str) -> MessageBubble:
        """Every bubble reports its menu actions through message_action."""
        bubble = MessageBubble(role, content)
        bubble.action.connect(self.message_action)
        bubble.can_retry = lambda b=bubble: (
            b.msg is not None and self._current_tab is not None and
            bool(self._current_tab.history) and self._current_tab.history[-1] is b.msg and
            b.role == "assistant"
        )
        self._last_bubble = bubble
        return bubble

    def attach_last(self, msg: dict):
        """Tie the newest bubble to the history entry just saved for it."""
        b = getattr(self, "_last_bubble", None)
        if b is not None and b.msg is None:
            b.msg = msg

    def add_message(self, role: str, content: str):
        self._hide_welcome()
        self._place(self._new_bubble(role, content), self._messages_layout.count() - 1)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def _place(self, bubble, index: int):
        """Yours hugs the right edge and is only as wide as it needs to be
        (an opened chat showed them full width); replies run across the column."""
        if bubble.role == "user":
            bubble.fit_width(320 if PHONE_LAYOUT else 580)
            # In a row pushed right (an aligned item keeps a one-line height,
            # so a wrapped message was cut off)
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addStretch()
            lay.addWidget(bubble)
            self._messages_layout.insertWidget(index, row)
        else:
            self._messages_layout.insertWidget(index, bubble)

    def start_assistant_message(self):
        self._hide_welcome()
        self._current_bubble = self._new_bubble("assistant", "")
        self._messages_layout.insertWidget(
            self._messages_layout.count() - 1, self._current_bubble
        )
        QTimer.singleShot(50, self._scroll_to_bottom)

    # Words as they arrive are drawn together, at most every 70 ms: each draw
    # lays out the whole formatted reply again, and drawing every word cost 6 s
    # over a 546-token answer (25 ms a word by the end, while a graphics card
    # writes one every ~7 ms) — the window fell behind the model and stuttered.
    TOKEN_DRAW_MS = 70

    def append_token(self, token: str):
        if not self._current_bubble:
            return
        self._pending_tokens = getattr(self, "_pending_tokens", "") + token
        if not getattr(self, "_draw_queued", False):
            self._draw_queued = True
            QTimer.singleShot(self.TOKEN_DRAW_MS, self._draw_tokens)

    def _draw_tokens(self):
        """The words that came in since the last draw, in one go."""
        self._draw_queued = False
        pending, self._pending_tokens = getattr(self, "_pending_tokens", ""), ""
        if pending and self._current_bubble is not None:
            self._current_bubble.append_text(pending)
            self._scroll_to_bottom()

    def replace_reply(self, text: str):
        """The reply as it finally is (a repeated step at the end was cut off)."""
        self._draw_tokens()
        if self._current_bubble is not None and self._current_bubble.get_text() != text:
            self._current_bubble.set_text(text)

    def finish_assistant_message(self, image_paths: List[str] = None,
                                 first_token_ms: int = 0, response_ms: int = 0,
                                 breakdown: str = "", sources: List[str] = None,
                                 links: List[dict] = None):
        """
        Mark current streaming message as complete.
        If image_paths provided, attach an image panel below the bubble.
        If timing is given, add a small stamp: speak-start first, full time second.
        """
        self._draw_tokens()                       # the last words, before it's closed
        self._current_bubble = None

        if first_token_ms:
            stamp = QWidget()
            row = QHBoxLayout(stamp)
            row.setContentsMargins(2, 0, 0, 0)
            row.setSpacing(4)
            parts = [("volume-2", f"{first_token_ms}ms")]
            if response_ms and response_ms != first_token_ms:
                parts.append(("check", f"{response_ms}ms"))
            for i, (name, words) in enumerate(parts):
                if i:
                    row.addSpacing(10)
                row.addWidget(icons.label(QLabel(), name, "text_faint", "chip"))
                t = QLabel(words)
                t.setObjectName("timingStamp")
                row.addWidget(t)
            row.addStretch()
            stamp.setToolTip(
                "Speaker: when you started hearing the reply · Tick: when it finished"
                + (f"\n{breakdown}" if breakdown else "")
            )
            self._messages_layout.insertWidget(
                self._messages_layout.count() - 1, stamp
            )
        if self._current_tab and self._current_tab.summary:
            self._summary_bar.show()

        # What the answer drew on: source names and page images
        if image_paths or sources or links:
            panel = ImagePanel(image_paths, sources, links=links)
            panel.source_clicked.connect(self.source_clicked)
            self._messages_layout.insertWidget(
                self._messages_layout.count() - 1, panel
            )
            QTimer.singleShot(50, self._scroll_to_bottom)

    def show_researching(self, text: str):
        """
        Small working line in the chat ("Researching voltage divider…"),
        replaced by the answer. Dots animate so it's clearly busy.
        """
        self._hide_welcome()
        if getattr(self, "_research_label", None) is None:
            self._research_label = icon_line("search", "", "researchLine")
            self._messages_layout.insertWidget(self._messages_layout.count() - 1, self._research_label)
            self._research_dots = 0
            self._research_timer = QTimer(self)
            self._research_timer.timeout.connect(self._tick_researching)
            self._research_timer.start(400)
        self._research_text = text
        self._tick_researching()
        QTimer.singleShot(50, self._scroll_to_bottom)

    def _tick_researching(self):
        self._research_dots = (self._research_dots + 1) % 4
        self._research_label.words.setText(self._research_text + "." * self._research_dots)

    def hide_researching(self):
        if getattr(self, "_research_label", None) is not None:
            self._research_timer.stop()
            self._research_label.deleteLater()
            self._research_label = None

    def add_verdict_bar(self, options: dict, on_choice):
        """
        Row of buttons under a derivation asking whether it was right.
        options: {verdict_key: button label}. on_choice(verdict_key) is called
        once, then the row replaces itself with a short note.
        """
        from PySide6.QtWidgets import QGridLayout

        bar = QFrame()
        bar.setObjectName("verdictBar")
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(2, 2, 8, 2)
        outer.setSpacing(4)

        # Desktop: one row. Phone: question on top, buttons in a 2×2 grid
        # (a single row is wider than a phone screen).
        grid = QGridLayout()
        grid.setSpacing(6)
        prompt = QLabel("Was this right?")
        prompt.setObjectName("infoLabel")
        if PHONE_LAYOUT:
            outer.addWidget(prompt)
        else:
            grid.addWidget(prompt, 0, 0)
        outer.addLayout(grid)

        buttons = []

        def choose(key):
            for w in buttons + [prompt]:
                w.deleteLater()
            done = QLabel(f"Marked: {options[key]}")
            done.setObjectName("infoLabel")
            outer.addWidget(done)
            on_choice(key)

        for i, (key, label) in enumerate(options.items()):
            btn = QPushButton(label)
            btn.setObjectName("navBtn")
            theme.fix_height(btn, "row")
            btn.clicked.connect(lambda _=False, k=key: choose(k))
            buttons.append(btn)
            if PHONE_LAYOUT:
                grid.addWidget(btn, i // 2, i % 2)
            else:
                grid.addWidget(btn, 0, i + 1)
        if not PHONE_LAYOUT:
            grid.setColumnStretch(len(options) + 1, 1)

        self._messages_layout.insertWidget(self._messages_layout.count() - 1, bar)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def add_card(self, widget):
        """A widget of its own in the conversation (the sandbox's code card)."""
        self._messages_layout.insertWidget(self._messages_layout.count() - 1, widget)
        QTimer.singleShot(50, self._scroll_to_bottom)
        return widget

    def add_note(self, text: str):
        """Small neutral note between messages (e.g. why a derivation fell back)."""
        note = QLabel(_without_emoji(text))
        note.setObjectName("chatNote")
        note.setWordWrap(True)
        self._messages_layout.insertWidget(self._messages_layout.count() - 1, note)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def add_error(self, error: str):
        line = icon_line("triangle-alert", _without_emoji(error), "chatError", "danger")
        self._messages_layout.insertWidget(self._messages_layout.count() - 1, line)
        self._scroll_to_bottom()

    def _scroll_to_bottom(self):
        scrollbar = self._scroll.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _show_summary(self):
        if self._current_tab and self._current_tab.summary:
            from PySide6.QtWidgets import QMessageBox
            msg = QMessageBox(self)
            msg.setWindowTitle(f"{self._current_tab.name} — Conversation Summary")
            msg.setText(self._current_tab.summary)
            msg.exec()


def _without_emoji(text: str) -> str:
    """Notes are words only: a leading emoji or symbol from older callers is dropped."""
    import re
    return re.sub(r"^[\W_]+(?=\w)", "", text.strip(), flags=re.UNICODE) if text else text
