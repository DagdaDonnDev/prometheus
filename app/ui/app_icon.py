"""
The app icon per theme (owner, 2026-12-11: "i also meant the app icon itself"). Dark,
Light and the two high-contrast themes show assets/icon.png as it is; the retro and
sci-fi themes show it redrawn in the theme's colours (owner: "make the hand solid of the
main colour and the flame an outline"):

  Step 1: the picture split into its parts by colour — the flame (amber), the hand
          (cream; its dark creases are holes in it, so they stay cut through it)
  Step 2: the flame's edge (the flame minus itself shrunk by a pixel or two), the frame
  Step 3: drawn on the theme's background: the hand solid in the theme's main colour
          (accent_fill), the flame as an outline in the text colour, the frame in the edge
          colour — with a faint glow on the dark themes (theme.icon_style() "wire_glow")

Used for the header logo and the window / taskbar icon, redrawn when the theme changes.
"""

import os

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

from ui import theme

ICON_PATH = os.path.join("assets", "icon.png")
EDGE = 2                     # px (at the source size) each line is
GLOW = 5                     # px the glow spreads (dark themes)
GLOW_ALPHA = 0.35

_parts = {}                  # edge width → (flame, hand, frame) boolean masks of the source
LINE_PX = 1.3                # how wide a line ends up on screen, whatever the size
_cache = {}


def _load_rgb(path: str):
    img = QImage(path).convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    arr = np.frombuffer(img.constBits(), np.uint8, img.bytesPerLine() * h)
    return arr.reshape(h, img.bytesPerLine())[:, :w * 4].reshape(h, w, 4).astype(np.int16)


def _shrink(mask: np.ndarray, n: int) -> np.ndarray:
    """The mask eroded by n pixels (a pixel stays only if all its neighbours are in)."""
    out = mask.copy()
    for _ in range(n):
        m = out
        out = m.copy()
        out[1:, :] &= m[:-1, :]
        out[:-1, :] &= m[1:, :]
        out[:, 1:] &= m[:, :-1]
        out[:, :-1] &= m[:, 1:]
    return out


def _grow(mask: np.ndarray, n: int) -> np.ndarray:
    return ~_shrink(~mask, n)


def parts(path: str = ICON_PATH, edge: int = EDGE):
    """Step 1 + 2: the flame's edge, the hand (solid, creases cut out) and the frame —
    `edge` source pixels wide (wider for a small icon, so the lines still show)."""
    if edge not in _parts:
        width = edge
        rgb = _load_rgb(path)
        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        flame = (r > 190) & (g > 100) & (g < 215) & (b < 120)
        hand = (r > 190) & (g > 175) & (b > 140) & ~flame
        # Tidy: specks of anti-aliasing off, so the edges are clean lines
        flame = _grow(_shrink(flame, 1), 1)
        hand = _grow(_shrink(hand, 1), 1)
        flame_edge = flame & ~_shrink(flame, width)
        h, w = hand.shape
        frame = np.zeros_like(hand)
        inset = max(2, round(w * 0.012))
        frame[inset:inset + width, inset:w - inset] = True
        frame[h - inset - width:h - inset, inset:w - inset] = True
        frame[inset:h - inset, inset:inset + width] = True
        frame[inset:h - inset, w - inset - width:w - inset] = True
        _parts[edge] = (flame_edge, hand, frame)
    return _parts[edge]


def _box(x: np.ndarray, n: int, axis: int) -> np.ndarray:
    """A running average over 2n+1 pixels along one axis (same size out)."""
    k = 2 * n + 1
    pad = [(0, 0), (0, 0)]
    pad[axis] = (n, n)
    c = np.cumsum(np.pad(x, pad), axis=axis)
    zero = np.zeros_like(np.take(c, [0], axis=axis))
    c = np.concatenate([zero, c], axis=axis)
    hi = np.take(c, range(k, c.shape[axis]), axis=axis)
    lo = np.take(c, range(0, c.shape[axis] - k), axis=axis)
    return (hi - lo) / k


def _blur(a: np.ndarray, n: int) -> np.ndarray:
    """A soft spread of the lines (box blur, twice each way) for the glow."""
    out = a.astype(np.float32)
    for _ in range(2):
        out = _box(_box(out, n, 0), n, 1)
    return np.clip(out * 2.2, 0, 1)


def wire_image(colours: dict, glow: bool, edge: int = EDGE) -> QImage:
    """Step 3: the wireframe at the source size, on the theme's background."""
    flame, hand, frame = parts(edge=edge)
    h, w = hand.shape
    out = np.zeros((h, w, 4), np.float32)
    bg = QColor(colours["bg"])
    out[..., 0], out[..., 1], out[..., 2], out[..., 3] = bg.red(), bg.green(), bg.blue(), 255
    for mask, key in ((frame, "line_strong"), (hand, "accent_fill"), (flame, "text")):
        c = QColor(colours[key])
        col = np.array([c.red(), c.green(), c.blue()], np.float32)
        if glow:
            a = _blur(mask, GLOW)[..., None] * GLOW_ALPHA
            out[..., :3] = out[..., :3] * (1 - a) + col * a
        out[mask, :3] = col
    data = np.ascontiguousarray(out.astype(np.uint8))
    img = QImage(data.data, w, h, w * 4, QImage.Format_RGBA8888).copy()
    return img


def pixmap(size: int, dpr: float = 2.0) -> QPixmap:
    """The icon for the current theme at `size` px."""
    style = theme.icon_style()
    colours = {k: theme.color(k) for k in ("bg", "text", "accent_fill", "line_strong")}
    key = (style, size, dpr, tuple(sorted(colours.items())))
    if key not in _cache:
        if style == "plain" or not os.path.exists(ICON_PATH):
            src = QPixmap(ICON_PATH)
        else:
            px = int(round(size * dpr))
            source = QImage(ICON_PATH).width() or 435
            edge = max(EDGE, int(round(LINE_PX * source / px)))
            src = QPixmap.fromImage(wire_image(colours, glow=style == "wire_glow", edge=edge))
        px = int(round(size * dpr))
        pix = src.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pix.setDevicePixelRatio(dpr)
        _cache[key] = pix
    return _cache[key]


def icon() -> QIcon:
    """For the window and the taskbar: the same picture at the usual sizes."""
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(pixmap(s, 1.0))
    return ic
