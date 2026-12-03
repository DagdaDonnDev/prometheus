"""
The Map screen: a Flat map / Globe switch, zoom, place search, and a panel
for what's at the spot you tap (biome, water, food, hazards; ask about it).

  Flat map  ui/dialogs/flat_map.py — real outlines, heights, your close-up
  Globe     ui/dialogs/globe_view.py — the built-in world, solid or wireframe
"""

from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame
from PySide6.QtCore import Qt, Signal

from core.app.map_engine import MapEngine
from ui import icons, theme


# The flat map itself is ui/dialogs/flat_map.py (real data, tiles on threads);
# the globe is ui/dialogs/globe_view.py. (The old canvas that drew rough
# continents from latitude bands was replaced on 2026-12-03.)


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

        # Step 2: today here
        from ui.panels.weather_block import WeatherBlock
        self._today_head = QLabel("Today here")
        self._today_head.setObjectName("groupHeading")
        self._today_head.hide()
        layout.addWidget(self._today_head)
        self._weather = WeatherBlock()
        self._weather.hide()
        layout.addWidget(self._weather)

        # Step 3: water, food, hazards — each an icon and its words
        from ui.chat.chat_view import icon_line
        for attr, icon, tone in (("_water_lbl", "droplet", "text_muted"), ("_food_lbl", "leaf", "text_muted"),
                                 ("_hazard_lbl", "triangle-alert", "warning")):
            row = icon_line(icon, "", "infoValue", tone)
            row.hide()
            setattr(self, attr, row)
            layout.addWidget(row)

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

        for row, key in ((self._water_lbl, "water"), (self._food_lbl, "food"),
                         (self._hazard_lbl, "hazards")):
            words = (survival or {}).get(key, "")
            row.words.setText(words)
            row.setVisible(bool(words))

        if resources:
            res_lines = []
            for cat, names in list(resources.items())[:3]:
                res_lines.append(f"• {cat}: {', '.join(names[:2])}")
            self._resources_lbl.setText("\n".join(res_lines))
        else:
            self._resources_lbl.setText("No known resources nearby")
        for b in self._buttons:
            b.setEnabled(True)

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

    def __init__(self, engine: MapEngine, parent=None, globe_style: str = "solid", grid: bool = False):
        super().__init__(parent)
        self.engine = engine
        self.globe_style = globe_style          # Settings → Appearance → Globe
        self._grid = grid
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Step 1: the canvas first — the toolbar's zoom buttons connect to it
        from ui.dialogs.flat_map import FlatMap
        self.canvas = FlatMap()
        self.canvas.show_grid = self._grid
        self.canvas.location_clicked.connect(self._on_location_clicked)
        self.canvas.hovered.connect(self._on_hover)

        # Step 2: toolbar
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
        content.addWidget(self.info_panel)

        layout.addLayout(content)

        # Status line: what map data is here; while the pointer is over the
        # flat map, the coordinates under it; briefly, what just happened
        from core.app import map_layers
        from PySide6.QtCore import QTimer
        self._summary = map_layers.summary()
        self._status = QLabel(self._summary)
        self._status.setObjectName("infoLabel")
        self._status.setWordWrap(True)          # unwrapped, its length set the screen's width (phone: 1083 px)
        self._status.setContentsMargins(12, 4, 12, 4)
        layout.addWidget(self._status)
        self._said = QTimer(self)
        self._said.setSingleShot(True)
        self._said.timeout.connect(lambda: self._status.setText(self._summary))

    def _build_toolbar(self) -> QFrame:
        """Heading, zoom in / out / whole world, and the place search."""
        bar = QFrame()
        bar.setObjectName("assessmentHeader")
        from core.app.platform_info import PHONE_LAYOUT
        from PySide6.QtWidgets import QTabBar
        # Phone: search gets a row of its own under the switch and buttons
        # (in one row they needed 520 px — wider than the screen)
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(16 if not PHONE_LAYOUT else 8, 8, 16 if not PHONE_LAYOUT else 8, 8)
        outer.setSpacing(theme.GAP)
        layout = QHBoxLayout()
        layout.setSpacing(theme.GAP)
        outer.addLayout(layout)
        if not PHONE_LAYOUT:
            layout.addWidget(icons.heading("Map", "map"))
            layout.addSpacing(theme.GAP * 2)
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
        else:
            layout.addWidget(self._search)
        return bar

    def _globe_reset(self):
        self.globe.zoom = 1.0
        self.globe.update()

    def _on_location_clicked(self, lat: float, lon: float):
        self.globe.set_marker(lat, lon)
        self.info_panel.update_location(lat, lon)

    def _on_globe_clicked(self, lat: float, lon: float):
        """A spot clicked on the globe: the same panel, and the flat map marks it too."""
        self.canvas.set_marker(lat, lon)
        self.canvas.go_to(lat, lon)
        self.info_panel.update_location(lat, lon)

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

        results = self.engine.search_locations(query, limit=1)
        if results:
            loc = results[0]
            self.canvas.go_to(loc.lat, loc.lon, zoom=9)
            self.canvas.set_marker(loc.lat, loc.lon)
            self.globe.face(loc.lat, loc.lon)
            self.info_panel.update_location(loc.lat, loc.lon)
            self._say(f"Found: {loc.name}, {loc.country}")
        else:
            self._say(f"Not found: {query} — try another spelling, or coordinates")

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
