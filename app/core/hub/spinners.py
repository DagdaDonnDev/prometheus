"""
One-line spinners for "someone is typing" in the walkie-talkie (owner, 2026-12-11: "do
the loop one or even an option to switch between"). Ported from the owner's spinner code
(the one-row ones; each is drawn after "[name]> "). No Qt.

  frame(name, i) → the picture at step i     STEP_MS → how fast steps go (12 a second)
"""

import math

STEP_MS = 83                 # 12 frames a second, as in the original

# Quadrant blocks by which of upper left, upper right, lower left, lower right are filled
QUAD = " ▗▖▄▝▐▞▟▘▚▌▙▀▜▛█"


def _quad(ul: int, ur: int, ll: int, lr: int) -> str:
    return QUAD[(ul << 3) | (ur << 2) | (ll << 1) | lr]


def _ping(n: int, i: int) -> int:
    """0 … n-1 … 0, over and over."""
    k = i % (2 * n - 2)
    return k if k < n else 2 * n - 2 - k


def loop(i: int) -> str:
    """A snake of four quadrants running round a three-cell strip."""
    path = [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (5, 1), (4, 1), (3, 1), (2, 1), (1, 1), (0, 1)]
    on = {path[(i + k) % 12] for k in range(4)}
    at = lambda x, y: 1 if (x, y) in on else 0      # noqa: E731
    return "".join(_quad(at(x, 0), at(x + 1, 0), at(x, 1), at(x + 1, 1)) for x in (0, 2, 4))


def classic(i: int) -> str:
    """| / - \\ — a quarter turn every third frame."""
    return "|/-\\"[(i // 3) % 4]


def bounce(i: int) -> str:
    p = _ping(6, i)
    return "[" + " " * p + "o" + " " * (5 - p) + "]"


def scan(i: int) -> str:
    head, way = _ping(7, i), (-1 if i % 12 < 6 else 1)
    return "".join("█" if x == head else "▓" if x == head + way else "░" if x == head + 2 * way else "·"
                   for x in range(7))


def wave(i: int) -> str:
    return "".join("▁▂▃▄▅▆▇█"[round(3.5 + 3.5 * math.sin((x - i) * math.pi / 4))] for x in range(7))


def slide(i: int) -> str:
    start = (i % 10) - 2
    return "[" + "".join("=" if 0 <= x - start < 3 else " " for x in range(8)) + "]"


SPINNERS = {"loop": loop, "classic": classic, "bounce": bounce, "scan": scan, "wave": wave, "slide": slide}
NAMES = {"loop": "Loop", "classic": "Classic  | / - \\", "bounce": "Bounce", "scan": "Scan",
         "wave": "Wave", "slide": "Slide"}
DEFAULT = "loop"


def frame(name: str, i: int) -> str:
    return SPINNERS.get(name, SPINNERS[DEFAULT])(i)
