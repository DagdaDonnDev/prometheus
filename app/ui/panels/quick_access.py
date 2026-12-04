"""
Quick help: the most urgent questions, one tap each, no typing.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QToolButton, QScrollArea,
    QSizePolicy
)
from PySide6.QtCore import Qt, Signal

from ui import icons, theme


# ── Quick action definitions ───────────────────────────────────────────────

QUICK_ACTIONS = [
    # Row 1 — Immediate survival
    {
        "icon": "droplet",
        "label": "Water",
        "prompt": "I need water right now. What are my immediate options for finding and purifying water?",
        "tab": "survival",
    },
    {
        "icon": "flame",
        "label": "Fire",
        "prompt": "I need to start a fire now. What is the fastest reliable method with natural materials?",
        "tab": "survival",
    },
    {
        "icon": "tent",
        "label": "Shelter",
        "prompt": "I need emergency shelter now. What can I build quickly with what is around me?",
        "tab": "survival",
    },
    {
        "icon": "leaf",
        "label": "Food",
        "prompt": "What is safe to eat in my surroundings right now? How do I identify edible plants?",
        "tab": "farming",
    },

    # Row 2 — Medical
    {
        "icon": "droplets",
        "label": "Bleeding",
        "prompt": "Someone is bleeding seriously. What do I do right now to stop it?",
        "tab": "medical",
    },
    {
        "icon": "thermometer",
        "label": "Fever",
        "prompt": "Someone has a high fever with no medicine available. What do I do?",
        "tab": "medical",
    },
    {
        "icon": "bone",
        "label": "Fracture",
        "prompt": "I think someone has a broken bone. How do I assess and splint it without medical equipment?",
        "tab": "medical",
    },
    {
        "icon": "bug",
        "label": "Infection",
        "prompt": "A wound is showing signs of infection. What do I do without antibiotics?",
        "tab": "medical",
    },

    # Row 3 — Navigation and situation
    {
        "icon": "compass",
        "label": "Find north",
        "prompt": "How do I find north right now without a compass?",
        "tab": "navigation",
    },
    {
        "icon": "map-pin",
        "label": "Where am I",
        "prompt": "I don't know where I am. Walk me through how to determine my rough location from what I can observe.",
        "tab": "navigation",
    },
    {
        "icon": "radio",
        "label": "Signal",
        "prompt": "How do I signal for help or other survivors? What are the most visible methods?",
        "tab": "navigation",
    },
    {
        "icon": "cloud-sun",
        "label": "Weather",
        "prompt": "How do I read the weather without instruments? What signs tell me what is coming?",
        "tab": "navigation",
    },

    # Row 4 — Build and resources
    {
        "icon": "zap",
        "label": "Power",
        "prompt": "How do I generate basic electricity from available materials without a grid?",
        "tab": "electronics",
    },
    {
        "icon": "wrench",
        "label": "Tools",
        "prompt": "How do I make basic tools from raw materials when I have nothing to start with?",
        "tab": "build",
    },
    {
        "icon": "flask-conical",
        "label": "Soap",
        "prompt": "How do I make soap from ash and fat? Give me the complete process.",
        "tab": "chemistry",
    },
    {
        "icon": "beer",
        "label": "Ferment",
        "prompt": "How do I ferment food or make alcohol safely from what I have available?",
        "tab": "farming",
    },
]


class QuickButton(QToolButton):
    """
    One question, one tap: a large whole-tile button (icon and name).
    A real button, so Tab, Enter and Space reach it as well as a click.
    Medical ones carry the danger colour on their icon — they're emergencies.
    """
    triggered = Signal(str, str)  # prompt, tab_id

    def __init__(self, action: dict, parent=None):
        super().__init__(parent)
        self.prompt = action["prompt"]
        self.tab_id = action["tab"]
        self.setObjectName("quickBtn")
        self.setText(action["label"])
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        theme.fix_height(self, "foot")
        icons.put(self, action["icon"], "danger" if action["tab"] == "medical" else "text_muted",
                  kind="toolbar")
        self.setToolTip(action["prompt"])
        self.clicked.connect(lambda: self.triggered.emit(self.prompt, self.tab_id))


class QuickAccessWidget(QWidget):
    """
    Quick help: sixteen urgent questions in four groups, two to a row.
    """
    action_triggered = Signal(str, str)  # prompt, tab_id

    def __init__(self, parent=None, ai_ready=lambda: True):
        super().__init__(parent)
        self._ai_ready = ai_ready
        self._setup_ui()

    def _setup_ui(self):
        from PySide6.QtWidgets import QStackedWidget
        from ui.panels.guides import GuideList, GuideView
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # A guide opens in place of the list (Esc / All guides comes back)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(20, 20, 20, 20)
        self.guide_view = GuideView(self._ai_ready)
        hv.addWidget(self.guide_view)
        self.guide_view.back.connect(lambda: self.stack.setCurrentIndex(0))
        self.guide_view.open_guide.connect(self.open_guide)
        self.guide_view.ask.connect(self.action_triggered)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("chatScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(20, 20, 20, 20)
        content_layout.setSpacing(theme.GAP)

        # Step 1: the heading — what this is
        content_layout.addWidget(icons.heading("Quick help", "life-buoy", step="heading"))

        # Step 1b: step-by-step guides — fixed words, no AI needed, so they work
        # when the models can't (owner, 2026-12-04)
        head = icons.heading("Step by step — works without the AI", "list-checks")
        head.text_label.setObjectName("groupHeading")
        content_layout.addWidget(head)
        self.guide_list = GuideList()
        self.guide_list.picked.connect(self.open_guide)
        content_layout.addWidget(self.guide_list)
        content_layout.addSpacing(theme.GAP)
        hint = QLabel("Or ask the AI — tap one to ask it straight away.")
        hint.setObjectName("hint")
        content_layout.addWidget(hint)

        # Step 2: the groups, each a heading and a 2-column grid
        sections = [
            ("Survival",          "flame",       QUICK_ACTIONS[0:4]),
            ("Medical",           "heart-pulse", QUICK_ACTIONS[4:8]),
            ("Navigation",        "compass",     QUICK_ACTIONS[8:12]),
            ("Build and resources", "hammer",    QUICK_ACTIONS[12:16]),
        ]
        self.buttons = []
        for section_name, icon, actions in sections:
            content_layout.addSpacing(theme.GAP)
            head = icons.heading(section_name, icon)
            head.text_label.setObjectName("groupHeading")
            content_layout.addWidget(head)
            grid = QGridLayout()
            grid.setSpacing(theme.GAP)
            for i, action in enumerate(actions):
                btn = QuickButton(action)
                btn.triggered.connect(self.action_triggered)
                row, col = divmod(i, 2)
                grid.addWidget(btn, row, col)
                self.buttons.append(btn)
            content_layout.addLayout(grid)

        content_layout.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)
        self.stack.addWidget(page)
        self.stack.addWidget(holder)

    def open_guide(self, key: str):
        from core.app import guides
        if key in guides.BY_KEY:
            self.guide_view.open(key)
            self.stack.setCurrentIndex(1)
