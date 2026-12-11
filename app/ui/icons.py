"""
Icons: one set (Lucide, outline, 2 px stroke — assets/icons, ISC licence in
assets/icons/LICENSE), drawn in theme colours, redrawn when the theme changes.

    icons.put(button, "settings")                 # icon on a button (redraws itself)
    icons.put(button, "trash-2", tone="danger")   # a coloured mark (never the text)
    icons.label(label_widget, "user")             # an icon in a QLabel (headings)
    icons.icon("search")                          # a QIcon, for menus and lists

Sizes come from theme.ICONS: 14 in chips, 18 on buttons and headings, 20 on
the toolbar. An icon-only button must also get a tooltip and an accessible
name — put(..., tip="…") sets both.
"""

import os
import weakref

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui import theme

ICON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icons")

# What each section shows (sections keep their old emoji in the saved tabs,
# but the menu draws these). A section you made yourself gets a folder.
SECTION_ICONS = {
    "prometheus": "message-circle", "wikipedia": "library-big", "survival": "flame",
    "medical": "heart-pulse", "electronics": "zap", "navigation": "compass",
    "farming": "sprout", "build": "hammer", "chemistry": "flask-conical", "coding": "code-xml",
    "messages": "radio", "review": "list-checks",
}

_svg_cache: dict = {}
_pixmaps: dict = {}
# Widgets showing an icon → how to redraw it after a theme switch
_live: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def section_icon(tab_id: str, chosen: str = "") -> str:
    """A built-in section's icon; a section you made: the icon you picked
    (older ones saved an emoji — they get a folder)."""
    if tab_id in SECTION_ICONS:
        return SECTION_ICONS[tab_id]
    if chosen and os.path.exists(os.path.join(ICON_DIR, chosen + ".svg")):
        return chosen
    return "folder"


def _svg(name: str) -> str:
    if name not in _svg_cache:
        with open(os.path.join(ICON_DIR, name + ".svg"), encoding="utf-8") as f:
            _svg_cache[name] = f.read()
    return _svg_cache[name]


# ── Wireframe icons (owner, 2026-12-11: the retro and sci-fi themes get "a wireframe design";
#    Dark, Light and the two high-contrast themes keep the plain ones) ──────────────────────
WIRE_WIDTH = 1.25            # the thin line (Lucide's own is 2)
GLOW_WIDTH = 3.4             # the faint glow under it, like a vector display (dark themes only)
GLOW_OPACITY = 0.22


def _polygon(cx: float, cy: float, r: float) -> str:
    """A circle as straight sides (8, or 12 for big ones) — the low-poly look."""
    import math
    sides = 12 if r > 6 else 8
    pts = " ".join(f"{cx + r * math.cos(math.pi * 2 * i / sides + math.pi / sides):.2f},"
                   f"{cy + r * math.sin(math.pi * 2 * i / sides + math.pi / sides):.2f}" for i in range(sides))
    return f'<polygon points="{pts}"'


def wireframe(svg: str, width: float = WIRE_WIDTH) -> str:
    """
    A Lucide icon as a wireframe: thin lines, square ends, sharp corners (no rounded
    rectangles), circles as polygons. Step by step, on the SVG text itself.
    """
    import re
    s = re.sub(r'stroke-width="[^"]*"', f'stroke-width="{width}"', svg)
    s = s.replace('stroke-linecap="round"', 'stroke-linecap="square"')
    s = s.replace('stroke-linejoin="round"', 'stroke-linejoin="miter"')
    s = re.sub(r'\s(?:rx|ry)="[^"]*"', "", s)

    def circle(m):
        attrs = dict(re.findall(r'(cx|cy|r)="([^"]*)"', m.group(0)))
        try:
            return _polygon(float(attrs["cx"]), float(attrs["cy"]), float(attrs["r"]))
        except (KeyError, ValueError):
            return m.group(0)
    return re.sub(r"<circle\b[^>]*?(?=\s*/?>)", circle, s)


def _render(data: str, px: int, painter: QPainter, opacity: float = 1.0):
    renderer = QSvgRenderer(QByteArray(data.encode("utf-8")))
    painter.setOpacity(opacity)
    renderer.render(painter, QRectF(0, 0, px, px))


def pixmap(name: str, size: int, tone: str = "text_muted", dpr: float = 2.0) -> QPixmap:
    """The icon drawn at `size` px in a theme colour (crisp on high-DPI screens) — as a
    wireframe in the themes that use one (theme.icon_style())."""
    colour = theme.color(tone)
    style = theme.icon_style()
    key = (name, size, colour, dpr, style)
    if key not in _pixmaps:
        data = _svg(name).replace("currentColor", colour)
        px = int(round(size * dpr))
        pix = QPixmap(px, px)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        if style == "plain":
            _render(data, px, p)
        else:
            if style == "wire_glow":                 # Step 1: the glow (dark themes)
                _render(wireframe(data, GLOW_WIDTH), px, p, GLOW_OPACITY)
            _render(wireframe(data), px, p)          # Step 2: the thin line
        p.end()
        pix.setDevicePixelRatio(dpr)
        _pixmaps[key] = pix
    return _pixmaps[key]


def icon(name: str, tone: str = "text_muted", size: int = None, on_tone: str = None) -> QIcon:
    """A QIcon: the tone normally, faint when disabled, full text colour when active.
    on_tone: the colour when the button is checked (selected) — amber, the
    owner's pick for "this one is selected" (2026-12-03, option 4)."""
    size = size or theme.icon_px("button")
    ic = QIcon()
    ic.addPixmap(pixmap(name, size, tone), QIcon.Normal)
    ic.addPixmap(pixmap(name, size, "text" if tone == "text_muted" else tone), QIcon.Active)
    ic.addPixmap(pixmap(name, size, "text" if tone == "text_muted" else tone), QIcon.Selected)
    ic.addPixmap(pixmap(name, size, "text_faint"), QIcon.Disabled)
    if on_tone:
        for mode in (QIcon.Normal, QIcon.Active, QIcon.Selected):
            ic.addPixmap(pixmap(name, size, on_tone), mode, QIcon.On)
    return ic


def _on_tone(button, tone: str):
    """Checkable buttons with a plain icon show it amber while checked."""
    checkable = getattr(button, "isCheckable", None)
    return "accent" if checkable and checkable() and tone in ("text_muted", "text_faint") else None


def put(button, name: str, tone: str = "text_muted", kind: str = "button", tip: str = None):
    """Icon on a button; redrawn on theme change. tip = tooltip + accessible name."""
    size = theme.icon_px(kind)
    button.setIcon(icon(name, tone, size, _on_tone(button, tone)))
    button.setIconSize(QSize(size, size))
    if tip:
        button.setToolTip(tip)
        button.setAccessibleName(tip)
    _live[button] = ("button", name, tone, kind)
    return button


def label(widget, name: str, tone: str = "text_muted", kind: str = "button"):
    """Icon in a QLabel (the icon half of an icon + label heading)."""
    size = theme.icon_px(kind)
    widget.setPixmap(pixmap(name, size, tone))
    widget.setFixedSize(size, size)
    _live[widget] = ("label", name, tone, kind)
    return widget


def clear(button):
    button.setIcon(QIcon())
    _live.pop(button, None)


def _redraw():
    """After a theme switch: every icon on screen in the new colours."""
    _pixmaps.clear()
    for widget, (how, name, tone, kind) in list(_live.items()):
        try:
            if how == "button":
                size = theme.icon_px(kind)
                widget.setIcon(icon(name, tone, size, _on_tone(widget, tone)))
            else:
                widget.setPixmap(pixmap(name, theme.icon_px(kind), tone))
        except RuntimeError:          # the widget was deleted on the C++ side
            _live.pop(widget, None)


theme.state.changed.connect(_redraw)


def heading(text: str, name: str = None, step: str = "title"):
    """A heading: icon + label in a row with the same gap everywhere."""
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget
    row = QWidget()
    row.setObjectName("heading")
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(theme.GAP)
    row.icon_label = None
    if name:
        row.icon_label = label(QLabel(), name, "text_muted", "button")
        lay.addWidget(row.icon_label, 0, Qt.AlignVCenter)
    text_label = QLabel(text)
    text_label.setObjectName("headingText" if step == "title" else "screenHeading")
    lay.addWidget(text_label, 0, Qt.AlignVCenter)
    lay.addStretch()
    row.text_label = text_label
    return row
