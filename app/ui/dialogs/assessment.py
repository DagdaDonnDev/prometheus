"""
Situation check: five questions, then a priority list.
No prior knowledge needed. Every answer is a whole-row button; the
priorities are cards you can click or reach with Tab and Enter.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QScrollArea, QSizePolicy,
    QButtonGroup, QGridLayout
)
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import QProgressBar

from ui import icons, theme

from core.you.memory import Memory
from core.you.tabs import TabManager


# ── Question definitions ───────────────────────────────────────────────────

QUESTIONS = [
    {
        "id": "surroundings",
        "text": "What do you see around you?",
        "subtitle": "Look in every direction before answering",
        "options": [
            ("Forest / Woodland",    "forest"),
            ("Desert / Dry scrub",   "desert"),
            ("Coast / Beach",        "coastal"),
            ("Urban / Buildings",    "urban"),
            ("Grassland / Plains",   "grassland"),
            ("Snow / Ice",           "arctic"),
            ("Jungle / Rainforest",  "tropical"),
            ("Mountain / Highland",  "mountain"),
        ]
    },
    {
        "id": "temperature",
        "text": "What is the temperature roughly?",
        "subtitle": "Your best estimate right now",
        "options": [
            ("Freezing — breath visible, below 0°C",  "freezing"),
            ("Cold — below 10°C",                     "cold"),
            ("Mild — comfortable in light clothing",  "mild"),
            ("Hot — above 30°C, sweating",            "hot"),
            ("Burning — extreme heat, above 40°C",    "extreme_heat"),
        ]
    },
    {
        "id": "injury",
        "text": "Are you injured?",
        "subtitle": "Check your entire body carefully",
        "options": [
            ("No injuries",                               "none"),
            ("Minor — cuts, bruises, can walk fine",     "minor"),
            ("Moderate — pain, limited movement",        "moderate"),
            ("Serious — bleeding, broken bone, shock",   "serious"),
            ("Head injury / Confused / Disoriented",     "head"),
        ]
    },
    {
        "id": "companions",
        "text": "Are you alone?",
        "subtitle": "Include anyone you can see or hear",
        "options": [
            ("Completely alone",                         "alone"),
            ("With 1-3 others",                         "small_group"),
            ("Group of 4-10",                        "group"),
            ("Larger group / community",                "community"),
        ]
    },
    {
        "id": "supplies",
        "text": "What do you have with you?",
        "subtitle": "Check your pockets, bag, vehicle — everything",
        "options": [
            ("Nothing at all",                           "nothing"),
            ("Just this device",                         "device_only"),
            ("Basic bag / some supplies",                "basic_supplies"),
            ("Tools and equipment",                      "tools"),
            ("Vehicle with supplies",                    "vehicle"),
            ("Near a structure / building",              "shelter_available"),
        ]
    },
]


# An icon for every answer (same order of meaning as the words)
OPTION_ICONS = {
    "forest": "trees", "desert": "sun", "coastal": "waves", "urban": "building-2",
    "grassland": "wheat", "arctic": "snowflake", "tropical": "leaf", "mountain": "mountain",
    "freezing": "thermometer-snowflake", "cold": "snowflake", "mild": "cloud-sun", "hot": "sun",
    "extreme_heat": "flame",
    "none": "circle-check", "minor": "bandage", "moderate": "triangle-alert", "serious": "siren",
    "head": "brain",
    "alone": "user", "small_group": "users", "group": "users", "community": "house",
    "nothing": "x", "device_only": "smartphone", "basic_supplies": "backpack", "tools": "wrench",
    "vehicle": "car", "shelter_available": "house",
}
# Answers that mean danger now: their icon is drawn in the danger colour
DANGER_ANSWERS = {"freezing", "extreme_heat", "serious", "head"}


# ── Priority generation ────────────────────────────────────────────────────

def generate_priorities(answers: dict) -> list:
    """
    Generate immediate priority list from assessment answers.
    Returns list of (priority_num, icon, title, detail, tab_id) tuples.
    icon is an icon name; one ending in "!" is life-threatening now and is
    drawn in the danger colour.
    """
    priorities = []
    p = 1

    surroundings = answers.get("surroundings", "")
    temperature  = answers.get("temperature", "")
    injury       = answers.get("injury", "none")
    companions   = answers.get("companions", "alone")
    supplies     = answers.get("supplies", "nothing")

    # ── IMMEDIATE THREATS ──────────────────────────────────────────────────

    # Serious injury is always first
    if injury == "serious":
        priorities.append((p, "siren!", "Stop bleeding / treat injury",
            "You have a serious injury. This is your only priority right now. "
            "Apply direct pressure to any bleeding wound. Do not move if you "
            "suspect a spinal injury. Open Medical for step-by-step guidance.",
            "medical"))
        p += 1

    if injury == "head":
        priorities.append((p, "brain!", "Head injury — rest and monitor",
            "Do not exert yourself. Sit or lie down. Do not sleep for 2 hours "
            "if you lost consciousness. Watch for: worsening headache, vomiting, "
            "confusion, unequal pupils. Open Medical for concussion protocol.",
            "medical"))
        p += 1

    # Extreme temperatures are immediately life threatening
    if temperature == "freezing":
        priorities.append((p, "thermometer-snowflake!", "Prevent hypothermia — urgent",
            "Below freezing, you have 1-3 hours before hypothermia becomes fatal "
            "without shelter. Find or build wind/snow protection immediately. "
            "Insulate yourself from the ground — ground steals heat faster than air. "
            "Do NOT remove wet clothing in wind — get out of wind first.",
            "survival"))
        p += 1

    if temperature == "extreme_heat":
        priorities.append((p, "flame!", "Prevent heat stroke — urgent",
            "Extreme heat kills within hours. Find shade immediately — any shade. "
            "Stop all physical activity. Wet skin and fan if possible. "
            "Heat stroke signs: confusion, no sweating, red hot skin = emergency.",
            "survival"))
        p += 1

    # ── WATER ─────────────────────────────────────────────────────────────

    water_urgency = "droplet"
    water_detail = "You can survive 3 days without water but weakness begins in hours. "

    if surroundings == "desert" or temperature in ("hot", "extreme_heat"):
        water_urgency = "droplet!"
        water_detail = (
            "In heat/desert conditions water is critical within 1-2 hours. "
            "Look for: dry riverbeds (dig outer bend), animal trails at dawn/dusk, "
            "green vegetation patches, rock crevices after rain. "
        )
    elif surroundings == "arctic" or temperature == "freezing":
        water_detail = (
            "Never eat snow — it lowers core temperature dangerously. "
            "Melt snow first. Ice is better than snow (more water per volume). "
        )

    water_detail += "Open Survival and ask about water sources."
    priorities.append((p, water_urgency, "Find water",
        water_detail, "survival"))
    p += 1

    # ── SHELTER ───────────────────────────────────────────────────────────

    if supplies not in ("shelter_available", "vehicle") and temperature in ("freezing", "cold"):
        priorities.append((p, "tent", "Build shelter",
            "Cold kills faster than hunger. You need wind protection and ground insulation "
            "before nightfall. A debris hut takes 1-2 hours to build and can keep you "
            "alive in freezing temperatures. Open Survival for shelter instructions.",
            "survival"))
        p += 1
    elif supplies == "nothing" or supplies == "device_only":
        priorities.append((p, "tent", "Find shelter before dark",
            "Assess structures nearby — any roof and walls are better than open air. "
            "If none available, a natural windbreak (rock face, dense trees) buys time. "
            "Build more substantial shelter when water is secured.",
            "survival"))
        p += 1

    # ── FIRE ──────────────────────────────────────────────────────────────

    if temperature in ("freezing", "cold") or surroundings in ("forest", "mountain", "arctic"):
        priorities.append((p, "flame", "Make fire",
            "Fire provides warmth, water purification, signaling, and psychological comfort. "
            "Gather tinder (dry grass, bark shreds, dead leaves) before you need it. "
            "Even in wet conditions dry material exists — look under bark, inside dead wood. "
            "Open Survival and ask about fire starting methods.",
            "survival"))
        p += 1

    # ── INJURY MONITORING ─────────────────────────────────────────────────

    if injury == "minor":
        priorities.append((p, "bandage", "Clean and cover wounds",
            "Minor wounds become serious infections without treatment. "
            "Clean with boiled water, cover to keep clean. "
            "Watch for redness spreading beyond wound edges, increasing warmth, pus. "
            "Open Medical for wound care instructions.",
            "medical"))
        p += 1

    if injury == "moderate":
        priorities.append((p, "triangle-alert", "Assess and treat injury",
            "Your injury may worsen with activity. Assess what is limiting you. "
            "Fractures need splinting before you move. Wounds need cleaning. "
            "Open Medical for assessment and treatment.",
            "medical"))
        p += 1

    # ── COMPANIONS ────────────────────────────────────────────────────────

    if companions == "alone":
        priorities.append((p, "radio", "Signal for others",
            "Finding other people dramatically increases survival probability. "
            "Universal distress signal: 3 of anything — fires, whistle blasts, "
            "loud sounds. Signal fire smoke visible for kilometres. "
            "Move to high ground if possible — better visibility and signaling range.",
            "navigation"))
        p += 1

    # ── FOOD ──────────────────────────────────────────────────────────────

    priorities.append((p, "leaf", "Identify food sources",
        "You can survive 3 weeks without food but weakness begins in days. "
        "Do not eat anything you cannot positively identify. "
        f"In {surroundings or 'your environment'}: open Farm and ask "
        "what is safe to eat in your surroundings.",
        "farming"))
    p += 1

    # ── ORIENTATION ───────────────────────────────────────────────────────

    priorities.append((p, "compass", "Determine your location",
        "Even a rough location helps decisions. Look for: sun position (rises East, "
        "sets West), water flow direction (toward coast), terrain features visible "
        "at distance. Open Navigation and describe what you can see.",
        "navigation"))
    p += 1

    # ── COMMUNITY SPECIFIC ────────────────────────────────────────────────

    if companions in ("group", "community"):
        priorities.append((p, "users", "Organise your group",
            "Groups survive better than individuals but need structure. "
            "Immediately assign roles: water, fire, shelter, medical, scouting. "
            "Take a skills inventory — who knows what? "
            "Open Prometheus for group organisation guidance.",
            "prometheus"))
        p += 1

    # ── SUPPLIES SPECIFIC ─────────────────────────────────────────────────

    if supplies in ("tools", "vehicle", "basic_supplies"):
        priorities.append((p, "package", "Inventory your supplies",
            "List everything you have. Small items have unexpected value. "
            "Common overlooked resources: vehicle mirrors (signaling), "
            "seat foam (insulation), wiring (cordage), fuel (fire starting). "
            "Update your inventory in the Info panel.",
            "survival"))
        p += 1

    # ── PSYCHOLOGICAL ─────────────────────────────────────────────────────

    priorities.append((p, "message-circle", "Talk to Prometheus",
        "You are not alone. I am here to help you through every step of this. "
        "Ask me anything. If you need to think out loud, process what's happened, "
        "or just talk — open Prometheus. That is what I am here for.",
        "prometheus"))

    return priorities


# ── UI Widget ─────────────────────────────────────────────────────────────

class AssessmentWidget(QWidget):
    """
    Full-screen guided situation assessment.
    Emitted when complete with tab_id to navigate to.
    """
    assessment_complete = Signal(dict)    # answers dict
    navigate_to_tab = Signal(str)         # tab_id

    def __init__(self, memory: Memory, tab_manager: TabManager, parent=None):
        super().__init__(parent)
        self.memory = memory
        self.tab_manager = tab_manager
        self.answers = {}
        self.current_question = 0
        self._setup_ui()

    def _setup_ui(self):
        self.setObjectName("assessmentWidget")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Step 1: header — the name (same as the header button) and how far along
        # (the shared page header — ui/page_frame — with how far along on its right)
        from ui import page_frame
        top = QWidget()
        tl = page_frame.body_layout(top, (page_frame.MARGINS[0], page_frame.MARGINS[1], page_frame.MARGINS[2], 12))
        header = page_frame.PageHeader("Situation check", "clipboard-check", "Five quick questions about where "
                                       "you are and what you have — you get a list of what to do first.")
        self._progress = header.side
        header.set_side("Question 1 of 5")
        tl.addWidget(header)
        layout.addWidget(top)

        # Step 2: a thin progress bar (follows the window's width)
        self._progress_bar = QProgressBar()
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(4)
        self._progress_bar.setRange(0, 100)
        layout.addWidget(self._progress_bar)

        # Step 3: the question or the results
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("assessmentScroll")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        from core.app.platform_info import PHONE_LAYOUT
        side = 16 if PHONE_LAYOUT else page_frame.MARGINS[0]
        self._content_layout.setContentsMargins(side, 24, side, 24)
        self._content_layout.setSpacing(theme.GAP * 2)

        scroll.setWidget(self._content)
        layout.addWidget(scroll)

        # Step 4: Back and Skip at the bottom
        nav = QFrame()
        nav.setObjectName("assessmentNav")
        nav_layout = QHBoxLayout(nav)
        nav_layout.setContentsMargins(page_frame.MARGINS[0], 10, page_frame.MARGINS[2], 10)

        self._back_btn = QPushButton("Back")
        self._back_btn.setObjectName("quietBtn")
        icons.put(self._back_btn, "chevron-left")
        theme.fix_height(self._back_btn, "action")
        self._back_btn.clicked.connect(self._go_back)
        self._back_btn.setVisible(False)

        self._skip_btn = QPushButton("Skip")
        self._skip_btn.setObjectName("quietBtn")
        self._skip_btn.setToolTip("Close the situation check without answering")
        theme.fix_height(self._skip_btn, "action")
        self._skip_btn.clicked.connect(self._skip)

        nav_layout.addWidget(self._back_btn)
        nav_layout.addStretch()
        nav_layout.addWidget(self._skip_btn)
        layout.addWidget(nav)

        self._show_question(0)

    def _show_question(self, index: int):
        """Render a question with its options."""
        self._clear_content()
        q = QUESTIONS[index]

        self._progress.setText(f"Question {index + 1} of {len(QUESTIONS)}")
        self._update_progress_bar(index / len(QUESTIONS))
        self._back_btn.setVisible(index > 0)

        # Question text
        question_label = QLabel(q["text"])
        question_label.setObjectName("questionText")
        question_label.setWordWrap(True)
        self._content_layout.addWidget(question_label)

        # Subtitle
        subtitle = QLabel(q["subtitle"])
        subtitle.setObjectName("questionSubtitle")
        subtitle.setWordWrap(True)
        self._content_layout.addWidget(subtitle)

        self._content_layout.addSpacing(10)

        # Option buttons in grid
        grid = QGridLayout()
        grid.setSpacing(10)

        from core.app.platform_info import PHONE_LAYOUT
        cols = 1 if PHONE_LAYOUT else 2
        first = None
        for i, (label, value) in enumerate(q["options"]):
            btn = QPushButton(label)
            btn.setObjectName("optionBtn")
            theme.fix_height(btn, "foot")
            # The answer given last time is marked (going Back shows it): a
            # filled background and an amber icon, like every selection
            chosen = self.answers.get(q["id"]) == value
            tone = "danger" if value in DANGER_ANSWERS else ("accent" if chosen else "text_muted")
            icons.put(btn, OPTION_ICONS.get(value, "circle-help"), tone)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            if chosen:
                btn.setProperty("chosen", True)
            first = first or btn
            btn.clicked.connect(
                lambda checked, v=value: self._answer(v)
            )
            row, col = divmod(i, cols)
            grid.addWidget(btn, row, col)

        self._content_layout.addLayout(grid)
        self._content_layout.addStretch()
        if first is not None:
            first.setFocus()              # keyboard: Tab / arrows and Enter answer it

    def _answer(self, value: str):
        """Record answer and advance."""
        q = QUESTIONS[self.current_question]
        self.answers[q["id"]] = value
        self.current_question += 1

        if self.current_question >= len(QUESTIONS):
            self._show_results()
        else:
            self._show_question(self.current_question)

    def _go_back(self):
        if self.current_question > 0:
            self.current_question -= 1
            self._show_question(self.current_question)

    def _skip(self):
        """Skip assessment and go straight to app."""
        self.assessment_complete.emit({})

    def _show_results(self):
        """Show generated priority list."""
        self._clear_content()
        self._update_progress_bar(1.0)
        self._progress.setText("Done")
        self._back_btn.setVisible(False)
        self._skip_btn.setVisible(False)

        # Save answers to memory
        self._save_to_memory()

        priorities = generate_priorities(self.answers)

        # Title
        title = QLabel("Your immediate priorities")
        title.setObjectName("resultsTitle")
        self._content_layout.addWidget(title)

        subtitle = QLabel(
            "Act on these in order. Tap any item to open the section that helps with it."
        )
        subtitle.setObjectName("resultsSubtitle")
        subtitle.setWordWrap(True)
        self._content_layout.addWidget(subtitle)

        self._content_layout.addSpacing(10)

        # Priority cards
        for num, icon, title_text, detail, tab_id in priorities:
            card = self._make_priority_card(num, icon, title_text, detail, tab_id)
            self._content_layout.addWidget(card)

        # Begin button
        self._content_layout.addSpacing(20)
        begin_btn = QPushButton("Open Survival")
        begin_btn.setObjectName("beginBtn")
        icons.put(begin_btn, "flame", "on_accent")
        theme.fix_height(begin_btn, "foot")
        begin_btn.clicked.connect(
            lambda: self._finish("survival")
        )
        self._content_layout.addWidget(begin_btn)
        self._content_layout.addStretch()

    def _make_priority_card(self, num, icon, title_text, detail, tab_id) -> QFrame:
        """One priority: number, icon, what to do, why. Click it, or Tab to it and
        press Enter, to open the section that helps."""
        card = _PriorityCard(lambda t=tab_id: self._finish(t))
        card.setObjectName("priorityCard")

        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        # Number (plain — no filled circle)
        num_label = QLabel(str(num))
        num_label.setObjectName("priorityNum")
        num_label.setFixedWidth(24)
        num_label.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        layout.addWidget(num_label)

        # Icon: danger colour when it's life-threatening now
        urgent = icon.endswith("!")
        layout.addWidget(icons.label(QLabel(), icon.rstrip("!"), "danger" if urgent else "text_muted"),
                         0, Qt.AlignTop)

        # Text
        text_layout = QVBoxLayout()
        text_layout.setSpacing(4)
        title_label = QLabel(title_text)
        title_label.setObjectName("priorityTitle")
        text_layout.addWidget(title_label)
        detail_label = QLabel(detail)
        detail_label.setObjectName("priorityDetail")
        detail_label.setWordWrap(True)
        text_layout.addWidget(detail_label)
        layout.addLayout(text_layout, 1)

        layout.addWidget(icons.label(QLabel(), "chevron-right", "text_faint"), 0, Qt.AlignVCenter)
        if urgent:
            card.setProperty("urgent", True)
        return card

    def _save_to_memory(self):
        """Save assessment results to persistent memory."""
        surr = self.answers.get("surroundings", "")
        temp = self.answers.get("temperature", "")

        location_hints = {
            "forest":   "Temperate forest",
            "desert":   "Desert region",
            "coastal":  "Coastal area",
            "urban":    "Urban area",
            "grassland":"Grassland / plains",
            "arctic":   "Arctic / subarctic",
            "tropical": "Tropical rainforest",
            "mountain": "Mountain / highland",
        }
        if surr and not self.memory.data["user"]["location_estimate"]:
            self.memory.data["user"]["location_estimate"] = location_hints.get(surr, surr)

        # Set medical alert if injured
        injury = self.answers.get("injury", "none")
        if injury in ("serious", "moderate"):
            self.memory.set_alert("medical_condition", f"Injury reported: {injury}")

        self.memory.add_moment("Situation assessment completed")
        self.memory.data["user"]["assessment_done"] = True   # stop offering it
        # The answers, so the status screen can show the top priorities later
        self.memory.data["user"]["assessment_answers"] = dict(self.answers)
        self.memory.save()

    def _clear_content(self):
        while self._content_layout.count():
            item = self._content_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _update_progress_bar(self, fraction: float):
        self._progress_bar.setValue(int(round(fraction * 100)))

    def _finish(self, tab_id: str):
        self.assessment_complete.emit(self.answers)
        self.navigate_to_tab.emit(tab_id)


class _PriorityCard(QFrame):
    """A card that acts like a button: click, or Enter / Space when it has focus."""

    def __init__(self, on_press):
        super().__init__()
        self._on_press = on_press
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._on_press()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._on_press()
        else:
            super().keyPressEvent(event)
