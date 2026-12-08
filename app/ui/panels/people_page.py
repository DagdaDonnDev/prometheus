"""
You › People (roadmap item 4): one card per person in the group.

Left: everyone, with Add person. Right: the chosen card — name, relation, skills,
allergies, conditions, medications, blood type, carrying capacity, notes. Every
change is saved on its own (a moment after you stop typing) to the person's
file, memory/people/<Name>.md, which Obsidian also gets (core/you/people.py).
Lists (skills, allergies …) are written with commas between.
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFormLayout, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from core.you.people import FIELDS, LIST_FIELDS, People, Person
from ui import icons, theme

BLOOD_TYPES = ["", "O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"]
HINTS = {
    "relation": "brother, friend, neighbour…",
    "skills": "first aid, carpentry, hunting — commas between",
    "allergies": "penicillin, nuts — commas between",
    "conditions": "asthma, diabetes — commas between",
    "medications": "insulin, salbutamol — commas between",
    "carrying capacity": "80 kg",
}


class PeoplePage(QWidget):
    changed = Signal()                 # a card was added, changed or deleted

    def __init__(self, people: People = None, parent=None):
        super().__init__(parent)
        self.people = people or People()
        self._current = ""             # the name of the card being edited
        self._loading = False
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(600)
        self._later.timeout.connect(self._save)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 18)
        outer.setSpacing(12)
        outer.addWidget(icons.heading("People", "contact", "heading"))
        intro = QLabel("A card for each person in your group. Medical answers take allergies, conditions "
                       "and medications into account; answers that name someone read their card.")
        intro.setObjectName("infoValue")
        intro.setWordWrap(True)
        outer.addWidget(intro)

        body = QHBoxLayout()
        body.setSpacing(16)
        outer.addLayout(body, 1)

        # Step 1: the list and Add person
        left = QVBoxLayout()
        self._add = QPushButton("Add person")
        self._add.setObjectName("primaryBtn")
        icons.put(self._add, "user-round", "on_accent")
        theme.fix_height(self._add, "action")
        self._add.clicked.connect(self._add_person)
        left.addWidget(self._add)
        self._list = QListWidget()
        self._list.setMinimumWidth(200)
        self._list.setMaximumWidth(260)
        self._list.currentItemChanged.connect(self._picked)
        left.addWidget(self._list, 1)
        body.addLayout(left)

        # Step 2: the card
        self._empty = QLabel("No one here yet. Add the people in your group — their allergies and "
                             "medications matter most when someone's hurt.")
        self._empty.setObjectName("infoValue")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignTop)
        self._card = QFrame()
        self._card.setObjectName("card")
        form = QFormLayout(self._card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(10)
        self._name = QLineEdit()
        form.addRow("Name", self._name)
        self._fields = {}
        for key, label, is_list in FIELDS:
            if key == "blood type":
                box = QComboBox()
                box.setEditable(True)
                box.addItems(BLOOD_TYPES)
                box.currentTextChanged.connect(self._soon)
            else:
                box = QLineEdit()
                box.setPlaceholderText(HINTS.get(key, ""))
                box.textEdited.connect(self._soon)
            self._fields[key] = box
            form.addRow(label, box)
        self._notes = QPlainTextEdit()
        self._notes.setPlaceholderText("Anything else — a bad knee, how they sleep, who to tell if…")
        self._notes.setFixedHeight(120)
        self._notes.textChanged.connect(self._soon)
        form.addRow("Notes", self._notes)
        self._name.editingFinished.connect(self._save)
        row = QHBoxLayout()
        self._saved = QLabel("")
        self._saved.setObjectName("infoValue")
        row.addWidget(self._saved)
        row.addStretch()
        self._delete = QPushButton("Delete card")
        self._delete.setObjectName("quietBtn")
        icons.put(self._delete, "trash-2")
        theme.fix_height(self._delete, "row")
        self._delete.clicked.connect(self._delete_person)
        row.addWidget(self._delete)
        form.addRow(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 0, 0)
        hv.addWidget(self._empty)
        hv.addWidget(self._card)
        hv.addStretch()
        scroll.setWidget(holder)
        body.addWidget(scroll, 1)
        theme.fit_controls(self)                       # field heights (set in code, not the style sheet)
        self.refresh()

    # ── Showing ─────────────────────────────────────────────────────────────

    def refresh(self, select: str = ""):
        """Re-read the cards (Obsidian or the AI may have changed them)."""
        select = select or self._current
        self._list.blockSignals(True)
        self._list.clear()
        people = self.people.all()
        for p in people:
            item = QListWidgetItem(icons.icon("user-round"), p.name)
            item.setData(Qt.UserRole, p.name)
            if p.get("relation"):
                item.setToolTip(p.get("relation"))
            self._list.addItem(item)
        self._list.blockSignals(False)
        self._empty.setVisible(not people)
        self._card.setVisible(bool(people))
        if not people:
            self._current = ""
            return
        row = next((i for i, p in enumerate(people) if p.name.lower() == select.lower()), 0)
        self._list.setCurrentRow(row)
        self._show(people[row])

    def _picked(self, item, _old=None):
        if item is None:
            return
        self._save()                                   # anything typed on the last card first
        person = self.people.get(item.data(Qt.UserRole))
        if person:
            self._show(person)

    def _show(self, person: Person):
        self._loading = True
        self._current = person.name
        self._name.setText(person.name)
        for key, box in self._fields.items():
            value = ", ".join(person.get(key)) if key in LIST_FIELDS else person.get(key)
            if isinstance(box, QComboBox):
                box.setCurrentText(value)
            else:
                box.setText(value)
        self._notes.setPlainText(person.notes)
        self._saved.setText("")
        self._loading = False

    # ── Changing ────────────────────────────────────────────────────────────

    def _soon(self, *_):
        if not self._loading and self._current:
            self._later.start()

    def _save(self):
        """Step 3: what's on the card → the person's file (renaming moves it)."""
        self._later.stop()
        if self._loading or not self._current:
            return
        old = self.people.get(self._current)
        if old is None:
            return
        name = self._name.text().strip() or self._current
        fields = dict(old.fields)
        for key, box in self._fields.items():
            text = box.currentText() if isinstance(box, QComboBox) else box.text()
            fields[key] = [v.strip() for v in text.split(",") if v.strip()] if key in LIST_FIELDS else text.strip()
        person = Person(name=name, fields=fields, notes=self._notes.toPlainText().strip())
        if person.to_text() == old.to_text():
            return
        try:
            self.people.save(person, old_name=self._current)
        except ValueError as e:
            self._saved.setText(str(e))
            self._name.setText(self._current)
            return
        renamed = name != self._current
        self._current = name
        self._saved.setText("Saved")
        if renamed:
            self.refresh(name)
        self.changed.emit()

    def _add_person(self):
        self._save()
        name, ok = QInputDialog.getText(self, "Add person", "Their name:")
        name = (name or "").strip()
        if not ok or not name:
            return
        try:
            self.people.add(name)
        except ValueError as e:
            self._saved.setText(str(e))
            self.refresh(name)
            return
        self.refresh(name)
        self._fields["relation"].setFocus()
        self.changed.emit()

    def _delete_person(self):
        if not self._current:
            return
        from ui.layout_helpers import confirm_danger
        if not confirm_danger(self, "Delete card", f"Delete {self._current}'s card? Their file goes too.",
                              "Delete card"):
            return
        self.people.delete(self._current)
        self._current = ""
        self.refresh()
        self.changed.emit()
