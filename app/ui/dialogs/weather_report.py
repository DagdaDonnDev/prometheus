"""
Report the weather — what you can see right now, for one spot.

Opened from the Map ("Report weather here") and the Info panel ("Report
weather", for where you are). Everything is optional except the sky; the
temperature only counts when it was measured. Recent reports near the spot
are listed underneath, each with a delete button.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QComboBox, QDoubleSpinBox,
    QCheckBox, QLineEdit, QPushButton, QWidget, QFrame,
)

from core.app import weather
from ui import icons, theme
from ui.layout_helpers import size_dialog, confirm_danger


class WeatherReportDialog(QDialog):
    def __init__(self, lat: float, lon: float, place: str = "", log: weather.WeatherLog = None, parent=None):
        super().__init__(parent)
        self.lat, self.lon, self.place = lat, lon, place
        self.log = log or weather.shared_log()
        self.saved_id = None
        self.setWindowTitle("Report weather")
        size_dialog(self, 380, 420, 440, 560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(theme.GAP * 2)

        # Step 1: where, and what's normal for comparison
        lay.addWidget(icons.heading(place or f"{lat:.3f}, {lon:.3f}", "cloud-sun"))
        today = weather.here(lat, lon, self.log)
        if today.normal:
            hint = QLabel(today.normal)
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            lay.addWidget(hint)

        # Step 2: what you see
        form = QFormLayout()
        form.setSpacing(theme.GAP * 2)
        temp_row = QWidget()
        tr = QHBoxLayout(temp_row)
        tr.setContentsMargins(0, 0, 0, 0)
        self.temp = QDoubleSpinBox()
        self.temp.setRange(-60, 60)
        self.temp.setDecimals(0)
        self.temp.setSuffix(" °C")
        if today.normals:
            m = today.month - 1
            self.temp.setValue(round(today.normals.mean(m)))      # start at the usual, not 0
        # Only a measured temperature is asked for: the box appears when ticked
        self.measured = QCheckBox("I measured it")
        self.measured.setChecked(False)
        self.measured.toggled.connect(self._measured)
        self.temp.hide()
        tr.addWidget(self.temp, 1)
        tr.addWidget(self.measured)
        tr.addStretch()
        form.addRow("Temperature", temp_row)

        def combo(options):
            c = QComboBox()
            c.addItems(options)
            return c
        self.sky = combo(weather.SKIES)
        self.falling = combo(weather.FALLING)
        self.wind = combo(weather.WINDS)
        form.addRow("Sky", self.sky)
        form.addRow("Rain / snow", self.falling)
        form.addRow("Wind", self.wind)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Anything else (optional)")
        self.note.setMaxLength(160)
        form.addRow("Note", self.note)
        lay.addLayout(form)

        # Step 3: recent reports near here
        self._recent = QVBoxLayout()
        self._recent.setSpacing(4)
        lay.addLayout(self._recent)
        self._fill_recent()
        lay.addStretch()

        # Step 4: Cancel / Save
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("quietBtn")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save report")
        save.setObjectName("primaryBtn")
        save.setDefault(True)
        save.clicked.connect(self._save)
        for b in (cancel, save):
            theme.fix_height(b, "action")
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay.addLayout(btns)
        theme.fit_controls(self)

    def _measured(self, on: bool):
        self.temp.setVisible(on)
        if on:
            self.temp.setFocus()
            self.temp.selectAll()

    def _fill_recent(self):
        while self._recent.count():
            item = self._recent.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
        reports = self.log.near(self.lat, self.lon)
        if not reports:
            return
        head = QLabel("Recent reports near here")
        head.setObjectName("groupHeading")
        self._recent.addWidget(head)
        for r in reports[:5]:
            row = QFrame()
            row.setObjectName("infoRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 2, 2, 2)
            words = QLabel(f"{weather.ago(r.when)}: {r.words()}")
            words.setObjectName("infoValue")
            words.setWordWrap(True)
            rl.addWidget(words, 1)
            rm = QPushButton()
            rm.setObjectName("quietBtn")
            theme.fix_square(rm, "row")
            icons.put(rm, "trash-2", tip="Delete this report")
            rm.clicked.connect(lambda _=False, rid=r.id: self._delete(rid))
            rl.addWidget(rm, 0, Qt.AlignTop)
            self._recent.addWidget(row)

    def _delete(self, report_id: int):
        if confirm_danger(self, "Delete report", "Delete this weather report?", "Delete report"):
            self.log.delete(report_id)
            self._fill_recent()

    def _save(self):
        self.saved_id = self.log.add(
            self.lat, self.lon, self.place,
            temp_c=self.temp.value() if self.measured.isChecked() else None,
            sky=self.sky.currentText(), falling=self.falling.currentText(),
            wind=self.wind.currentText(), note=self.note.text())
        self.accept()
