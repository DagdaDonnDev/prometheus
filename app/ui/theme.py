"""
The look of the whole app in one place: colours, sizes, font steps.

Nothing else in the app writes a colour, a button height or a font size.
  - Colours are named tokens with a dark and a light value (`color("text")`).
  - ui/style.qss is a template: `@text`, `@h_action`, `@f_body`, `@r_card` …
    are filled in from here (`stylesheet()`), so both themes come from one file.
  - Button heights come from a fixed set (`fix_height(button, "action")`).
    They are set in code, never in the style sheet (a style sheet's
    min-height beats setFixedHeight and the sizes drift apart).
  - Font sizes come from named steps, scaled by the text size setting.

Rules the values follow (tests/test_theme.py checks them):
  - Body text reaches 4.5:1 against every surface, in both themes.
  - Coloured marks (bars, borders, icons) reach 3:1 — colour is never put
    on text.
  - Each accent has one job: accent (selection, focus, primary action),
    confirm (done, safe), warning (needs attention), danger (destroys
    something, or an emergency).
"""

import re

from PySide6.QtCore import QObject, Signal

from core.app.platform_info import PHONE_LAYOUT


# ── Colours ─────────────────────────────────────────────────────────────────
# Surfaces from back to front: bg (window) → surface (side panels, lists) →
# card → raised (hover, selected, menus' highlight).
THEMES = {
    "dark": {
        "bg":            "#11131a",
        "surface":       "#161922",
        "card":          "#1d212c",
        "raised":        "#262b39",
        "line":          "#2b3040",     # dividers and card edges (decoration)
        "line_strong":   "#7a8194",     # edges that show a control is there (fields, checkboxes): 3:1
        "text":          "#eceef3",
        "text_muted":    "#aab0bd",
        "text_faint":    "#9097a7",
        "accent":        "#f0a500",     # bars, focus, selected things
        "accent_fill":   "#f0a500",     # the primary button
        "accent_hover":  "#ffb700",
        "on_accent":     "#10121a",     # text on the accent fill
        "confirm":       "#4cb36a",
        "warning":       "#f07a3a",
        "danger":        "#f0565b",
        "danger_fill":   "#5a1416",     # listening / hold-to-talk button
        "on_danger":     "#ffffff",
        "danger_tint":   "#2a1a1c",     # hover on a destructive button
        "accent_tint":   "#2a2414",     # drop zone while a file is over it
        "selection":     "#f0a500",
        "on_selection":  "#10121a",
        "shadow":        "#0b0c11",     # status bar, the deepest strip
    },
    "light": {
        "bg":            "#f5f6f8",
        "surface":       "#eceef2",
        "card":          "#ffffff",
        "raised":        "#e3e6ec",
        "line":          "#d5d9e1",
        "line_strong":   "#767d8b",
        "text":          "#161922",
        "text_muted":    "#454c5e",
        "text_faint":    "#5b6375",
        "accent":        "#a86e00",     # darker amber: 3:1 on white for bars and icons
        "accent_fill":   "#f0a500",     # the primary button keeps the bright amber (dark text on it)
        "accent_hover":  "#f0a500",
        "on_accent":     "#10121a",
        "confirm":       "#25803d",
        "warning":       "#c2410c",
        "danger":        "#c4282d",
        "danger_fill":   "#c4282d",
        "on_danger":     "#ffffff",
        "danger_tint":   "#fbe9ea",
        "accent_tint":   "#fdf3dc",
        "selection":     "#f0a500",
        "on_selection":  "#10121a",
        "shadow":        "#e3e6ec",
    },
    # High contrast: pure black / white, strong edges, yellow for selection
    "contrast_dark": {
        "bg": "#000000", "surface": "#0a0a0a", "card": "#121212", "raised": "#1f1f1f",
        "line": "#8a8a8a", "line_strong": "#ffffff",
        "text": "#ffffff", "text_muted": "#e6e6e6", "text_faint": "#cccccc",
        "accent": "#ffd000", "accent_fill": "#ffd000", "accent_hover": "#ffe34d", "on_accent": "#000000",
        "confirm": "#3dff7a", "warning": "#ff9e3d", "danger": "#ff6b6b",
        "danger_fill": "#8b0000", "on_danger": "#ffffff", "danger_tint": "#2a0000", "accent_tint": "#2a2400",
        "selection": "#ffd000", "on_selection": "#000000", "shadow": "#000000",
    },
    "contrast_light": {
        "bg": "#ffffff", "surface": "#f2f2f2", "card": "#ffffff", "raised": "#e0e0e0",
        "line": "#595959", "line_strong": "#000000",
        "text": "#000000", "text_muted": "#1a1a1a", "text_faint": "#333333",
        "accent": "#7a4f00", "accent_fill": "#ffc61a", "accent_hover": "#ffd34d", "on_accent": "#000000",
        "confirm": "#006b1f", "warning": "#9e3800", "danger": "#b00000",
        "danger_fill": "#b00000", "on_danger": "#ffffff", "danger_tint": "#ffe5e5", "accent_tint": "#fff3cc",
        "selection": "#ffc61a", "on_selection": "#000000", "shadow": "#e0e0e0",
    },
    # Green terminal: green on black, typewriter letters
    "terminal": {
        "bg": "#000000", "surface": "#020a03", "card": "#041206", "raised": "#0a2410",
        "line": "#0f3d1a", "line_strong": "#2bbf55",
        "text": "#33ff66", "text_muted": "#2ee05c", "text_faint": "#27c450",
        "accent": "#b6ffca", "accent_fill": "#33ff66", "accent_hover": "#7dff9e", "on_accent": "#000000",
        "confirm": "#c8ff3d", "warning": "#ffb000", "danger": "#ff5555",
        "danger_fill": "#4a0000", "on_danger": "#ffd0d0", "danger_tint": "#1a0505", "accent_tint": "#062a10",
        "selection": "#33ff66", "on_selection": "#000000", "shadow": "#000000",
    },
    # CRT: amber phosphor on a dark tube, with scan lines over the window
    "crt": {
        # Toned down (owner, 2026-12-11: "just very orange"): a paler, softer amber on a near-neutral tube
        "bg": "#0c0a07", "surface": "#12100c", "card": "#1a1611", "raised": "#262019",
        "line": "#3a3226", "line_strong": "#a8874f",
        "text": "#f0cb8a", "text_muted": "#dcb67a", "text_faint": "#c9a56e",
        "accent": "#ffe4b5", "accent_fill": "#e9bd72", "accent_hover": "#f2cb88", "on_accent": "#0c0a07",
        "confirm": "#c2dc7a", "warning": "#f0975a", "danger": "#ff6a5a",
        "danger_fill": "#4a1408", "on_danger": "#ffe4d0", "danger_tint": "#2a110a", "accent_tint": "#2a2210",
        "selection": "#e9bd72", "on_selection": "#0c0a07", "shadow": "#060504",
    },
    # Night: dim red on black — keeps your eyes used to the dark and doesn't
    # light you up (owner, 2026-12-04). The map and book pages go red too.
    "night": {
        "bg": "#000000", "surface": "#060000", "card": "#0c0101", "raised": "#1a0303",
        "line": "#2e0707", "line_strong": "#c8301e",
        "text": "#ff4a36", "text_muted": "#f0402c", "text_faint": "#e03a28",
        "accent": "#ff8a70", "accent_fill": "#e8382a", "accent_hover": "#ff5a40", "on_accent": "#000000",
        "confirm": "#ff9a60", "warning": "#ffb070", "danger": "#ff6a5a",
        "danger_fill": "#5a0a05", "on_danger": "#ffd0c8", "danger_tint": "#1f0402", "accent_tint": "#240503",
        "selection": "#e8382a", "on_selection": "#000000", "shadow": "#000000",
    },
    # White phosphor: an old monochrome monitor
    "white_phosphor": {
        "bg": "#050607", "surface": "#0a0c0e", "card": "#101317", "raised": "#1a1f25",
        "line": "#2a3038", "line_strong": "#8f9aa8",
        "text": "#e6edf5", "text_muted": "#c2ccd8", "text_faint": "#a3aebb",
        "accent": "#ffffff", "accent_fill": "#dfe7f0", "accent_hover": "#ffffff", "on_accent": "#050607",
        "confirm": "#b8f5c4", "warning": "#ffd27a", "danger": "#ff8a80",
        "danger_fill": "#4a1010", "on_danger": "#ffe0dd", "danger_tint": "#1f0b0b", "accent_tint": "#1c2229",
        "selection": "#e6edf5", "on_selection": "#050607", "shadow": "#000000",
    },
    # Blue phosphor: a radar or vector display
    "blue_phosphor": {
        "bg": "#00050a", "surface": "#010a12", "card": "#03111c", "raised": "#062033",
        "line": "#0b3350", "line_strong": "#1f8fd0",
        "text": "#59d0ff", "text_muted": "#4cc0f0", "text_faint": "#42aede",
        "accent": "#b8ecff", "accent_fill": "#59d0ff", "accent_hover": "#8fe0ff", "on_accent": "#00050a",
        "confirm": "#8affc1", "warning": "#ffc861", "danger": "#ff7070",
        "danger_fill": "#3d0a0a", "on_danger": "#ffe0e0", "danger_tint": "#1a0508", "accent_tint": "#04263a",
        "selection": "#59d0ff", "on_selection": "#00050a", "shadow": "#000000",
    },
    # ── 80s science fiction (owner, 2026-12-11: "more ui themes think 80s scifi") ──
    # Synthwave: a neon sunset over a laser grid — hot pink, sunset orange and cyan on near-black
    # (no purple: owner, 2026-12-11, "not a fan of the purple")
    "synthwave": {
        "bg": "#09090d", "surface": "#0e0e14", "card": "#15151d", "raised": "#22212b",
        "line": "#2e2c38", "line_strong": "#e0508f",
        "text": "#f3eff1", "text_muted": "#cfc8cc", "text_faint": "#b5adb2",
        "accent": "#ff3ea5", "accent_fill": "#ff3ea5", "accent_hover": "#ff6cbd", "on_accent": "#09090d",
        "confirm": "#3df5d0", "warning": "#ff9e3d", "danger": "#ff5470",
        "danger_fill": "#5a0a20", "on_danger": "#ffe0ea", "danger_tint": "#26080f", "accent_tint": "#2e0a1e",
        "selection": "#ff3ea5", "on_selection": "#09090d", "shadow": "#050507",
    },
    # Neon city: a rain-soaked city at night — cool grey-blue, electric cyan signs
    "neon_city": {
        "bg": "#07090f", "surface": "#0c1018", "card": "#121823", "raised": "#1c2433",
        "line": "#253043", "line_strong": "#2fb8d0",
        "text": "#e4e8ee", "text_muted": "#b9c2cf", "text_faint": "#9ea8b8",
        "accent": "#00e5ff", "accent_fill": "#00e5ff", "accent_hover": "#66f0ff", "on_accent": "#06080d",
        "confirm": "#6cf08c", "warning": "#ffb000", "danger": "#ff4f8b",
        "danger_fill": "#4d0a24", "on_danger": "#ffe0ec", "danger_tint": "#22070f", "accent_tint": "#06262d",
        "selection": "#00e5ff", "on_selection": "#06080d", "shadow": "#030407",
    },
    # Mainframe: the computer room of a deep-space freighter — warm white on charcoal, red-orange lamps
    "mainframe": {
        "bg": "#0e0d0c", "surface": "#151311", "card": "#1d1a17", "raised": "#2b2621",
        "line": "#3a332c", "line_strong": "#c7652e",
        "text": "#f1e7d8", "text_muted": "#d3c6b2", "text_faint": "#b8aa95",
        "accent": "#ff6a1f", "accent_fill": "#ff6a1f", "accent_hover": "#ff8a4a", "on_accent": "#0e0d0c",
        "confirm": "#52d68a", "warning": "#ffc23d", "danger": "#ff4a3d",
        "danger_fill": "#5a0f0a", "on_danger": "#ffe2dc", "danger_tint": "#2a0c08", "accent_tint": "#2e1608",
        "selection": "#ff6a1f", "on_selection": "#0e0d0c", "shadow": "#070606",
    },
    # Ship's console: a starship bridge — slate panels, teal edges, amber read-outs
    "ships_console": {
        "bg": "#0b1216", "surface": "#0f181d", "card": "#142027", "raised": "#1e2f38",
        "line": "#24404a", "line_strong": "#3fb0a6",
        "text": "#e3f2f1", "text_muted": "#b8d0cf", "text_faint": "#9bb7b6",
        "accent": "#ffb02e", "accent_fill": "#ffb02e", "accent_hover": "#ffc35c", "on_accent": "#0b1216",
        "confirm": "#5be3a0", "warning": "#ff8c42", "danger": "#ff5c5c",
        "danger_fill": "#4f1414", "on_danger": "#ffe2e2", "danger_tint": "#241010", "accent_tint": "#2a2210",
        "selection": "#ffb02e", "on_selection": "#0b1216", "shadow": "#060a0c",
    },
    # Cassette futurism: chunky putty-coloured hardware, brown labels, an orange button — the light one
    "cassette": {
        "bg": "#d8d0bc", "surface": "#e1dac8", "card": "#ece6d6", "raised": "#c9c0a9",
        "line": "#b3a98f", "line_strong": "#6e6450",
        "text": "#1f1b14", "text_muted": "#3d362a", "text_faint": "#4d4535",
        "accent": "#a33a00", "accent_fill": "#e0621a", "accent_hover": "#ec7a36", "on_accent": "#1a0e05",
        "confirm": "#2b6a2a", "warning": "#8a4300", "danger": "#a11d1d",
        "danger_fill": "#a11d1d", "on_danger": "#fff2ee", "danger_tint": "#ecd2c8", "accent_tint": "#e8d3b8",
        "selection": "#e0621a", "on_selection": "#1a0e05", "shadow": "#00000033",
    },
}

# Branch colours for the library mind map (lines and the bar on each card —
# never the words). Every one is 3:1 or more on its theme's backgrounds.
BRANCHES = {
    "dark":           ["#f0a500", "#4cb36a", "#5aa9f0", "#c58af0", "#f07a3a", "#3fc1b0", "#e0c84a", "#f06aa0"],
    "light":          ["#a86e00", "#25803d", "#1d6fb8", "#8a3fc4", "#c2410c", "#0f7f72", "#7d6a00", "#b8336d"],
    "contrast_dark":  ["#ffd000", "#3dff7a", "#6cc4ff", "#e0a0ff", "#ff9e3d", "#4dffe6", "#ffffff", "#ff8ac0"],
    "contrast_light": ["#7a4f00", "#006b1f", "#00489c", "#6a1fa8", "#9e3800", "#005f55", "#000000", "#9a0f50"],
    "terminal":       ["#33ff66", "#b6ffca", "#c8ff3d", "#2bbf55", "#7dff9e", "#9dffb8", "#5cff85", "#d6ffe0"],
    "crt":            ["#e9bd72", "#ffe4b5", "#c2dc7a", "#d9a560", "#f2cb88", "#9fd0c0", "#f0a070", "#fff0d8"],
    "night":          ["#ff4a36", "#ff8a70", "#e8603a", "#ffa088", "#e04a3a", "#ff6a48", "#ffb8a0", "#f07058"],
    "white_phosphor": ["#ffffff", "#c8d4e0", "#a8f0c0", "#ffe08a", "#9ad0ff", "#f0b0d0", "#d0d0d0", "#b8c8ff"],
    "blue_phosphor":  ["#59d0ff", "#b8ecff", "#8affc1", "#3fa9f0", "#8fe0ff", "#c0a8ff", "#5af0e0", "#e0f6ff"],
    "synthwave":      ["#ff3ea5", "#3df5d0", "#ff9e3d", "#5ab8ff", "#f6e84a", "#ff6cbd", "#7af59a", "#ffd0e4"],
    "neon_city":      ["#00e5ff", "#ff4f8b", "#6cf08c", "#ffb000", "#b48cff", "#66f0ff", "#ff8a3d", "#e4e8ee"],
    "mainframe":      ["#ff6a1f", "#52d68a", "#ffc23d", "#5ab0e8", "#e86ab0", "#f1e7d8", "#c7a0ff", "#ff9a6a"],
    "ships_console":  ["#ffb02e", "#3fb0a6", "#5be3a0", "#7ab8ff", "#ff8c42", "#e3f2f1", "#d49cff", "#ff7a9a"],
    "cassette":       ["#a33a00", "#2b6a2a", "#1d4f8a", "#7a2f6a", "#6e5200", "#0f5f55", "#8a2245", "#4a3fa0"],
}


def branch(i: int) -> str:
    """The mind map colour for branch i (repeats after eight)."""
    cols = BRANCHES[state.name]
    return cols[i % len(cols)]


# How each theme is offered in Settings → Appearance, which map colours it
# uses, its letters, and whether scan lines are drawn over the window
SANS = '"Segoe UI", "SF Pro Text", "Ubuntu", "Noto Sans", sans-serif'
MONO = '"Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo", monospace'
THEME_INFO = {
    "dark":           {"label": "Dark",                "base": "dark",  "font": SANS},
    "light":          {"label": "Light",               "base": "light", "font": SANS},
    "contrast_dark":  {"label": "High contrast dark",  "base": "dark",  "font": SANS},
    "contrast_light": {"label": "High contrast light", "base": "light", "font": SANS},
    "terminal":       {"label": "Green terminal",      "base": "dark",  "font": MONO},
    "crt":            {"label": "CRT",                 "base": "dark",  "font": MONO},
    "night":          {"label": "Night (red)",         "base": "dark",  "font": MONO, "map": "night"},
    "white_phosphor": {"label": "White phosphor",      "base": "dark",  "font": MONO},
    "blue_phosphor":  {"label": "Blue phosphor",       "base": "dark",  "font": MONO},
    "synthwave":      {"label": "Synthwave",           "base": "dark",  "font": MONO},
    "neon_city":      {"label": "Neon city",           "base": "dark",  "font": MONO},
    "mainframe":      {"label": "Mainframe",           "base": "dark",  "font": MONO},
    "ships_console":  {"label": "Ship's console",      "base": "dark",  "font": MONO},
    "cassette":       {"label": "Cassette futurism",   "base": "light", "font": MONO},
}

# The map's own colours (it's a picture, drawn with QPainter): the ground and
# water change with the theme; categories (biomes, resources) stay the same so
# a colour keeps its meaning. "#rrggbbaa" = with transparency.
MAP = {
    "dark": {"ocean": "#1a3a5c", "land": "#2a3a2a", "river": "#2a5a8a", "lake": "#1e4a6e",
             "grid": "#ffffff19", "border": "#ffffff28", "city": "#f0a500", "city_major": "#ffcc44",
             "highlight": "#f0a500", "text": "#e8e8e8", "tooltip": "#141414c8",
             "highland": "#7a6a50", "upland": "#46502f", "ice": "#cfdbe4", "wood": "#24402a", "road": "#c9b27a",
             "road_edge": "#5c5440", "track": "#a88c5a"},
    "light": {"ocean": "#b9d3e8", "land": "#dfe6d3", "river": "#5d8fbf", "lake": "#9cc0de",
              "grid": "#0000001a", "border": "#00000030", "city": "#a86e00", "city_major": "#7a4f00",
              "highlight": "#a86e00", "text": "#161922", "tooltip": "#ffffffe6",
              "highland": "#bfa47a", "upland": "#d4d3a4", "ice": "#f4f8fb", "wood": "#c6dcb4", "road": "#ffffff",
              "road_edge": "#b0a48a", "track": "#8a6d3b"},
    # Night: every map colour a dim red, so the map doesn't dazzle in the dark
    "night": {"ocean": "#0a0000", "land": "#1e0403", "river": "#4a0c08", "lake": "#2e0705",
              "grid": "#ff3a2a1f", "border": "#ff3a2a40", "city": "#ff5a40", "city_major": "#ff8a70",
              "highlight": "#ff5a40", "text": "#ff4a36", "tooltip": "#000000d0",
              "highland": "#5a120a", "upland": "#3a0a06", "ice": "#6a1a12", "wood": "#2a0604", "road": "#a02a1c",
              "road_edge": "#4a0c08", "track": "#7a1e14"},
}
# The book reader's paper (a book looks like paper in every theme). Text set
# as pages is drawn in "ink" on "paper"; "desk" is round the pages in the
# light themes, the theme's own background in the dark ones.
PAPER = {"paper": "#fbf8f1", "ink": "#22201c", "shadow": "#0000004d", "find": "#ffd666"}
# The whole-screen signal lamp (Tools › Signalling): as bright as the screen
# goes, and black between flashes — in every theme but Night (red there)
FLASH = {"on": "#ffffff", "off": "#000000"}
PAPER_NIGHT = {"paper": "#120202", "ink": "#ff4a36", "shadow": "#0000004d", "find": "#5a120a"}


def paper_color(name: str):
    """A QColor for the book reader ("#rrggbbaa" read the way it's written)."""
    from PySide6.QtGui import QColor
    value = (PAPER_NIGHT if THEME_INFO.get(state.name, {}).get("map") == "night" else PAPER)[name]
    if len(value) == 9:                   # #rrggbbaa → QColor wants #aarrggbb
        value = "#" + value[7:9] + value[1:7]
    return QColor(value)

MAP_CATEGORIES = {
    "metal": "#b0b0c0", "energy": "#c08030", "agriculture": "#60a040", "water": "#4090c0",
    "mineral": "#a0a040", "resource": "#808060",
    "Arctic / Tundra": "#c8dce8", "Boreal Forest (Taiga)": "#2a5a2a", "Temperate Forest": "#3a6a3a",
    "Mediterranean / Grassland": "#8a8a40", "Subtropical Desert": "#a09040",
    "Tropical Savanna": "#607a30", "Tropical Rainforest": "#1a5a1a", "Subantarctic": "#6a8a8a",
    "Antarctic": "#c8dce8",
}


def map_color(name: str):
    """A QColor for the map: theme-dependent ground/water, or a fixed category colour."""
    from PySide6.QtGui import QColor
    info = THEME_INFO[state.name]
    value = MAP[info.get("map", info["base"])].get(name) or MAP_CATEGORIES.get(name, "#808080")
    if info.get("map") == "night" and name not in MAP["night"]:
        value = "#b0281c"                 # category colours too: nothing bright at night
    if len(value) == 9:                   # #rrggbbaa → QColor wants #aarrggbb
        value = "#" + value[7:9] + value[1:7]
    return QColor(value)


SURFACES = ("bg", "surface", "card", "raised")
TEXTS = ("text", "text_muted", "text_faint")
MARKS = ("accent", "confirm", "warning", "danger", "line_strong")

# ── Sizes ───────────────────────────────────────────────────────────────────
# Every button is one of these heights. On a phone everything you tap is at
# least 48 (the touch target), so the set collapses.
HEIGHTS = {
    "chip":   28,     # filters, small toggles
    "row":    32,     # buttons inside a row or a card, menu items
    "action": 40,     # dialog actions, header buttons, list rows
    "search": 42,     # search boxes and their rows
    "foot":   54,     # the composer's send/mic, a screen's main button
}
PHONE_HEIGHTS = {"chip": 48, "row": 48, "action": 48, "search": 48, "foot": 56}

# Font steps (px at 100 %). The phone gets one step bigger by default.
FONTS = {
    "caption": 11,    # times, counts, small print
    "small":   12,    # secondary lines, hints
    "body":    13,    # controls, lists, most text
    "reading": 15,    # chat messages and article text
    "title":   16,    # the header name, dialog titles
    "heading": 20,    # a screen's heading
}
PHONE_FONT_EXTRA = 2

# Icons: 14 in chips, 18 on buttons and headings, 20 on the toolbar
ICONS = {"chip": 14, "button": 18, "toolbar": 20}

RADII = {"small": 6, "card": 10, "field": 8, "round": 20}
GAP = 8               # space between an icon and its label, and between buttons in a row

TEXT_SCALES = (100, 115, 130)


class _State(QObject):
    """The theme in use. `changed` fires after a switch (icons redraw on it)."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.name = "dark"
        self.scale = 100
        self.scanlines = True          # scan lines over the window, any theme (Settings can turn them off)


state = _State()


# ── Reading the values ──────────────────────────────────────────────────────

def color(token: str) -> str:
    """'#rrggbb' for a colour token in the current theme."""
    return THEMES[state.name][token]


def height(kind: str) -> int:
    return (PHONE_HEIGHTS if PHONE_LAYOUT else HEIGHTS)[kind]


def font_px(step: str) -> int:
    base = FONTS[step] + (PHONE_FONT_EXTRA if PHONE_LAYOUT else 0)
    return round(base * state.scale / 100)


def icon_px(kind: str) -> int:
    return ICONS[kind]


def fix_height(widget, kind: str):
    """Give a button (or field) one of the fixed heights."""
    widget.setFixedHeight(height(kind))
    return widget


def fix_square(widget, kind: str):
    """A square icon button of a fixed height."""
    h = height(kind)
    widget.setFixedSize(h, h)
    return widget


def qfont(step: str = "body", bold: bool = False):
    """A QFont in this theme's letters and size step — for things drawn by hand
    (the mind map's cards), which the style sheet doesn't reach."""
    from PySide6.QtGui import QFont
    f = QFont()
    f.setFamilies([n.strip().strip('"') for n in THEME_INFO[state.name]["font"].split(",")])
    f.setPixelSize(font_px(step))
    f.setBold(bold)
    return f


def set_font(widget, step: str, bold: bool = False):
    """For the few widgets that set a font in code (the style sheet does the rest)."""
    f = widget.font()
    f.setPixelSize(font_px(step))
    f.setBold(bold)
    widget.setFont(f)
    return widget


# ── Choosing the theme ──────────────────────────────────────────────────────

def system_prefers() -> str:
    """'dark' or 'light' from the operating system (dark when it can't tell)."""
    try:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Light:
            return "light"
    except Exception:
        pass
    return "dark"


# Themes taken out, and the one shown instead to anyone who had picked them
REPLACED = {"teletype": "cassette"}       # (owner, 2026-12-11: "remove teletype")


def resolve(choice: str) -> str:
    """Settings' choice ('auto', 'dark', 'light', a theme) → the theme to show."""
    choice = REPLACED.get(choice, choice)
    return choice if choice in THEMES else system_prefers()


def apply(app, choice: str = "auto", scale: int = 100, scanlines: bool = True):
    """Switch the whole app: style sheet, then everything that draws itself."""
    state.name = resolve(choice)
    state.scale = scale if scale in TEXT_SCALES else 100
    state.scanlines = scanlines
    app.setStyleSheet(stylesheet())
    state.changed.emit()


# ── The style sheet ─────────────────────────────────────────────────────────

_PLACEHOLDER = re.compile(r"@([a-z_]+)")


def stylesheet(template: str = None) -> str:
    """ui/style.qss with every @token filled in for the current theme."""
    if template is None:
        import os
        path = os.path.join(os.path.dirname(__file__), "style.qss")
        with open(path, encoding="utf-8") as f:
            template = f.read()
    values = {}
    values.update(THEMES[state.name])
    values["font_family"] = THEME_INFO[state.name]["font"]
    values["font_mono"] = MONO                 # code (the sandbox card)
    for step in FONTS:
        values["f_" + step] = f"{font_px(step)}px"
    for kind in HEIGHTS:
        values["h_" + kind] = f"{height(kind)}px"
    for name, r in RADII.items():
        values["r_" + name] = f"{r}px"
    values["arrow_down"] = _icon_file("chevron-down", "text_muted")
    values["check_mark"] = _icon_file("check", "on_accent")

    def fill(match):
        key = match.group(1)
        if key not in values:
            raise KeyError(f"style.qss uses @{key}, which theme.py doesn't define")
        return values[key]
    template = re.sub(r"/\*.*?\*/", "", template, flags=re.S)     # comments may mention @names
    return _PLACEHOLDER.sub(fill, template)


def _icon_file(name: str, tone: str) -> str:
    """An icon as a PNG file in this theme's colour, for the style sheet (it can
    only use image files: the combo box arrow, the tick in a checkbox)."""
    import os
    import tempfile
    colour = color(tone)
    folder = os.path.join(tempfile.gettempdir(), "prometheus_icons")
    path = os.path.join(folder, f"{name}-{colour.lstrip('#')}.png")
    if not os.path.exists(path):
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.instance() is None:
            return ""                     # no app yet (a test reading the style sheet): no image
        try:
            from ui import icons
            os.makedirs(folder, exist_ok=True)
            icons.pixmap(name, 14, tone, 2.0).save(path)
        except Exception:
            return ""
    return path.replace("\\", "/")


def fit_controls(root):
    """
    Every field and button inside `root` on the fixed heights: fields and
    combo boxes are rows, buttons not already sized are dialog actions.
    Called once a dialog or panel is built, so nothing is left at Qt's own size.
    """
    from PySide6.QtWidgets import QWidget, QComboBox, QLineEdit, QAbstractSpinBox, \
        QCheckBox, QRadioButton, QPushButton
    sizes = set((PHONE_HEIGHTS if PHONE_LAYOUT else HEIGHTS).values())
    for w in root.findChildren(QWidget):
        if isinstance(w, (QComboBox, QLineEdit, QAbstractSpinBox)):
            if w.minimumHeight() not in sizes or w.minimumHeight() != w.maximumHeight():
                if w.objectName() not in ("chatSearch", "wikiSearch"):
                    fix_height(w, "row" if not PHONE_LAYOUT else "action")
        elif isinstance(w, (QCheckBox, QRadioButton)):
            w.setMinimumHeight(height("row") if not PHONE_LAYOUT else height("action"))
        elif isinstance(w, QPushButton):
            if w.minimumHeight() != w.maximumHeight() or w.maximumHeight() not in sizes:
                fix_height(w, "action")


# ── Contrast (WCAG 2) ───────────────────────────────────────────────────────

def _luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    channels = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# Icons: the plain Lucide ones on Dark, Light and the high-contrast themes; a wireframe
# (thin, square, low-poly — with a faint glow on the dark ones) on the retro and sci-fi themes
PLAIN_ICONS = ("dark", "light", "contrast_dark", "contrast_light")


def icon_style() -> str:
    """'plain', 'wire' (light retro) or 'wire_glow' (dark retro)."""
    name = state.name if state.name in THEME_INFO else "dark"
    if name in PLAIN_ICONS:
        return "plain"
    return "wire" if THEME_INFO[name]["base"] == "light" else "wire_glow"


def scanlines() -> bool:
    """Draw scan lines over the window? Any theme, unless switched off in Settings (on by default)."""
    return bool(state.scanlines)

