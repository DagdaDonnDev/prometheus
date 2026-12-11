"""
Skills: what you've done towards rebuilding, stage by stage, and what that
unlocks next. Tick a skill (click anywhere on its row) to mark it done.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QFrame, QSizePolicy,
    QCheckBox, QToolTip
)
from PySide6.QtCore import Qt, Signal

from core.you.memory import Memory
from ui import icons, theme


def _section_name(tab_id: str) -> str:
    """The section's name as the menu shows it ("navigation" → "Navigate")."""
    from core.you.tabs import DEFAULT_TABS
    return next((t.name for t in DEFAULT_TABS if t.id == tab_id), tab_id.capitalize())


# ── Skill tree data ────────────────────────────────────────────────────────

SKILL_TREE = [
    {
        "stage": "Stage 0",
        "name": "Immediate Survival",
        "days": "Day 1-3",
        "skills": [
            {"id": "s0_water",    "name": "Find and purify water",         "requires": [],              "tab": "survival"},
            {"id": "s0_shelter",  "name": "Build emergency shelter",       "requires": [],              "tab": "survival"},
            {"id": "s0_fire",     "name": "Start fire without matches",    "requires": [],              "tab": "survival"},
            {"id": "s0_food",     "name": "Identify safe food sources",    "requires": [],              "tab": "farming"},
            {"id": "s0_medical",  "name": "Basic wound care",             "requires": [],              "tab": "medical"},
            {"id": "s0_navigate", "name": "Determine cardinal directions", "requires": [],              "tab": "navigation"},
        ]
    },
    {
        "stage": "Stage 1",
        "name": "Stone Age",
        "days": "Week 1-2",
        "skills": [
            {"id": "s1_tools",    "name": "Make stone tools (flint knapping)",  "requires": ["s0_fire"],    "tab": "build"},
            {"id": "s1_cordage",  "name": "Make rope and cordage",              "requires": [],             "tab": "build"},
            {"id": "s1_trap",     "name": "Set snares and deadfall traps",      "requires": ["s1_cordage"], "tab": "farming"},
            {"id": "s1_bow",      "name": "Make bow and arrows",                "requires": ["s1_cordage"], "tab": "build"},
            {"id": "s1_preserve", "name": "Smoke and dry food",                 "requires": ["s0_fire"],    "tab": "farming"},
            {"id": "s1_medicine", "name": "Basic herbal medicine",              "requires": [],             "tab": "medical"},
            {"id": "s1_hide",     "name": "Process animal hide",                "requires": ["s1_tools"],   "tab": "build"},
        ]
    },
    {
        "stage": "Stage 2",
        "name": "Neolithic",
        "days": "Weeks 2-8",
        "skills": [
            {"id": "s2_pottery",  "name": "Make and fire clay pottery",        "requires": ["s0_fire"],              "tab": "build"},
            {"id": "s2_crops",    "name": "Plant first crops",                 "requires": ["s0_water"],             "tab": "farming"},
            {"id": "s2_animals",  "name": "Begin animal domestication",        "requires": ["s2_crops"],             "tab": "farming"},
            {"id": "s2_shelter2", "name": "Build permanent shelter",           "requires": ["s1_tools", "s1_cordage"],"tab": "build"},
            {"id": "s2_ferment",  "name": "Fermentation (food + drink)",       "requires": ["s2_pottery"],           "tab": "farming"},
            {"id": "s2_soap",     "name": "Make soap from ash and fat",        "requires": ["s0_fire"],              "tab": "chemistry"},
            {"id": "s2_loom",     "name": "Spin and weave textiles",           "requires": ["s1_cordage"],           "tab": "build"},
            {"id": "s2_candle",   "name": "Make candles or oil lamps",         "requires": ["s2_animals"],           "tab": "build"},
        ]
    },
    {
        "stage": "Stage 3",
        "name": "Bronze Age",
        "days": "Months 2-6",
        "skills": [
            {"id": "s3_charcoal", "name": "Charcoal production (earth kiln)", "requires": ["s0_fire"],              "tab": "chemistry"},
            {"id": "s3_copper",   "name": "Smelt copper from ore",            "requires": ["s3_charcoal"],          "tab": "chemistry"},
            {"id": "s3_bronze",   "name": "Make bronze (copper + tin)",       "requires": ["s3_copper"],            "tab": "chemistry"},
            {"id": "s3_bellows",  "name": "Build forge bellows",              "requires": ["s1_hide"],              "tab": "build"},
            {"id": "s3_casting",  "name": "Cast metal in clay moulds",        "requires": ["s3_copper", "s2_pottery"],"tab": "chemistry"},
            {"id": "s3_wheel",    "name": "Make wheel and axle",              "requires": ["s2_shelter2"],          "tab": "build"},
            {"id": "s3_irrigate", "name": "Build irrigation channels",        "requires": ["s3_wheel"],             "tab": "farming"},
            {"id": "s3_beehive",  "name": "Keep bees (honey + wax)",          "requires": ["s2_crops"],             "tab": "farming"},
        ]
    },
    {
        "stage": "Stage 4",
        "name": "Iron Age",
        "days": "Months 4-12",
        "skills": [
            {"id": "s4_iron",     "name": "Smelt iron (bloomery furnace)",    "requires": ["s3_bellows", "s3_charcoal"], "tab": "chemistry"},
            {"id": "s4_steel",    "name": "Make steel (iron + carbon)",       "requires": ["s4_iron"],                  "tab": "chemistry"},
            {"id": "s4_tools2",   "name": "Forge iron tools and weapons",     "requires": ["s4_iron"],                  "tab": "build"},
            {"id": "s4_mill",     "name": "Build water or wind mill",         "requires": ["s3_wheel", "s2_shelter2"],  "tab": "build"},
            {"id": "s4_plow",     "name": "Iron plough — large scale farming","requires": ["s4_tools2"],                "tab": "farming"},
            {"id": "s4_writing",  "name": "Writing system for records",       "requires": [],                           "tab": "prometheus"},
            {"id": "s4_glass",    "name": "Make glass (sand + ash + heat)",   "requires": ["s3_charcoal"],              "tab": "chemistry"},
            {"id": "s4_roads",    "name": "Build roads and bridges",          "requires": ["s4_tools2"],                "tab": "build"},
        ]
    },
    {
        "stage": "Stage 5",
        "name": "Medieval",
        "days": "Year 1-2",
        "skills": [
            {"id": "s5_lenses",   "name": "Grind lenses (glasses, optics)", "requires": ["s4_glass"],              "tab": "electronics"},
            {"id": "s5_paper",    "name": "Make paper from plant fibre",    "requires": ["s4_writing"],            "tab": "build"},
            {"id": "s5_printing", "name": "Movable type printing press",    "requires": ["s5_paper", "s4_tools2"], "tab": "build"},
            {"id": "s5_distill",  "name": "Distillation (alcohol, medicine)","requires": ["s2_ferment", "s2_pottery"],"tab": "chemistry"},
            {"id": "s5_gunpowder","name": "Gunpowder (mining, defense)",    "requires": ["s3_charcoal"],           "tab": "chemistry"},
            {"id": "s5_compass",  "name": "Make magnetic compass",          "requires": [],                        "tab": "navigation"},
            {"id": "s5_clock",    "name": "Build pendulum clock",           "requires": ["s4_tools2"],             "tab": "electronics"},
            {"id": "s5_antibio",  "name": "Penicillin from bread mould",    "requires": ["s5_distill"],            "tab": "medical"},
        ]
    },
    {
        "stage": "Stage 6",
        "name": "Industrial",
        "days": "Years 2-5",
        "skills": [
            {"id": "s6_steam",    "name": "Build steam engine",             "requires": ["s4_steel", "s5_clock"],  "tab": "electronics"},
            {"id": "s6_lathe",    "name": "Precision machining (lathe)",    "requires": ["s6_steam"],              "tab": "build"},
            {"id": "s6_cement",   "name": "Make cement and concrete",       "requires": ["s4_iron"],               "tab": "build"},
            {"id": "s6_fertilize","name": "Fertiliser production",          "requires": ["s6_steam"],              "tab": "farming"},
            {"id": "s6_photo",    "name": "Photography (silver salts)",     "requires": ["s5_lenses"],             "tab": "chemistry"},
            {"id": "s6_telegraph","name": "Build telegraph system",         "requires": ["s6_steam"],              "tab": "electronics"},
        ]
    },
    {
        "stage": "Stage 7",
        "name": "Electrical Age",
        "days": "Years 5-10",
        "skills": [
            {"id": "s7_generator","name": "Build electrical generator",     "requires": ["s4_steel"],             "tab": "electronics"},
            {"id": "s7_battery",  "name": "Build lead-acid battery",        "requires": ["s7_generator"],         "tab": "electronics"},
            {"id": "s7_motor",    "name": "Build electric motor",           "requires": ["s7_generator"],         "tab": "electronics"},
            {"id": "s7_radio",    "name": "Build spark gap radio",          "requires": ["s7_generator"],         "tab": "electronics"},
            {"id": "s7_solar",    "name": "Wire salvaged solar panels",     "requires": ["s7_battery"],           "tab": "electronics"},
            {"id": "s7_lighting", "name": "Electric lighting system",       "requires": ["s7_generator"],         "tab": "electronics"},
        ]
    },
]


class SkillCard(QFrame):
    """One skill. The whole row ticks it (when its requirements are done)."""
    toggled = Signal(str, bool)  # skill_id, completed

    def __init__(self, skill: dict, completed: bool, unlocked: bool, tab_id: str, parent=None):
        super().__init__(parent)
        self.skill = skill
        self.skill_id = skill["id"]
        self.tab_id = skill.get("tab", "survival")

        theme.fix_height(self, "action")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(theme.GAP)

        self._check = QCheckBox()
        self._check.setChecked(completed)
        self._check.toggled.connect(self._ticked)
        layout.addWidget(self._check)

        self._name = QLabel(skill["name"])
        layout.addWidget(self._name)
        layout.addStretch()

        self._lock = icons.label(QLabel(), "lock", "text_faint", "chip")
        self._lock.setToolTip("Needs: " + ", ".join(_skill_name(r) for r in skill.get("requires", [])))
        layout.addWidget(self._lock)

        if skill.get("tab"):
            tab_label = QLabel(_section_name(skill["tab"]))
            tab_label.setObjectName("skillTab")
            tab_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            tab_label.setMinimumWidth(70)
            layout.addWidget(tab_label)
        self.set_state(completed, unlocked)

    def set_state(self, completed: bool, unlocked: bool):
        """Done, open, or locked — updated in place (the list doesn't jump)."""
        self.completed, self.unlocked = completed, unlocked
        self._check.blockSignals(True)
        self._check.setChecked(completed)
        self._check.blockSignals(False)
        self._check.setEnabled(unlocked or completed)
        self._lock.setVisible(not unlocked and not completed)
        self._name.setObjectName("skillName" if (unlocked or completed) else "skillNameLocked")
        self.setObjectName("skillCardDone" if completed else "skillCard" if unlocked else "skillCardLocked")
        self.setCursor(Qt.PointingHandCursor if (unlocked or completed) else Qt.ArrowCursor)
        for w in (self, self._name):
            w.style().unpolish(w)
            w.style().polish(w)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._check.isEnabled():
            self._check.toggle()

    def _ticked(self, checked: bool):
        self.toggled.emit(self.skill_id, checked)


def _skill_name(skill_id: str) -> str:
    for stage in SKILL_TREE:
        for sk in stage["skills"]:
            if sk["id"] == skill_id:
                return sk["name"]
    return skill_id


class SkillTreeWidget(QWidget):
    navigate_to_tab = Signal(str)

    def __init__(self, memory: Memory, parent=None):
        super().__init__(parent)
        self.memory = memory
        self._completed = set(
            memory.data.get("progress", {}).get("completed", [])
        )
        self._cards = []
        self._counts = []
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Step 1: heading (same name as the header button) and the total
        # (the shared page header — ui/page_frame — with the total on its right)
        from ui import page_frame
        top = QWidget()
        tl = page_frame.body_layout(top, (page_frame.MARGINS[0], page_frame.MARGINS[1], page_frame.MARGINS[2], 0))
        header = page_frame.PageHeader("Skills", "layers", "What to learn, stage by stage — tick a skill off "
                                       "when you can do it. Locked ones open once the skills before them are done.")
        self._stats_label = header.side
        self._stats_label.show()
        tl.addWidget(header)
        layout.addWidget(top)

        # Step 2: the stages
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("chatScroll")
        content = QWidget()
        self._content_layout = QVBoxLayout(content)
        self._content_layout.setContentsMargins(page_frame.MARGINS[0], 12, page_frame.MARGINS[2], 24)
        self._content_layout.setSpacing(12)
        for stage_data in SKILL_TREE:
            self._content_layout.addWidget(self._make_stage(stage_data))
        self._content_layout.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)
        self._update_stats()

    def _make_stage(self, stage_data: dict) -> QFrame:
        frame = QFrame()
        frame.setObjectName("stageCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        # Stage heading: name, when, how many done
        header_row = QHBoxLayout()
        stage_label = QLabel(f"{stage_data['stage']}: {stage_data['name']}")
        stage_label.setObjectName("stageTitle")
        days_label = QLabel(stage_data["days"])
        days_label.setObjectName("infoLabel")
        count_label = QLabel("")
        count_label.setObjectName("stageCount")
        header_row.addWidget(stage_label)
        header_row.addStretch()
        header_row.addWidget(days_label)
        header_row.addSpacing(theme.GAP)
        header_row.addWidget(count_label)
        layout.addLayout(header_row)
        self._counts.append((stage_data, count_label, frame))

        for skill in stage_data["skills"]:
            card = SkillCard(skill, skill["id"] in self._completed, self._is_unlocked(skill),
                             skill.get("tab", ""))
            card.toggled.connect(self._on_skill_toggled)
            layout.addWidget(card)
            self._cards.append(card)
        return frame

    def _is_unlocked(self, skill: dict) -> bool:
        """Check if all requirements are completed."""
        return all(req in self._completed for req in skill.get("requires", []))

    def _on_skill_toggled(self, skill_id: str, completed: bool):
        if completed:
            self._completed.add(skill_id)
        else:
            self._completed.discard(skill_id)
        self.memory.data["progress"]["completed"] = list(self._completed)
        self.memory.save()
        # Every card's state in place — the list keeps its scroll position
        for card in self._cards:
            card.set_state(card.skill_id in self._completed, self._is_unlocked(card.skill))
        self._update_stats()

    def _update_stats(self):
        total = sum(len(s["skills"]) for s in SKILL_TREE)
        done = sum(1 for s in SKILL_TREE for k in s["skills"] if k["id"] in self._completed)
        pct = int(done / total * 100) if total > 0 else 0
        self._stats_label.setText(f"{done} of {total} skills ({pct}%)")
        for stage_data, label, frame in self._counts:
            skills = stage_data["skills"]
            n = sum(1 for k in skills if k["id"] in self._completed)
            label.setText(f"{n} of {len(skills)} done")
            frame.setProperty("complete", n == len(skills))      # a finished stage gets a green bar
            frame.style().unpolish(frame)
            frame.style().polish(frame)
