"""
You › Status: one glance, no typing (owner, 2026-12-04 — the Pip-Boy idea).

Step 1: anything urgent first — the memory's alerts (an injury, danger, a
        critical shortage) in a card with a red bar
Step 2: cards in two columns —
          Where you are   the place, coordinates, ground height
          Daylight        light left (or until sunrise), sunrise / sunset, moon
          Today here      the month's usual weather, frost, any report
          Water           the nearest water on the map: how far, which way
          Your priorities the top three from the situation check
          Battery         how much is left, charging or not, low power mode
          Waypoints       the nearest one, and your trail
          Journal         the newest entry
          Team skills     every skill, certification, language and tool on the people cards, with
                          how many people have it (the skills bank)
Step 3: refreshed when shown, and every minute while it stays open
"""

from datetime import date, datetime, timedelta, timezone

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from core.app import battery, coords, sky, waypoints
from ui import icons, theme


from core.app.sky import daylight_words  # noqa: E402,F401 (kept importable from here)


class _Card(QFrame):
    def __init__(self, title: str, icon: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(14, 12, 14, 12)
        self.v.setSpacing(6)
        self.v.addWidget(icons.heading(title, icon, "title"))
        self.big = QLabel()
        self.big.setWordWrap(True)
        self.big.setStyleSheet(f"font-size: {int(theme.font_px('heading'))}px; font-weight: 700;")
        self.v.addWidget(self.big)
        self.lines = QLabel()
        self.lines.setObjectName("infoValue")
        self.lines.setWordWrap(True)
        self.lines.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.v.addWidget(self.lines)

    def set(self, big: str, lines: str = ""):
        self.big.setText(big)
        self.big.setVisible(bool(big))
        self.lines.setText(lines)
        self.lines.setVisible(bool(lines))


class StatusPage(QWidget):
    open_map = Signal()                # "Set where you are" → the Map
    open_check = Signal()              # "Do the situation check"

    def __init__(self, memory, where, engine=None, config=None, parent=None):
        super().__init__(parent)
        self.memory, self.where, self.engine, self.config = memory, where, engine, config
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        from ui import page_frame
        v = page_frame.body_layout(body)
        header = page_frame.PageHeader("Status", "gauge", "Where you are, the light, the weather, water and "
                                       "what to do first — at a glance.")
        self.clock = header.side                   # the day and time, on the header's right
        self.clock.show()
        v.addWidget(header)

        # Step 1: alerts
        self.alert = QLabel()
        self.alert.setObjectName("alertMessage")
        self.alert.setWordWrap(True)
        self.alert.hide()
        v.addWidget(self.alert)

        # Step 2: the cards
        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards = {}
        for i, (key, title, icon) in enumerate((
                ("where", "Where you are", "map-pin"), ("light", "Daylight", "sunrise"),
                ("today", "Today here", "cloud-sun"), ("water", "Water", "droplet"),
                ("priorities", "Your priorities", "list-checks"), ("battery", "Battery", "battery"),
                ("waypoints", "Waypoints", "flag"), ("journal", "Journal", "notebook-pen"),
                ("team", "Team skills at a glance", "award"))):
            card = _Card(title, icon)
            self.cards[key] = card
            grid.addWidget(card, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        self.battery_bar = QProgressBar()
        self.battery_bar.setTextVisible(False)
        self.battery_bar.setFixedHeight(6)
        self.cards["battery"].v.insertWidget(2, self.battery_bar)
        self.set_where = QPushButton("Set where you are on the Map")
        icons.put(self.set_where, "map")
        theme.fix_height(self.set_where, "action")
        self.set_where.clicked.connect(self.open_map)
        self.cards["where"].v.addWidget(self.set_where, 0, Qt.AlignLeft)
        self.do_check = QPushButton("Do the situation check")
        icons.put(self.do_check, "clipboard-check")
        theme.fix_height(self.do_check, "action")
        self.do_check.clicked.connect(self.open_check)
        self.cards["priorities"].v.addWidget(self.do_check, 0, Qt.AlignLeft)
        v.addStretch()

        # Step 3: every minute while it's open
        self._tick = QTimer(self)
        self._tick.setInterval(60_000)
        self._tick.timeout.connect(self.refresh)

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
        self._tick.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._tick.stop()

    def refresh(self):
        u = self.memory.data.get("user", {})
        now = datetime.now()
        self.clock.setText(f"Day {u.get('day_count', 1)} · {now.strftime('%a %d %b · %H:%M')}")
        self._alerts()
        here = self.where()
        self._where(here, u)
        self._light(here)
        self._today(here)
        self._water(here)
        self._priorities(u)
        self._battery()
        self._waypoints(here)
        self._journal()
        self._team()

    def _team(self):
        """Every skill, certification, language and tool on the people cards, with how many have it."""
        from core.you.people import People
        card = self.cards["team"]
        try:
            people = People()
            skills = people.team_skills()
            count = people.count()
        except Exception:
            skills, count = [], 0
        if not count:
            card.set("", "No people cards yet — You › People.")
            return
        if not skills:
            card.set("", f"{count} card{'s' if count != 1 else ''}, none with skills yet — add them on You › People.")
            return
        top = skills[:10]
        lines = "\n".join(f"{name} ({n} {'person' if n == 1 else 'people'})" for name, n in top)
        more = len(skills) - len(top)
        card.set("", lines + (f"\n…and {more} more" if more > 0 else ""))

    def _journal(self):
        """The newest journal entry (You › Journal)."""
        from core.you.journal import Journal
        card = self.cards["journal"]
        try:
            newest = Journal().newest()
        except Exception:
            newest = None
        if newest is None:
            card.set("", "Nothing written yet — You › Journal.")
            return
        words = newest.text.split()
        card.set("", newest.meta() + "\n" + " ".join(words[:40]) + ("…" if len(words) > 40 else ""))

    def _alerts(self):
        alerts = [v for v in (self.memory.data.get("alerts") or {}).values() if v]
        # Anyone late back (You › Rota)
        try:
            from core.you.rota import Rota
            alerts += [f"{t.name} is {t.late_minutes()} min late back ({t.where})" for t in Rota().overdue()]
        except Exception:
            pass
        self.alert.setVisible(bool(alerts))
        self.alert.setText("  ·  ".join(alerts))

    def _where(self, here, u):
        card = self.cards["where"]
        self.set_where.setVisible(here is None)
        if not here:
            card.set(u.get("location_estimate") or "Not set",
                     "Distances, daylight and water start from where you are.")
            return
        from core.app import map_heights
        h = map_heights.height_at(*here)
        card.set(u.get("location_estimate") or coords.decimal(*here, 3),
                 coords.decimal(*here) + "  ·  " + coords.dms(*here)
                 + (f"\nGround {h:,} m above sea level" if h is not None and h > -450 else ""))

    def _light(self, here):
        card = self.cards["light"]
        if not here:
            card.set("", "Needs where you are.")
            return
        big, times = daylight_words(*here)
        m = sky.moon(datetime.now(timezone.utc))
        card.set(big, f"{times}\nMoon: {m.name.lower()}, {m.lit:.0%} lit")

    def _today(self, here):
        card = self.cards["today"]
        if not here:
            card.set("", "Needs where you are.")
            return
        from core.app import weather
        t = weather.here(here[0], here[1], weather.shared_log())
        latest = t.latest()
        import re
        usual = re.search(r"-?\d+ to -?\d+ °C", t.normal or "")
        big = t.report_line(latest) if latest else (f"Usually {usual.group(0)}" if usual else "")
        card.set(big, "\n".join(x for x in (t.normal, t.frost) if x) or "No climate data here.")

    def _water(self, here):
        card = self.cards["water"]
        if not here or self.engine is None:
            card.set("", "Needs where you are.")
            return
        water = [m for m in self.engine.nearby_landmarks(here[0], here[1], km=30, limit=12) if m["kind"] == "water"]
        if not water:
            card.set("", "No spring, well or waterfall on the map within 30 km. Streams and lakes may still be "
                         "there — the landmarks list is in Settings › This copy if it isn't downloaded.")
            return
        w = water[0]
        name = w["name"] or w["what"].capitalize()
        lines = f"{w['what']} · {w['km']:.1f} km {w['toward']}"
        if len(water) > 1:
            more = water[1]
            lines += f"\nNext: {more['name'] or more['what']} · {more['km']:.1f} km {more['toward']}"
        card.set(name, lines)

    def _priorities(self, u):
        card = self.cards["priorities"]
        answers = u.get("assessment_answers")
        self.do_check.setVisible(not answers)
        if not answers:
            card.set("", "Not done yet — five quick questions give you a list in order.")
            return
        from ui.dialogs.assessment import generate_priorities
        top = generate_priorities(answers)[:3]
        card.set(top[0][2], "\n".join(f"{n}. {title}" for n, _, title, _, _ in top[1:]))

    def _battery(self):
        card = self.cards["battery"]
        b = battery.read()
        low = self.config is not None and getattr(self.config, "low_power_active", False)
        mode = "Low power mode is on" if low else "Full power mode"
        if b is None:
            self.battery_bar.hide()
            card.set("No battery", f"Running on mains power. {mode}.")
            return
        self.battery_bar.setVisible(b.percent is not None)
        self.battery_bar.setValue(b.percent or 0)
        card.set(f"{b.percent}%" if b.percent is not None else "Unknown",
                 b.words().split(" · ", 1)[-1].capitalize() + f". {mode}.")

    def _waypoints(self, here):
        card = self.cards["waypoints"]
        store = waypoints.Waypoints()
        saved = store.all()
        trail = store.trail()
        tail = f"Your trail: {len(trail)} spots, {store.trail_km():,.1f} km" if len(trail) > 1 else ""
        if not saved:
            card.set("", "None saved yet — on the Map, tap a spot, then Save as a waypoint." + (f"\n{tail}" if tail else ""))
            return
        if here:
            w = min(saved, key=lambda w: waypoints.km_between(here[0], here[1], w.lat, w.lon))
            r = waypoints.route(here[0], here[1], w.lat, w.lon)
            card.set(w.name, waypoints.describe(r) + (f"\n{tail}" if tail else ""))
        else:
            card.set(f"{len(saved)} saved", tail)
