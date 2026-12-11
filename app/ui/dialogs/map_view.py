"""
The Map screen: a Flat map / Globe switch, zoom, place search, and a panel
for what's at the spot you tap (biome, water, food, hazards; ask about it).

  Flat map  ui/dialogs/flat_map.py — real outlines, heights, your close-up
  Globe     ui/dialogs/globe_view.py — the built-in world, solid or wireframe

The toolbar's switches: grid, wireframe (both views), and each layer —
heights, rivers, lakes, borders, ice, place names — remembered in config.
"""

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame, QDialog,
                               QFormLayout, QLineEdit, QPlainTextEdit)
from PySide6.QtCore import Qt, Signal

from core.app.map_engine import MapEngine
from ui import icons, theme


# The flat map itself is ui/dialogs/flat_map.py (real data, tiles on threads);
# the globe is ui/dialogs/globe_view.py. (The old canvas that drew rough
# continents from latitude bands was replaced on 2026-12-03.)


def _short_date(created) -> str:
    """A journal entry's time (datetime or "2026-12-03T10:15:00") → "3 Dec"."""
    from datetime import datetime
    d = created
    if not isinstance(d, datetime):
        try:
            d = datetime.fromisoformat(str(created)[:19])
        except ValueError:
            return str(created)[:10]
    return f"{d.day} {d.strftime('%b')}"


class EditWaypointDialog(QDialog):
    """A waypoint's name and note."""

    def __init__(self, name: str, note: str = "", parent=None):
        super().__init__(parent)
        from ui.layout_helpers import size_dialog
        self.setWindowTitle("Edit waypoint")
        size_dialog(self, 340, 260, 400, 300)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(theme.GAP * 2)
        lay.addWidget(icons.heading("Edit waypoint", "flag"))
        form = QFormLayout()
        form.setSpacing(theme.GAP * 2)
        self.name = QLineEdit(name)
        self.note = QPlainTextEdit(note)
        self.note.setPlaceholderText("Anything to remember about it")
        form.addRow("Name", self.name)
        form.addRow("Note", self.note)
        lay.addLayout(form, 1)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("quietBtn")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("primaryBtn")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        for b in (cancel, save):
            theme.fix_height(b, "action")
            row.addWidget(b)
        lay.addLayout(row)
        theme.fit_controls(self)

    def values(self):
        return self.name.text().strip() or "Waypoint", self.note.toPlainText().strip()


class LocationInfoPanel(QFrame):
    """
    What's at the spot you tap, top to bottom:
      Step 1: the place, its biome, its coordinates (copy button) and height
      Step 2: today here — the month's usual weather, frost, sun, moon, reports
      Step 3: water, food, hazards for the biome; resources nearby
      Step 4: Report weather here · This is where I am · Survive here · Find resources
    Scrolls inside when it's taller than the window.
    """

    navigate_to_tab = Signal(str, str)        # tab_id, pre-filled query
    location_set = Signal(float, float, str)  # "This is where I am": lat, lon, name
    said = Signal(str)                        # a short message for the map's status line
    waypoint_picked = Signal(object)          # the waypoint at the spot shown: its id, or None
    waypoints_changed = Signal()              # saved, renamed or deleted a waypoint

    def __init__(self, engine: MapEngine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.setObjectName("locationInfo")
        from core.app.platform_info import PHONE_LAYOUT
        if not PHONE_LAYOUT:
            self.setFixedWidth(300)       # phone: under the map, full width
        self._current_lat = 0.0
        self._current_lon = 0.0
        self._place = ""
        self.where = lambda: None                 # (lat, lon) where you are — set by the window
        from core.app.waypoints import Waypoints
        self.store = Waypoints()
        self._setup_ui()

    def _setup_ui(self):
        from PySide6.QtWidgets import QScrollArea
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setObjectName("sidebarScroll")
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("locationBody")
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Step 1: place, biome, where exactly
        self._title = QLabel("Tap the map for what's there")
        self._title.setObjectName("headingText")
        self._title.setWordWrap(True)
        layout.addWidget(self._title)

        self._biome = QLabel("")
        self._biome.setObjectName("infoValue")
        self._biome.setWordWrap(True)
        layout.addWidget(self._biome)

        where = QHBoxLayout()
        where.setSpacing(theme.GAP)
        self._coords = QLabel("")
        self._coords.setObjectName("infoLabel")
        self._coords.setWordWrap(True)
        self._coords.setTextInteractionFlags(Qt.TextSelectableByMouse)
        where.addWidget(self._coords, 1)
        self._copy_btn = QPushButton()
        self._copy_btn.setObjectName("quietBtn")
        theme.fix_square(self._copy_btn, "row")
        icons.put(self._copy_btn, "copy", tip="Copy the coordinates")
        self._copy_btn.clicked.connect(self._copy_coords)
        self._copy_btn.hide()
        where.addWidget(self._copy_btn, 0, Qt.AlignTop)
        layout.addLayout(where)

        # Step 1b: from you — how far, which way, how long, how much climb
        from ui.chat.chat_view import icon_line
        self._from_head = QLabel("From you")
        self._from_head.setObjectName("groupHeading")
        self._from_head.hide()
        layout.addWidget(self._from_head)
        self._from_row = icon_line("compass", "", "infoValue", "text_muted")
        self._from_row.hide()
        layout.addWidget(self._from_row)
        self._waypoint_row = icon_line("flag", "", "infoValue", "accent")
        self._waypoint_row.hide()
        layout.addWidget(self._waypoint_row)

        # Step 2: today here
        from ui.panels.weather_block import WeatherBlock
        self._today_head = QLabel("Today here")
        self._today_head.setObjectName("groupHeading")
        self._today_head.hide()
        layout.addWidget(self._today_head)
        self._weather = WeatherBlock()
        self._weather.hide()
        layout.addWidget(self._weather)
        # The sun compass: which way north is, from the sun (or the stars at night)
        from ui.panels.sun_compass import SunCompass
        self._sun_head = QLabel("Sun compass (now)")
        self._sun_head.setObjectName("groupHeading")
        self._sun_head.hide()
        layout.addWidget(self._sun_head)
        self._sun = SunCompass()
        self._sun.hide()
        layout.addWidget(self._sun)

        # Step 3: water, food, hazards — each an icon and its words
        from ui.chat.chat_view import icon_line
        for attr, icon, tone in (("_water_lbl", "droplet", "text_muted"), ("_food_lbl", "leaf", "text_muted"),
                                 ("_hazard_lbl", "triangle-alert", "warning")):
            row = icon_line(icon, "", "infoValue", tone)
            row.hide()
            setattr(self, attr, row)
            layout.addWidget(row)

        # Natural landmarks nearby: water first, then peaks, passes, caves…
        self._near_head = QLabel("Nearby")
        self._near_head.setObjectName("groupHeading")
        self._near_head.hide()
        layout.addWidget(self._near_head)
        self._near_rows = []
        for _ in range(6):
            row = icon_line("droplet", "", "infoValue", "text_muted")
            row.hide()
            layout.addWidget(row)
            self._near_rows.append(row)

        # Journal entries written within a kilometre of here
        self._journal_head = QLabel("From your journal")
        self._journal_head.setObjectName("groupHeading")
        self._journal_head.hide()
        layout.addWidget(self._journal_head)
        self._journal_rows = []
        for _ in range(3):
            row = icon_line("notebook-pen", "", "infoValue", "text_muted")
            row.hide()
            layout.addWidget(row)
            self._journal_rows.append(row)

        self._resources_lbl = QLabel("")
        self._resources_lbl.setObjectName("infoLabel")
        self._resources_lbl.setWordWrap(True)
        layout.addWidget(self._resources_lbl)

        # Step 4: actions, one above the other (side by side they were cut off)
        self._buttons = []

        def action(text, icon, slot):
            b = QPushButton(text)
            b.setObjectName("navBtn")
            icons.put(b, icon)
            theme.fix_height(b, "row")
            b.clicked.connect(slot)
            b.setEnabled(False)                     # until a spot is picked
            layout.addWidget(b)
            self._buttons.append(b)
            return b
        action("Report weather here", "cloud-sun", self._report_weather)
        action("This is where I am", "map-pin", self._set_mine)
        self._save_btn = action("Save as a waypoint", "flag", self._save_waypoint)
        self._rename_btn = action("Edit waypoint", "pencil", self._edit_waypoint)
        self._delete_btn = action("Delete waypoint", "trash-2", self._delete_waypoint)
        action("Survive here", "flame", self._ask_survival)
        action("Find resources", "package", self._ask_resources)
        layout.addStretch()

    def update_location(self, lat: float, lon: float):
        from core.app import coords, map_heights
        self._current_lat = lat
        self._current_lon = lon

        ctx = self.engine.get_survival_context(lat, lon)
        biome = ctx["biome"]
        nearest = ctx.get("nearest_place", "Unknown")
        survival = ctx.get("survival", {})
        resources = ctx.get("nearby_resources", {})
        self._place = nearest if nearest != "Unknown" else ""

        self._title.setText(nearest if nearest != "Unknown" else biome)
        self._biome.setText(biome)
        self._biome.setVisible(self._title.text() != biome)          # not the same words twice
        # Where exactly (both ways people write it) and how high the ground is
        height = map_heights.height_at(lat, lon)
        self._coords.setText(
            coords.decimal(lat, lon) + "\n" + coords.dms(lat, lon)
            + (f"\nGround {height:,} m above sea level" if height is not None and height > -450 else ""))
        self._copy_btn.show()

        # Today here (normals cover land; out at sea there's only sun and moon)
        self._weather.show_for(lat, lon)
        self._today_head.show()
        self._weather.show()
        self._sun.show_for(lat, lon)
        self._sun_head.show()
        self._sun.show()
        self._show_from_you()

        for row, key in ((self._water_lbl, "water"), (self._food_lbl, "food"),
                         (self._hazard_lbl, "hazards")):
            words = (survival or {}).get(key, "")
            row.words.setText(words)
            row.setVisible(bool(words))

        from core.app.map_engine import describe_landmark
        marks = self.engine.nearby_landmarks(lat, lon)
        self._near_head.setVisible(bool(marks))
        icon_for = {"water": "droplet", "summit": "mountain", "pass": "mountain-snow", "other": "map-pin"}
        from ui import icons as _icons
        for row, mark in zip(self._near_rows, marks + [None] * len(self._near_rows)):
            row.setVisible(mark is not None)
            if mark is not None:
                row.words.setText(describe_landmark(mark))
                symbol = icon_for.get(mark["kind"], "map-pin")
                _icons.label(row.icon, symbol, "text_muted", "button")

        self._show_journal(lat, lon)

        if resources:
            res_lines = []
            for cat, names in list(resources.items())[:3]:
                res_lines.append(f"• {cat}: {', '.join(names[:2])}")
            self._resources_lbl.setText("\n".join(res_lines))
        else:
            self._resources_lbl.setText("No known resources nearby")
        for b in self._buttons:
            b.setEnabled(True)
        self._show_waypoint()

    def _show_journal(self, lat: float, lon: float, km: float = 1.0):
        """Up to three journal entries written within `km` of here, newest first."""
        try:
            from core.app.waypoints import km_between
            from core.you.journal import Journal
            near = [e for e in Journal().with_places() if km_between(lat, lon, e.lat, e.lon) <= km]
        except Exception:
            near = []
        self._journal_head.setVisible(bool(near))
        for row, e in zip(self._journal_rows, near + [None] * len(self._journal_rows)):
            row.setVisible(e is not None)
            if e is not None:
                words = " ".join(e.text.split())
                row.words.setText(f"{_short_date(e.created)} — " + (words[:90] + "…" if len(words) > 90 else words))

    def _show_from_you(self):
        """How far, which way and how long from where you are (if that's set)."""
        from core.app import waypoints
        me = self.where()
        self._from_head.show()
        self._from_row.show()
        if not me:
            self._from_row.words.setText("Tap where you are, then This is where I am — distances and "
                                         "directions start from there.")
        elif waypoints.km_between(me[0], me[1], self._current_lat, self._current_lon) < 0.02:
            self._from_row.words.setText("This is where you are.")
        else:
            r = waypoints.route(me[0], me[1], self._current_lat, self._current_lon)
            self._from_row.words.setText(waypoints.describe(r) + " (true north; walking by Naismith's rule — "
                                         "rough ground and loads take longer)")

    def _show_waypoint(self):
        """A waypoint here? Its name, and Rename / Delete instead of Save."""
        w = self.store.near(self._current_lat, self._current_lon)
        self._here_waypoint = w
        self._waypoint_row.setVisible(w is not None)
        if w:
            self._waypoint_row.words.setText(f"Waypoint: {w.name}" + (f"\n{w.note}" if w.note else "")
                                             + "\nDrag its flag to move it.")
        self.waypoint_picked.emit(w.id if w else None)
        self._save_btn.setVisible(w is None)
        self._rename_btn.setVisible(w is not None)
        self._delete_btn.setVisible(w is not None)

    def _save_waypoint(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self.window(), "Save as a waypoint", "Name it:",
                                        text=self._place or "Waypoint")
        if ok:
            self.store.add(name, self._current_lat, self._current_lon)
            self._show_waypoint()
            self.waypoints_changed.emit()
            self.said.emit(f"✓ Saved waypoint {name.strip() or 'Waypoint'}")

    def _edit_waypoint(self):
        """Its name and a note ("spring, runs dry in August")."""
        w = self._here_waypoint
        if not w:
            return
        dialog = EditWaypointDialog(w.name, w.note, self.window())
        if dialog.exec():
            name, note = dialog.values()
            self.store.edit(w.id, name, note)
            self._show_waypoint()
            self.waypoints_changed.emit()
            self.said.emit(f"✓ Saved waypoint {name.strip() or 'Waypoint'}")

    def show_waypoint(self, wid: int):
        """Show a waypoint picked on the map (its own spot, so the panel finds it)."""
        w = self.store.get(wid)
        if w:
            self.update_location(w.lat, w.lon)

    def _delete_waypoint(self):
        from ui.layout_helpers import confirm_danger
        w = self._here_waypoint
        if w and confirm_danger(self.window(), "Delete waypoint", f"Delete the waypoint \"{w.name}\"?", "Delete"):
            self.store.delete(w.id)
            self._show_waypoint()
            self.waypoints_changed.emit()
            self.said.emit(f"Deleted waypoint {w.name}")

    def _copy_coords(self):
        from PySide6.QtWidgets import QApplication
        from core.app import coords
        text = coords.decimal(self._current_lat, self._current_lon)
        QApplication.clipboard().setText(text)
        self.said.emit(f"✓ Copied {text}")

    def _report_weather(self):
        from ui.dialogs.weather_report import WeatherReportDialog
        dlg = WeatherReportDialog(self._current_lat, self._current_lon, self._place, parent=self.window())
        if dlg.exec() and dlg.saved_id:
            self._weather.show_for(self._current_lat, self._current_lon)
            self.said.emit("✓ Weather report saved")

    def _set_mine(self):
        from core.app import coords
        name = self._place or coords.decimal(self._current_lat, self._current_lon, 3)
        self.location_set.emit(self._current_lat, self._current_lon, name)
        self.said.emit(f"✓ Your location is now {name}")

    def _facts(self) -> str:
        """This spot's facts for a question: where, the month's weather, daylight, any report."""
        t = self._weather.today
        bits = []
        if t:
            for line in (t.normal, t.frost, t.sun):
                if line:
                    bits.append(line)
            latest = t.latest()
            if latest:
                bits.append(f"Right now it's {latest.words()}")
        return (". ".join(bits) + ". ") if bits else ""

    def _ask_survival(self):
        from core.app import coords
        ctx = self.engine.get_survival_context(self._current_lat, self._current_lon)
        biome = ctx["biome"]
        nearest = ctx.get("nearest_place", "this location")
        query = (
            f"I am in a {biome} environment near {nearest} "
            f"({coords.decimal(self._current_lat, self._current_lon, 3)}). {self._facts()}"
            f"What are my immediate survival priorities for this time of year, and what "
            f"food and water sources are available here?"
        )
        self.navigate_to_tab.emit("survival", query)

    def _ask_resources(self):
        ctx = self.engine.get_survival_context(self._current_lat, self._current_lon)
        biome = ctx["biome"]
        nearest = ctx.get("nearest_place", "this location")
        query = (
            f"I am near {nearest} in a {biome} region. "
            f"What natural resources, minerals, and materials "
            f"would be available for building and survival?"
        )
        self.navigate_to_tab.emit("build", query)


# ── Full map widget ────────────────────────────────────────────────────────

class MapWidget(QWidget):
    """
    Complete map widget with canvas, controls, and info panel.
    Embeds into the main window.
    """
    navigate_to_tab = Signal(str, str)  # tab_id, query
    location_set = Signal(float, float, str)    # "This is where I am"
    grid_changed = Signal(bool)                 # the grid button (remembered in config)
    style_changed = Signal(str)                 # the wireframe switch: "solid" | "wireframe"
    layers_changed = Signal(dict)               # the layer switches: {key: shown}
    _summary_ready = Signal(str)                # the status line, counted off the UI thread

    def __init__(self, engine: MapEngine, parent=None, globe_style: str = "solid", grid: bool = False,
                 layers: dict = None, compact: bool = False):
        super().__init__(parent)
        self._compact = compact                 # the window's left bar has the switches (layout "C")
        self.engine = engine
        self.globe_style = globe_style          # solid | wireframe, flat map and globe alike
        self._grid = grid
        self._show = dict(layers or {})
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Step 1: the canvas first — the toolbar's zoom buttons connect to it
        from ui.dialogs.flat_map import FlatMap
        self.canvas = FlatMap()
        self.canvas.show_grid = self._grid
        self.canvas.style_name = self.globe_style
        self.canvas.layers_shown = dict(self._show)
        self.canvas.restyle()
        self.canvas.location_clicked.connect(self._on_location_clicked)
        self.canvas.waypoint_clicked.connect(self._on_waypoint_clicked)
        self.canvas.waypoint_moved.connect(self._on_waypoint_moved)
        self.canvas.hovered.connect(self._on_hover)

        # Step 2: in the window (compact), the shared page header first (ui/page_frame)
        if self._compact:
            from ui import page_frame
            head_box = QWidget()
            hb = page_frame.body_layout(head_box, (page_frame.MARGINS[0], page_frame.MARGINS[1],
                                                   page_frame.MARGINS[2], 0))
            self.header = page_frame.PageHeader(
                "Map", "map", "Tap anywhere for what's there — height, weather, water nearby. Click a flag to "
                "pick a waypoint; drag it to move it.")
            hb.addWidget(self.header)
            layout.addWidget(head_box)
        # Step 2b: toolbar
        toolbar = self._build_toolbar()
        layout.addWidget(toolbar)

        # Step 3: map + info panel
        from core.app.platform_info import PHONE_LAYOUT
        from PySide6.QtWidgets import QVBoxLayout as _V
        content = _V() if PHONE_LAYOUT else QHBoxLayout()     # phone: the panel goes under the map
        content.setSpacing(0)
        content.setContentsMargins(0, 0, 0, 0)
        # The flat map and the globe share the space; the switch in the toolbar picks one
        from PySide6.QtWidgets import QStackedWidget
        from ui.dialogs.globe_view import GlobeWidget
        self.globe = GlobeWidget(self.globe_style)
        self.globe.layers_shown = dict(self._show)
        self.globe.location_clicked.connect(self._on_globe_clicked)
        self.views = QStackedWidget()
        self.views.addWidget(self.canvas)
        self.views.addWidget(self.globe)
        content.addWidget(self.views, 1)

        # Info panel
        self.info_panel = LocationInfoPanel(self.engine)
        self.info_panel.navigate_to_tab.connect(self.navigate_to_tab)
        self.info_panel.location_set.connect(self.location_set)
        self.info_panel.said.connect(self._say)
        self.info_panel.waypoints_changed.connect(self.refresh_overlays)
        self.info_panel.waypoint_picked.connect(self._waypoint_picked)
        content.addWidget(self.info_panel)

        layout.addLayout(content)

        # Status line: what map data is here; while the pointer is over the
        # flat map, the coordinates under it; briefly, what just happened
        from core.app import map_layers
        from PySide6.QtCore import QTimer
        # Step: what map data is here — without counting height tiles on this
        # thread (thousands of scattered reads froze the window on a USB stick)
        self._summary = map_layers.summary(quick=True)
        self._status = QLabel(self._summary)
        self._status.setObjectName("infoLabel")
        self._status.setWordWrap(True)          # unwrapped, its length set the screen's width (phone: 1083 px)
        self._status.setContentsMargins(12, 4, 12, 4)
        layout.addWidget(self._status)
        self._said = QTimer(self)
        self._said.setSingleShot(True)
        self._said.timeout.connect(lambda: self._status.setText(self._summary))
        self._summary_ready.connect(self._show_summary)
        if "checking" in self._summary:
            import threading
            def count():
                text = map_layers.summary()
                try:
                    self._summary_ready.emit(text)
                except RuntimeError:            # the map was closed meanwhile
                    pass
            threading.Thread(target=count, daemon=True, name="map-summary").start()

    def _show_summary(self, text: str):
        """The counted status line arrived; show it unless a message is up."""
        showing_summary = self._status.text() == self._summary
        self._summary = text
        if showing_summary:
            self._status.setText(text)

    def _build_toolbar(self) -> QFrame:
        """Heading, zoom in / out / whole world, and the place search."""
        bar = QFrame()
        bar.setObjectName("assessmentHeader")
        from core.app.platform_info import PHONE_LAYOUT
        from PySide6.QtWidgets import QTabBar
        # Phone: search gets a row of its own under the switch and buttons
        # (in one row they needed 520 px — wider than the screen)
        outer = QVBoxLayout(bar)
        side = 8 if PHONE_LAYOUT else 32                # (the page's margins — ui/page_frame)
        outer.setContentsMargins(side, 8, side, 8)
        outer.setSpacing(theme.GAP)
        layout = QHBoxLayout()
        layout.setSpacing(theme.GAP)
        outer.addLayout(layout)
        self._extras = []                       # what the left bar replaces when compact
        if not PHONE_LAYOUT:
            heading = icons.heading("Map", "map")
            layout.addWidget(heading)
            layout.addSpacing(theme.GAP * 2)
            self._extras.append(heading)
        # Flat map or globe
        self.view_switch = QTabBar()
        self.view_switch.setDrawBase(False)
        self.view_switch.setExpanding(False)
        # Phone: icons only (with the words still the tooltip and accessible name)
        for icon, words in (("map", "Flat map"), ("earth", "Globe")):
            i = self.view_switch.addTab(icons.icon(icon), "" if PHONE_LAYOUT else words)
            self.view_switch.setTabToolTip(i, words)
            self.view_switch.setAccessibleTabName(i, words)
        self.view_switch.currentChanged.connect(lambda i: self.views.setCurrentIndex(i))
        layout.addWidget(self.view_switch)
        self._extras.append(self.view_switch)
        self._stretch_at = layout.count()
        layout.addStretch()

        def tool(icon, tip, slot):
            b = QPushButton()
            b.setObjectName("smallBtn")
            theme.fix_square(b, "row")
            icons.put(b, icon, tip=tip)
            b.clicked.connect(slot)
            layout.addWidget(b)
            return b
        def on_view(flat, globe):
            return lambda: flat() if self.views.currentIndex() == 0 else globe()
        tool("plus", "Zoom in", on_view(self.canvas.zoom_in, lambda: self.globe.wheelEvent(_Wheel(1))))
        tool("minus", "Zoom out", on_view(self.canvas.zoom_out, lambda: self.globe.wheelEvent(_Wheel(-1))))
        tool("maximize", "Whole world", on_view(self.canvas.zoom_world, lambda: self._globe_reset()))
        self.grid_btn = tool("grid-3x3", "Latitude and longitude grid", self._toggle_grid)
        self.grid_btn.setCheckable(True)
        self.grid_btn.setChecked(self._grid)

        # What's drawn: wireframe, then each layer — a switch each, right on
        # the map (owner, 2026-12-03: no settings window for this).
        # Phone: a row of their own (the first row is full)
        switches = QHBoxLayout() if PHONE_LAYOUT else layout
        switches.setSpacing(theme.GAP)

        def switch(icon, tip, checked, slot):
            b = QPushButton()
            b.setObjectName("smallBtn")
            b.setCheckable(True)
            theme.fix_square(b, "row")
            icons.put(b, icon, tip=tip)
            b.setChecked(checked)
            b.toggled.connect(slot)
            switches.addWidget(b)
            return b
        if not PHONE_LAYOUT:
            sep = QFrame()
            sep.setObjectName("toolbarLine")
            sep.setFixedWidth(1)
            sep.setStyleSheet(f"background: {theme.color('line')}")
            layout.addWidget(sep)
            self._extras.append(sep)
        self.wire_btn = switch("spline", "Wireframe (lines only)", self.globe_style == "wireframe",
                               self._toggle_wire)
        from ui.dialogs.flat_map import LAYERS
        self.layer_btns = {}
        for key, words, icon in LAYERS:
            self.layer_btns[key] = switch(icon, words, self._show.get(key, True),
                                          lambda on, k=key: self._toggle_layer(k, on))
        if PHONE_LAYOUT:
            switches.addStretch()
            outer.addLayout(switches)
        self._extras += [self.grid_btn, self.wire_btn] + list(self.layer_btns.values())

        # Search: Enter searches (the magnifier inside the box says what it is)
        from PySide6.QtWidgets import QLineEdit
        self._search = QLineEdit()
        self._search.setPlaceholderText("Place or coordinates")
        self._search.setToolTip("A place name, or coordinates: 53.068, -4.076 · 53°04'05\"N 4°04'34\"W")
        self._search.setClearButtonEnabled(True)
        self._search.addAction(icons.icon("search", "text_faint"), QLineEdit.LeadingPosition)
        self._search.setMinimumWidth(140)
        self._search.setMaximumWidth(260)
        theme.fix_height(self._search, "row")
        self._search.returnPressed.connect(self._do_search)
        if PHONE_LAYOUT:
            self._search.setMaximumWidth(16777215)
            outer.addWidget(self._search)
        elif self._compact:
            # Compact: search first and wide, then zoom; the rest is in the left bar
            for w in self._extras:
                w.hide()
            self._search.setMaximumWidth(16777215)
            layout.insertWidget(0, self._search, 1)
            stretch = layout.itemAt(self._stretch_at + 1)
            if stretch is not None and stretch.spacerItem() is not None:
                layout.removeItem(stretch)
        else:
            layout.addWidget(self._search)
        return bar

    def _globe_reset(self):
        self.globe.zoom = 1.0
        self.globe.update()

    def _on_location_clicked(self, lat: float, lon: float):
        self.globe.set_marker(lat, lon)
        self.info_panel.update_location(lat, lon)

    def _on_waypoint_clicked(self, wid: int):
        """A flag clicked: that waypoint, picked (its name, Edit, Delete; drag the flag to move it)."""
        w = self.info_panel.store.get(wid)
        if w:
            self.canvas.set_marker(w.lat, w.lon)
            self.globe.set_marker(w.lat, w.lon)
            self.info_panel.show_waypoint(wid)

    def _on_waypoint_moved(self, wid: int, lat: float, lon: float):
        w = self.info_panel.store.get(wid)
        if not w:
            return
        self.info_panel.store.move(wid, lat, lon)
        self.refresh_overlays()
        self._on_waypoint_clicked(wid)
        self._say(f"✓ Moved waypoint {w.name}")

    def _waypoint_picked(self, wid):
        self.canvas.picked_waypoint = wid
        self.canvas.update()

    def _on_globe_clicked(self, lat: float, lon: float):
        """A spot clicked on the globe: the same panel, and the flat map marks it too."""
        self.canvas.set_marker(lat, lon)
        self.canvas.go_to(lat, lon)
        self.info_panel.update_location(lat, lon)

    def _toggle_wire(self, on: bool):
        self.globe_style = "wireframe" if on else "solid"
        self.canvas.set_style(self.globe_style)
        self.globe.style_name = self.globe_style
        self.globe.update()
        self.style_changed.emit(self.globe_style)

    def _toggle_layer(self, key: str, on: bool):
        self._show[key] = on
        self.canvas.set_layers(self._show)
        self.globe.layers_shown = dict(self._show)
        self.globe.update()
        self.layers_changed.emit(dict(self._show))

    def _toggle_grid(self):
        self._grid = self.grid_btn.isChecked()
        self.canvas.show_grid = self._grid
        self.canvas.update()
        self.grid_changed.emit(self._grid)

    def _on_hover(self, lat: float, lon: float):
        if self._said.isActive():
            return                              # a message is showing: leave it
        if lat != lat:                          # NaN: the pointer left the map
            self._status.setText(self._summary)
            return
        from core.app import coords
        self._status.setText(f"{coords.decimal(lat, lon)}  ·  {coords.dms(lat, lon)}")

    def _say(self, text: str):
        self._status.setText(text)
        self._said.start(4000)

    def _do_search(self):
        query = self._search.text().strip()
        if not query:
            return

        # Coordinates go straight there
        from core.app import coords
        point = coords.parse(query)
        if point:
            lat, lon = point
            self.canvas.go_to(lat, lon, zoom=max(self.canvas.zoom, 10))
            self.canvas.set_marker(lat, lon)
            self.globe.face(lat, lon)
            self.info_panel.update_location(lat, lon)
            self._say(f"Went to {coords.dms(lat, lon)}")
            return

        # Names: the nearest ones to what's on screen count first (there are
        # hundreds of springs called "Spring"). One clear answer → go there;
        # several → a short list under the box to pick from (Enter = the first)
        from core.app import map_layers
        near = map_layers.to_lonlat(self.canvas.cx, self.canvas.cy)[::-1]
        results = self.engine.search_locations(query, limit=8, near=near)
        exact = self.engine.exact(results, query)
        if len(results) == 1 or len(exact) == 1:
            self._go_to_result(exact[0] if exact else results[0])
        elif results:
            self._pick_result(results, near)
        else:
            hint = "" if self.engine.has_place_list() else \
                " (only larger towns until the place list is downloaded: python tools/bootstrap_map.py --only places)"
            self._say(f"Not found: {query} — try another spelling, or coordinates{hint}")

    def _go_to_result(self, loc):
        from core.app.map_layers import LANDMARK_WORDS
        # landmarks are small: come in closer than for a town
        zoom = 13 if loc.feature in LANDMARK_WORDS else 11 if (loc.population or 0) < 100_000 else 9
        self.canvas.go_to(loc.lat, loc.lon, zoom=zoom)
        self.canvas.set_marker(loc.lat, loc.lon)
        self.globe.face(loc.lat, loc.lon)
        self.info_panel.update_location(loc.lat, loc.lon)
        self._say(f"Found: {self.engine.describe_result(loc)}")

    def _pick_result(self, results, near=None):
        """Several places by that name: a list under the search box."""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.setObjectName("searchResults")
        for loc in results:
            act = menu.addAction(self.engine.describe_result(loc, near))
            act.triggered.connect(lambda _=False, l=loc: self._go_to_result(l))
        menu.setActiveAction(menu.actions()[0])
        self._say(f"{len(results)} places match — pick one")
        menu.popup(self._search.mapToGlobal(self._search.rect().bottomLeft()))
        self._results_menu = menu

    def set_where(self, where):
        """Where you are comes from the window (memory); distances start there."""
        self.info_panel.where = where
        self.refresh_overlays()

    def refresh_overlays(self):
        """You, your trail and your waypoints onto the flat map."""
        store = self.info_panel.store
        self.canvas.me = self.info_panel.where()
        self.canvas.waypoints = [(w.lat, w.lon, w.name, w.id) for w in store.all()]
        self.canvas.trail = [(la, lo) for la, lo, _ in store.trail()]
        try:                                     # journal entries written somewhere: pins
            from core.you.journal import Journal
            self.canvas.journal = [(e.lat, e.lon, _short_date(e.created)) for e in Journal().with_places()]
        except Exception:
            self.canvas.journal = []
        self.canvas.update()

    def waypoint_menu(self, at):
        """The waypoints, nearest first with how far and which way; pick one to go there."""
        from PySide6.QtWidgets import QMenu
        from core.app import waypoints
        store = self.info_panel.store
        me = self.info_panel.where()
        menu = QMenu(self)
        saved = store.all()
        if me:
            saved.sort(key=lambda w: waypoints.km_between(me[0], me[1], w.lat, w.lon))
        for w in saved:
            words = w.name
            if me:
                r = waypoints.route(me[0], me[1], w.lat, w.lon)
                words += f" — {waypoints.describe(r).split(' · about')[0]}"
            act = menu.addAction(icons.icon("flag"), words)
            act.triggered.connect(lambda _=False, w=w: self.go_to_location(w.lat, w.lon))
        if not saved:
            none = menu.addAction("No waypoints yet — tap a spot, then Save as a waypoint")
            none.setEnabled(False)
        trail = store.trail()
        if trail:
            menu.addSeparator()
            km = store.trail_km()
            clear = menu.addAction(icons.icon("trash-2"), f"Clear your trail ({len(trail)} spots, {km:,.1f} km)")
            clear.triggered.connect(lambda: (store.clear_trail(), self.refresh_overlays()))
        menu.exec(at)

    def go_to_location(self, lat: float, lon: float):
        """Navigate map to specific coordinates (the globe turns to face them too)."""
        self.canvas.go_to(lat, lon, zoom=8)
        self.canvas.set_marker(lat, lon)
        self.globe.face(lat, lon)
        self.info_panel.update_location(lat, lon)


class _Wheel:
    """A stand-in wheel turn for the globe's zoom buttons."""
    def __init__(self, direction):
        self._d = direction

    def angleDelta(self):
        from PySide6.QtCore import QPoint
        return QPoint(0, 120 * self._d)
