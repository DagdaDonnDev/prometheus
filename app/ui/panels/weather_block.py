"""
"Today here": the usual weather for this month, frost, sunrise and sunset,
first and last light, the moon, and the latest report — one icon line each.
Used by the Map's spot panel and the Info panel (core/app/weather.py does
the work; this only shows it).
"""

from PySide6.QtWidgets import QWidget, QVBoxLayout

from core.app import weather
from ui.chat.chat_view import icon_line


class WeatherBlock(QWidget):
    def __init__(self, show_zone: bool = True, parent=None):
        super().__init__(parent)
        self.show_zone = show_zone
        self.today = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._rows = {}
        for key, icon, tone in (("zone", "leaf", "text_muted"), ("normal", "thermometer", "text_muted"),
                                ("frost", "snowflake", "warning"), ("sun", "sunrise", "text_muted"),
                                ("light", "sun", "text_muted"), ("moon", "moon", "text_muted"),
                                ("report", "cloud-rain", "text_muted")):
            row = icon_line(icon, "", "infoValue", tone)
            row.hide()
            lay.addWidget(row)
            self._rows[key] = row

    def show_for(self, lat: float, lon: float, log: weather.WeatherLog = None):
        """Step 1: work it out; Step 2: one line per thing there is to say."""
        t = weather.here(lat, lon, log or weather.shared_log())
        self.today = t
        latest = t.latest()
        report = t.report_line(latest) if latest else (
            "Last report: " + t.report_line(t.reports[0])[len("Reported "):] if t.reports
            else "No weather reported here yet")
        words = {"zone": f"Climate: {t.zone}" if (t.zone and self.show_zone) else "",
                 "normal": t.normal, "frost": t.frost, "sun": t.sun, "light": t.light,
                 "moon": t.moon, "report": report}
        for key, row in self._rows.items():
            row.words.setText(words[key])
            row.setVisible(bool(words[key]))
        return t
