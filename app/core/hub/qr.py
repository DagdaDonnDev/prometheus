"""
QR codes, both ways, with the standard library only — the laptop draws one (Settings ›
Phone and Hub) and the phone reads it from its camera or a photo. No numpy, no Pillow, no
zbar: the phone app is pure Python on top of Qt.

  encode(text, level="M")        -> rows of True (dark) / False (light), no quiet zone
  decode_matrix(rows)            -> the text in a clean grid of modules
  decode_gray(pixels, w, h, ...) -> the text in a camera picture (8-bit grey), or None

Reading a picture, step by step:
  1. Black and white: each small block of the picture gets its own threshold (the mean of
     the blocks around it), so a shadow across a screen doesn't hide half the code.
  2. The three big squares (finder patterns): a dark-light-dark-light-dark run of 1:1:3:1:1
     along a row, checked again down the column and back along the row.
  3. Three of them that make a right angle: the corner one is top-left. How far apart they
     are says how many modules wide the code is.
  4. The small square near the fourth corner (alignment pattern), so a code seen at an
     angle still lines up; without it the three corners give a flat (affine) fit.
  5. Read the middle of every module, then decode it like a clean grid: format bits →
     unmask → codewords → Reed-Solomon error correction → the text.
"""

import re
from typing import List, Optional, Sequence

# ── Galois field GF(256), the arithmetic Reed-Solomon works in ──────────────────────────

EXP = [0] * 512
LOG = [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def _div(a: int, b: int) -> int:
    if b == 0:
        raise ZeroDivisionError
    return 0 if a == 0 else EXP[(LOG[a] - LOG[b]) % 255]


def _eval(poly: Sequence[int], x: int) -> int:
    """poly: highest power first."""
    y = poly[0]
    for c in poly[1:]:
        y = _mul(y, x) ^ c
    return y


_GENERATORS = {}


def _generator(n: int) -> List[int]:
    if n not in _GENERATORS:
        g = [1]
        for i in range(n):
            nxt = g + [0]
            for j, c in enumerate(g):
                nxt[j + 1] ^= _mul(c, EXP[i])
            g = nxt
        _GENERATORS[n] = g
    return _GENERATORS[n]


def rs_encode(data: Sequence[int], n: int) -> List[int]:
    """The n error-correction bytes for data."""
    g = _generator(n)
    out = list(data) + [0] * n
    for i in range(len(data)):
        coef = out[i]
        if coef:
            for j in range(1, len(g)):
                out[i + j] ^= _mul(g[j], coef)
    return out[len(data):]


def rs_correct(msg: Sequence[int], n: int) -> List[int]:
    """
    msg = data + n error-correction bytes. Returns it corrected, or raises ValueError.
    Step 1: syndromes (all zero = nothing wrong)
    Step 2: Berlekamp-Massey → the error locator polynomial
    Step 3: its roots → where the errors are (Chien search)
    Step 4: how big each error is: solve the syndrome equations for them (Gaussian
            elimination in GF(256)) — then check the syndromes are zero now.
    """
    msg = list(msg)
    synd = [_eval(msg, EXP[i]) for i in range(n)]
    if not any(synd):
        return msg
    loc, old = [1], [1]
    for i in range(n):
        delta = synd[i]
        for j in range(1, len(loc)):
            delta ^= _mul(loc[-(j + 1)], synd[i - j])
        old = old + [0]
        if delta:
            if len(old) > len(loc):
                new = [_mul(c, delta) for c in old]
                old = [_mul(c, _div(1, delta)) for c in loc]
                loc = new
            scaled = [_mul(c, delta) for c in old]
            pad = len(scaled) - len(loc)
            if pad > 0:
                loc = [0] * pad + loc
            elif pad < 0:
                scaled = [0] * (-pad) + scaled
            loc = [a ^ b for a, b in zip(loc, scaled)]
    while loc and loc[0] == 0:
        loc.pop(0)
    errs = len(loc) - 1
    if errs * 2 > n or errs <= 0:
        raise ValueError("too many errors")
    size = len(msg)
    where = [idx for idx in range(size) if _eval(loc, EXP[(255 - (size - 1 - idx)) % 255]) == 0]
    if len(where) != errs:
        raise ValueError("too many errors")
    xs = [EXP[(size - 1 - idx) % 255] for idx in where]
    # S_j = sum_k e_k * X_k^j for j = 0..errs-1
    rows = []
    for j in range(errs):
        rows.append([EXP[(LOG[x] * j) % 255] for x in xs] + [synd[j]])
    for col in range(errs):
        pivot = next((r for r in range(col, errs) if rows[r][col]), None)
        if pivot is None:
            raise ValueError("can't correct")
        rows[col], rows[pivot] = rows[pivot], rows[col]
        inv = _div(1, rows[col][col])
        rows[col] = [_mul(v, inv) for v in rows[col]]
        for r in range(errs):
            if r != col and rows[r][col]:
                f = rows[r][col]
                rows[r] = [a ^ _mul(f, b) for a, b in zip(rows[r], rows[col])]
    for k, idx in enumerate(where):
        msg[idx] ^= rows[k][errs]
    if any(_eval(msg, EXP[i]) for i in range(n)):
        raise ValueError("can't correct")
    return msg


# ── The symbol's layout ─────────────────────────────────────────────────────────────────

LEVELS = "LMQH"
LEVEL_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}       # the two format bits per level

# Error-correction blocks per version (1-40), per level L, M, Q, H:
# "count x total/data" for each group of blocks.
_BLOCKS = (
    "1x26/19,1x26/16,1x26/13,1x26/9;"
    "1x44/34,1x44/28,1x44/22,1x44/16;"
    "1x70/55,1x70/44,2x35/17,2x35/13;"
    "1x100/80,2x50/32,2x50/24,4x25/9;"
    "1x134/108,2x67/43,2x33/15 2x34/16,2x33/11 2x34/12;"
    "2x86/68,4x43/27,4x43/19,4x43/15;"
    "2x98/78,4x49/31,2x32/14 4x33/15,4x39/13 1x40/14;"
    "2x121/97,2x60/38 2x61/39,4x40/18 2x41/19,4x40/14 2x41/15;"
    "2x146/116,3x58/36 2x59/37,4x36/16 4x37/17,4x36/12 4x37/13;"
    "2x86/68 2x87/69,4x69/43 1x70/44,6x43/19 2x44/20,6x43/15 2x44/16;"
    "4x101/81,1x80/50 4x81/51,4x50/22 4x51/23,3x36/12 8x37/13;"
    "2x116/92 2x117/93,6x58/36 2x59/37,4x46/20 6x47/21,7x42/14 4x43/15;"
    "4x133/107,8x59/37 1x60/38,8x44/20 4x45/21,12x33/11 4x34/12;"
    "3x145/115 1x146/116,4x64/40 5x65/41,11x36/16 5x37/17,11x36/12 5x37/13;"
    "5x109/87 1x110/88,5x65/41 5x66/42,5x54/24 7x55/25,11x36/12 7x37/13;"
    "5x122/98 1x123/99,7x73/45 3x74/46,15x43/19 2x44/20,3x45/15 13x46/16;"
    "1x135/107 5x136/108,10x74/46 1x75/47,1x50/22 15x51/23,2x42/14 17x43/15;"
    "5x150/120 1x151/121,9x69/43 4x70/44,17x50/22 1x51/23,2x42/14 19x43/15;"
    "3x141/113 4x142/114,3x70/44 11x71/45,17x47/21 4x48/22,9x39/13 16x40/14;"
    "3x135/107 5x136/108,3x67/41 13x68/42,15x54/24 5x55/25,15x43/15 10x44/16;"
    "4x144/116 4x145/117,17x68/42,17x50/22 6x51/23,19x46/16 6x47/17;"
    "2x139/111 7x140/112,17x74/46,7x54/24 16x55/25,34x37/13;"
    "4x151/121 5x152/122,4x75/47 14x76/48,11x54/24 14x55/25,16x45/15 14x46/16;"
    "6x147/117 4x148/118,6x73/45 14x74/46,11x54/24 16x55/25,30x46/16 2x47/17;"
    "8x132/106 4x133/107,8x75/47 13x76/48,7x54/24 22x55/25,22x45/15 13x46/16;"
    "10x142/114 2x143/115,19x74/46 4x75/47,28x50/22 6x51/23,33x46/16 4x47/17;"
    "8x152/122 4x153/123,22x73/45 3x74/46,8x53/23 26x54/24,12x45/15 28x46/16;"
    "3x147/117 10x148/118,3x73/45 23x74/46,4x54/24 31x55/25,11x45/15 31x46/16;"
    "7x146/116 7x147/117,21x73/45 7x74/46,1x53/23 37x54/24,19x45/15 26x46/16;"
    "5x145/115 10x146/116,19x75/47 10x76/48,15x54/24 25x55/25,23x45/15 25x46/16;"
    "13x145/115 3x146/116,2x74/46 29x75/47,42x54/24 1x55/25,23x45/15 28x46/16;"
    "17x145/115,10x74/46 23x75/47,10x54/24 35x55/25,19x45/15 35x46/16;"
    "17x145/115 1x146/116,14x74/46 21x75/47,29x54/24 19x55/25,11x45/15 46x46/16;"
    "13x145/115 6x146/116,14x74/46 23x75/47,44x54/24 7x55/25,59x46/16 1x47/17;"
    "12x151/121 7x152/122,12x75/47 26x76/48,39x54/24 14x55/25,22x45/15 41x46/16;"
    "6x151/121 14x152/122,6x75/47 34x76/48,46x54/24 10x55/25,2x45/15 64x46/16;"
    "17x152/122 4x153/123,29x74/46 14x75/47,49x54/24 10x55/25,24x45/15 46x46/16;"
    "4x152/122 18x153/123,13x74/46 32x75/47,48x54/24 14x55/25,42x45/15 32x46/16;"
    "20x147/117 4x148/118,40x75/47 7x76/48,43x54/24 22x55/25,10x45/15 67x46/16;"
    "19x148/118 6x149/119,18x75/47 31x76/48,34x54/24 34x55/25,20x45/15 61x46/16;"
)
BLOCKS = {}
for _v, _row in enumerate(_BLOCKS.rstrip(";").split(";"), start=1):
    for _lv, _part in zip(LEVELS, _row.split(",")):
        groups = []
        for g in _part.split():
            count, rest = g.split("x")
            total, data = rest.split("/")
            groups.append((int(count), int(total), int(data)))
        BLOCKS[(_v, _lv)] = groups

ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def size_of(version: int) -> int:
    return 17 + 4 * version


def alignment_positions(version: int) -> List[int]:
    if version == 1:
        return []
    num = version // 7 + 2
    last = size_of(version) - 7
    step = 26 if version == 32 else (version * 4 + num * 2 + 1) // (num * 2 - 2) * 2
    return [6] + sorted(last - i * step for i in range(num - 1))


def data_capacity(version: int, level: str) -> int:
    return sum(c * d for c, _t, d in BLOCKS[(version, level)])


def _function_map(version: int) -> List[List[bool]]:
    """True where a module is part of the fixed patterns (not data)."""
    n = size_of(version)
    f = [[False] * n for _ in range(n)]

    def box(r0, c0, h, w):
        for r in range(max(0, r0), min(n, r0 + h)):
            for c in range(max(0, c0), min(n, c0 + w)):
                f[r][c] = True
    box(0, 0, 9, 9)                                  # finders + separators + format
    box(0, n - 8, 9, 8)
    box(n - 8, 0, 8, 9)
    for i in range(n):
        f[6][i] = f[i][6] = True                     # timing
    pos = alignment_positions(version)
    for r in pos:
        for c in pos:
            if (r, c) in ((6, 6), (6, pos[-1]), (pos[-1], 6)):
                continue
            box(r - 2, c - 2, 5, 5)
    if version >= 7:
        box(0, n - 11, 6, 3)
        box(n - 11, 0, 3, 6)
    return f


_FUNCTION_MAPS = {}


def function_map(version: int) -> List[List[bool]]:
    if version not in _FUNCTION_MAPS:
        _FUNCTION_MAPS[version] = _function_map(version)
    return _FUNCTION_MAPS[version]


def _zigzag(version: int):
    """The data modules in reading order: two columns at a time, up then down."""
    n = size_of(version)
    f = function_map(version)
    col, up = n - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        for k in range(n):
            r = n - 1 - k if up else k
            for c in (col, col - 1):
                if not f[r][c]:
                    yield r, c
        up = not up
        col -= 2


MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


def format_bits(level: str, mask: int) -> int:
    data = LEVEL_BITS[level] << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


def version_bits(version: int) -> int:
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return version << 12 | rem


_FORMATS = {format_bits(lv, m): (lv, m) for lv in LEVELS for m in range(8)}


def _format_places(n: int):
    """(row, col) of format bit i, for both copies."""
    first = [(i, 8) for i in range(6)] + [(7, 8), (8, 8), (8, 7)] + [(8, 14 - i) for i in range(9, 15)]
    second = [(8, n - 1 - i) for i in range(8)] + [(n - 15 + i, 8) for i in range(8, 15)]
    return first, second


def _version_places(n: int):
    """(row, col) of version bit i, both copies."""
    a = [(i // 3, n - 11 + i % 3) for i in range(18)]
    b = [(n - 11 + i % 3, i // 3) for i in range(18)]
    return a, b


# ── Writing ─────────────────────────────────────────────────────────────────────────────

class _Bits:
    def __init__(self):
        self.bits: List[int] = []

    def put(self, value: int, length: int):
        for i in range(length - 1, -1, -1):
            self.bits.append((value >> i) & 1)


def _count_bits(version: int) -> int:
    return 8 if version <= 9 else 16


def encode(text: str, level: str = "M", version: Optional[int] = None, mask: Optional[int] = None):
    """
    The QR code for text (byte mode, UTF-8), smallest version that fits.
    Returns rows of booleans (True = dark), without the quiet zone.
    """
    data = text.encode("utf-8")
    for v in ([version] if version else range(1, 41)):
        if 4 + _count_bits(v) + 8 * len(data) <= data_capacity(v, level) * 8:
            break
    else:
        raise ValueError("too long for a QR code")
    cap = data_capacity(v, level) * 8
    bits = _Bits()
    bits.put(0b0100, 4)
    bits.put(len(data), _count_bits(v))
    for b in data:
        bits.put(b, 8)
    bits.put(0, min(4, cap - len(bits.bits)))
    bits.put(0, -len(bits.bits) % 8)
    pad = 0
    while len(bits.bits) < cap:
        bits.put((0xEC, 0x11)[pad % 2], 8)
        pad += 1
    words = [int("".join(map(str, bits.bits[i:i + 8])), 2) for i in range(0, cap, 8)]
    # Step: split into blocks, add each block's error correction, interleave
    blocks, pos = [], 0
    for count, total, dlen in BLOCKS[(v, level)]:
        for _ in range(count):
            d = words[pos:pos + dlen]
            pos += dlen
            blocks.append((d, rs_encode(d, total - dlen)))
    out = []
    for i in range(max(len(d) for d, _e in blocks)):
        out += [d[i] for d, _e in blocks if i < len(d)]
    for i in range(len(blocks[0][1])):
        out += [e[i] for _d, e in blocks]
    # Step: the fixed patterns, then the data, then the best mask
    n = size_of(v)
    base = [[False] * n for _ in range(n)]
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):
        for r in range(7):
            for c in range(7):
                base[r0 + r][c0 + c] = (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4))
    for i in range(8, n - 8):
        base[6][i] = base[i][6] = i % 2 == 0
    pos_a = alignment_positions(v)
    for r in pos_a:
        for c in pos_a:
            if (r, c) in ((6, 6), (6, pos_a[-1]), (pos_a[-1], 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    base[r + dr][c + dc] = max(abs(dr), abs(dc)) != 1
    if v >= 7:
        vb = version_bits(v)
        for places in _version_places(n):
            for i, (r, c) in enumerate(places):
                base[r][c] = bool(vb >> i & 1)
    stream = [(w >> (7 - i)) & 1 for w in out for i in range(8)]
    cells = list(_zigzag(v))
    for i, (r, c) in enumerate(cells):
        base[r][c] = bool(stream[i]) if i < len(stream) else False
    best = None
    for m in ([mask] if mask is not None else range(8)):
        grid = [row[:] for row in base]
        fn = MASKS[m]
        for r, c in cells:
            if fn(r, c):
                grid[r][c] = not grid[r][c]
        fb = format_bits(level, m)
        for places in _format_places(n):
            for i, (r, c) in enumerate(places):
                grid[r][c] = bool(fb >> i & 1)
        grid[n - 8][8] = True
        score = _penalty(grid) if mask is None else 0
        if best is None or score < best[0]:
            best = (score, grid)
    return best[1]


def _penalty(grid) -> int:
    """The standard's four penalty rules (lower is easier to read)."""
    n = len(grid)
    score = 0
    lines = grid + [list(col) for col in zip(*grid)]
    pattern = re.compile(r"(?=(10111010000|00001011101))")
    for line in lines:
        run, prev = 0, None
        for v in line:
            if v == prev:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run, prev = 1, v
        if run >= 5:
            score += run - 2
        score += 40 * len(pattern.findall("".join("1" if v else "0" for v in line)))
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    dark = sum(sum(row) for row in grid)
    score += abs(dark * 20 - n * n * 10) // (n * n) * 10
    return score


def to_text(grid, quiet: int = 2, invert: bool = True) -> str:
    """
    The code in a console, two rows per line with half blocks (▀ ▄ █). invert: draw
    the LIGHT modules (a console is light text on dark, so the code comes out dark-on-light).
    """
    n = len(grid)
    size = n + 2 * quiet

    def dark(r, c):
        r, c = r - quiet, c - quiet
        on = 0 <= r < n and 0 <= c < n and bool(grid[r][c])
        return on != invert
    lines = []
    for r in range(0, size, 2):
        line = []
        for c in range(size):
            top, bottom = dark(r, c), r + 1 < size and dark(r + 1, c)
            line.append("█" if top and bottom else "▀" if top else "▄" if bottom else " ")
        lines.append("".join(line))
    return "\n".join(lines)


# ── Reading a clean grid ────────────────────────────────────────────────────────────────

def _read_format(grid) -> Optional[tuple]:
    n = len(grid)
    best = None
    for places in _format_places(n):
        got = 0
        for i, (r, c) in enumerate(places):
            if grid[r][c]:
                got |= 1 << i
        for code, what in _FORMATS.items():
            d = bin(code ^ got).count("1")
            if best is None or d < best[0]:
                best = (d, what)
    return best[1] if best and best[0] <= 3 else None


def decode_matrix(grid) -> str:
    """The text in a grid of modules (rows of truthy = dark). Raises ValueError."""
    n = len(grid)
    if n < 21 or (n - 17) % 4 or any(len(row) != n for row in grid):
        raise ValueError("not a QR code size")
    v = (n - 17) // 4
    if not 1 <= v <= 40:
        raise ValueError("not a QR code size")
    found = _read_format(grid)
    if found is None:
        raise ValueError("can't read the format bits")
    level, mask = found
    fn = MASKS[mask]
    bits = [(1 if grid[r][c] else 0) ^ (1 if fn(r, c) else 0) for r, c in _zigzag(v)]
    groups = BLOCKS[(v, level)]
    total = sum(c * t for c, t, _d in groups)
    words = [int("".join(map(str, bits[i * 8:i * 8 + 8])), 2) for i in range(total)]
    # Step: un-interleave into blocks, correct each
    sizes = [(t, d) for c, t, d in groups for _ in range(c)]
    datas = [[] for _ in sizes]
    eccs = [[] for _ in sizes]
    pos = 0
    for i in range(max(d for _t, d in sizes)):
        for b, (_t, d) in enumerate(sizes):
            if i < d:
                datas[b].append(words[pos])
                pos += 1
    for i in range(sizes[0][0] - sizes[0][1]):
        for b in range(len(sizes)):
            eccs[b].append(words[pos])
            pos += 1
    data = []
    for (t, d), dd, ee in zip(sizes, datas, eccs):
        data += rs_correct(dd + ee, t - d)[:d]
    return _parse(data, v)


def _parse(data: Sequence[int], version: int) -> str:
    bits = "".join(f"{b:08b}" for b in data)
    pos = 0
    out = bytearray()
    text = []

    def take(k):
        nonlocal pos
        if pos + k > len(bits):
            raise ValueError("ran out of bits")
        v = int(bits[pos:pos + k], 2)
        pos += k
        return v

    def flush():
        if out:
            try:
                text.append(out.decode("utf-8"))
            except UnicodeDecodeError:
                text.append(out.decode("latin-1"))
            out.clear()
    small, mid = version <= 9, version <= 26
    while pos + 4 <= len(bits):
        mode = take(4)
        if mode == 0:
            break
        if mode == 0b0100:                                    # bytes
            count = take(8 if small else 16)
            for _ in range(count):
                out.append(take(8))
        elif mode == 0b0111:                                  # ECI: which character set
            first = take(8)
            if first & 0x80:
                take(8 if not first & 0x40 else 16)
        elif mode == 0b0001:                                  # digits
            flush()
            count = take(10 if small else 12 if mid else 14)
            digits = ""
            while count >= 3:
                digits += f"{take(10):03d}"
                count -= 3
            if count == 2:
                digits += f"{take(7):02d}"
            elif count == 1:
                digits += str(take(4))
            text.append(digits)
        elif mode == 0b0010:                                  # capitals and digits
            flush()
            count = take(9 if small else 11 if mid else 13)
            chars = ""
            while count >= 2:
                v = take(11)
                chars += ALNUM[v // 45] + ALNUM[v % 45]
                count -= 2
            if count:
                chars += ALNUM[take(6)]
            text.append(chars)
        else:
            raise ValueError(f"mode {mode} isn't read here")
    flush()
    return "".join(text)


# ── Reading a picture ───────────────────────────────────────────────────────────────────

# DARK[t]: bytes.translate table, grey ≤ t → 1 (dark), else 0
DARK = [bytes(1 if g <= t else 0 for g in range(256)) for t in range(256)]
_FLIP = bytes([1, 0]) + bytes(254)
_RUN = re.compile(rb"\x01+|\x00+")


def _rows_of(pixels: bytes, width: int, height: int, stride: int) -> List[bytes]:
    return [bytes(pixels[y * stride:y * stride + width]) for y in range(height)]


def _local_threshold(rows: List[bytes], width: int, height: int) -> List[bytes]:
    """
    Each block's threshold = the mean of the 5×5 blocks around it (a flat block counts
    as half its darkest, so a plain white patch stays white).
    """
    size = max(4, min(width, height) // 40)
    bw, bh = (width + size - 1) // size, (height + size - 1) // size
    means = [[0] * bw for _ in range(bh)]
    for by in range(bh):
        y0, y1 = by * size, min(height, by * size + size)
        for bx in range(bw):
            x0, x1 = bx * size, min(width, bx * size + size)
            total, lo, hi = 0, 255, 0
            for y in range(y0, y1):
                seg = rows[y][x0:x1]
                total += sum(seg)
                lo, hi = min(lo, min(seg)), max(hi, max(seg))
            mean = total // ((y1 - y0) * (x1 - x0))
            if hi - lo <= 24:
                mean = lo // 2
                if by and bx:
                    near = (means[by - 1][bx] + 2 * means[by][bx - 1] + means[by - 1][bx - 1]) // 4
                    if lo < near:
                        mean = near
            means[by][bx] = mean
    out = []
    thresholds = [[0] * bw for _ in range(bh)]
    for by in range(bh):
        for bx in range(bw):
            ys = range(max(0, by - 2), min(bh, by + 3))
            xs = range(max(0, bx - 2), min(bw, bx + 3))
            thresholds[by][bx] = sum(means[y][x] for y in ys for x in xs) // (len(ys) * len(xs))
    for y in range(height):
        row, th = rows[y], thresholds[y // size]
        out.append(b"".join(row[bx * size:bx * size + size].translate(DARK[th[bx]]) for bx in range(bw)))
    return out


def _global_threshold(rows: List[bytes]) -> List[bytes]:
    """One threshold for the whole picture (Otsu's: the split that best separates two groups)."""
    data = b"".join(rows[::2])
    hist = [data.count(bytes((g,))) for g in range(256)]
    total = sum(hist)
    sum_all = sum(g * h for g, h in enumerate(hist))
    best, cut, w0, s0 = -1.0, 127, 0, 0
    for g in range(256):
        w0 += hist[g]
        if not w0 or w0 == total:
            continue
        s0 += g * hist[g]
        m0, m1 = s0 / w0, (sum_all - s0) / (total - w0)
        between = w0 * (total - w0) * (m0 - m1) ** 2
        if between > best:
            best, cut = between, g
    return [row.translate(DARK[cut]) for row in rows]


def _ratio_ok(runs, centre=3) -> bool:
    """1:1:centre:1:1 within half a module each."""
    total = sum(runs)
    if total < 5 + centre - 1:
        return False
    module = total / (4 + centre)
    slack = module / 2
    return (abs(module - runs[0]) < slack and abs(module - runs[1]) < slack
            and abs(centre * module - runs[2]) < centre * slack
            and abs(module - runs[3]) < slack and abs(module - runs[4]) < slack)


def _line_runs(get, start: int, limit: int, centre_dark=True, max_run=None):
    """
    The five runs through `start` along a line: get(i) is the pixel (1 dark) at i.
    Returns (runs, centre position) or None.
    """
    if not 0 <= start < limit or get(start) != (1 if centre_dark else 0):
        return None
    want = [1, 0, 1] if centre_dark else [0, 1, 0]
    back = [0, 0, 0]
    i, state = start, 0
    while i >= 0 and state < 3:
        if get(i) == want[state]:
            back[state] += 1
            i -= 1
            if max_run and back[state] > max_run:
                return None
        else:
            state += 1
    if state < 2 or (state == 2 and back[2] == 0):
        return None
    if state < 3 and i >= 0:
        return None
    fwd = [0, 0, 0]
    i, state = start + 1, 0
    while i < limit and state < 3:
        if get(i) == want[state]:
            fwd[state] += 1
            i += 1
            if max_run and fwd[state] > max_run:
                return None
        else:
            state += 1
    if fwd[2] == 0 and state < 3 and i >= limit:
        return None
    runs = [back[2], back[1], back[0] + fwd[0], fwd[1], fwd[2]]
    if min(runs) == 0:
        return None
    centre = i - fwd[2] - fwd[1] - runs[2] / 2.0
    return runs, centre


class _Spot:
    __slots__ = ("x", "y", "module", "hits")

    def __init__(self, x, y, module):
        self.x, self.y, self.module, self.hits = x, y, module, 1


def _finders(bits: List[bytes], width: int, height: int) -> List[_Spot]:
    found: List[_Spot] = []
    step = max(1, height // 240)
    for y in range(0, height, step):
        row = bits[y]
        runs = [(m.start(), m.end()) for m in _RUN.finditer(row)]
        for k in range(len(runs) - 4):
            if row[runs[k][0]] != 1:
                continue
            lens = [runs[k + j][1] - runs[k + j][0] for j in range(5)]
            if not _ratio_ok(lens):
                continue
            total = sum(lens)
            cx = int((runs[k + 2][0] + runs[k + 2][1]) / 2)
            got = _line_runs(lambda i: bits[i][cx], y, height, max_run=total)
            if not got or not _ratio_ok(got[0]):
                continue
            vtotal = sum(got[0])
            if 5 * abs(vtotal - total) >= 2 * total:
                continue
            cy = int(got[1])
            again = _line_runs(lambda i: bits[cy][i], cx, width, max_run=total)
            if not again or not _ratio_ok(again[0]):
                continue
            fx, fy = again[1], got[1]
            module = (sum(again[0]) + vtotal) / 14.0
            for s in found:
                if abs(s.x - fx) <= s.module * 2 and abs(s.y - fy) <= s.module * 2 \
                        and abs(s.module - module) <= max(1.0, s.module * 0.5):
                    h = s.hits
                    s.x, s.y = (s.x * h + fx) / (h + 1), (s.y * h + fy) / (h + 1)
                    s.module = (s.module * h + module) / (h + 1)
                    s.hits += 1
                    break
            else:
                found.append(_Spot(fx, fy, module))
    return found


def _dist(a, b) -> float:
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5


def _triples(spots: List[_Spot]):
    """Three finders that can be one code, best first: (top-left, top-right, bottom-left)."""
    pool = sorted(spots, key=lambda s: -s.hits)[:8]
    out = []
    n = len(pool)
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                trio = [pool[i], pool[j], pool[k]]
                mods = [s.module for s in trio]
                if max(mods) > 1.6 * min(mods):
                    continue
                sides = [(_dist(trio[1], trio[2]), 0), (_dist(trio[0], trio[2]), 1), (_dist(trio[0], trio[1]), 2)]
                sides.sort()
                corner = trio[sides[2][1]]
                a, b = [trio[s] for s in range(3) if trio[s] is not corner]
                la, lb = _dist(corner, a), _dist(corner, b)
                if not la or not lb or max(la, lb) > 1.8 * min(la, lb):
                    continue
                cos = ((a.x - corner.x) * (b.x - corner.x) + (a.y - corner.y) * (b.y - corner.y)) / (la * lb)
                if abs(cos) > 0.45:
                    continue
                cross = (a.x - corner.x) * (b.y - corner.y) - (a.y - corner.y) * (b.x - corner.x)
                if cross < 0:
                    a, b = b, a
                score = abs(cos) + abs(la - lb) / max(la, lb) - 0.05 * sum(s.hits for s in trio)
                out.append((score, corner, a, b))
    out.sort(key=lambda t: t[0])
    return [t[1:] for t in out]


def _solve(a: List[List[float]]) -> Optional[List[float]]:
    """Gaussian elimination for an n×(n+1) augmented matrix."""
    n = len(a)
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            return None
        a[col], a[piv] = a[piv], a[col]
        p = a[col][col]
        a[col] = [v / p for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                f = a[r][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col])]
    return [a[r][n] for r in range(n)]


def homography(src, dst):
    """The perspective map taking 4 points src → dst: returns f(u, v) -> (x, y)."""
    rows = []
    for (u, v), (x, y) in zip(src, dst):
        rows.append([u, v, 1, 0, 0, 0, -u * x, -v * x, x])
        rows.append([0, 0, 0, u, v, 1, -u * y, -v * y, y])
    h = _solve(rows)
    if h is None:
        return None

    def f(u, v):
        d = h[6] * u + h[7] * v + 1.0
        return (h[0] * u + h[1] * v + h[2]) / d, (h[3] * u + h[4] * v + h[5]) / d
    return f


def _pattern_misses(bits, width, height, cx, cy, ux, uy, scale) -> int:
    """How many of the 25 modules around (cx, cy) don't match an alignment pattern."""
    wrong = 0
    for i in range(-2, 3):
        for j in range(-2, 3):
            px = int(cx + scale * (i * ux[0] + j * uy[0]))
            py = int(cy + scale * (i * ux[1] + j * uy[1]))
            if not (0 <= px < width and 0 <= py < height):
                wrong += 1
                continue
            want = 0 if max(abs(i), abs(j)) == 1 else 1
            wrong += bits[py][px] != want
    return wrong


def _alignment(bits, width, height, ex, ey, module, ux, uy) -> Optional[tuple]:
    """
    The small square near (ex, ey): a dark centre module in a light ring in a dark ring.
    Candidates come from the rows (light-dark-light about a module each); each is then
    checked as a whole 5×5 pattern along the code's own axes (ux, uy: one module across
    and down), and the one that matches best — then nearest — wins.
    """
    reach = int(module * 8) + 2
    best = None
    seen = set()
    for y in range(max(0, int(ey) - reach), min(height, int(ey) + reach + 1)):
        row = bits[y]
        x0, x1 = max(0, int(ex) - reach), min(width, int(ex) + reach + 1)
        runs = [(m.start() + x0, m.end() + x0) for m in _RUN.finditer(row[x0:x1])]
        for k in range(1, len(runs) - 1):
            s, e = runs[k]
            if row[s] != 1:
                continue
            lens = [runs[k - 1][1] - runs[k - 1][0], e - s, runs[k + 1][1] - runs[k + 1][0]]
            if any(abs(L - module) > module * 0.7 for L in lens[1:2]) or \
                    any(L > module * 2.2 for L in lens):
                continue
            cx = (s + e) / 2.0
            col = int(cx)
            up = y
            while up > 0 and bits[up - 1][col] == 1 and y - up < module * 2:
                up -= 1
            down = y
            while down < height - 1 and bits[down + 1][col] == 1 and down - y < module * 2:
                down += 1
            cy = (up + down) / 2.0
            key = (int(cx), int(cy))
            if key in seen:
                continue
            seen.add(key)
            # seen at an angle the modules there are smaller or bigger than the flat fit says
            wrong = min(_pattern_misses(bits, width, height, cx, cy, ux, uy, k) for k in (1.0, 0.8, 1.25))
            if wrong > 3:
                continue
            d = (cx - ex) ** 2 + (cy - ey) ** 2
            score = (wrong, d)
            if best is None or score < best[0]:
                best = (score, cx, cy)
    return best[1:] if best else None


def _sample(bits, width, height, f, n) -> Optional[List[List[int]]]:
    grid = []
    for r in range(n):
        line = []
        for c in range(n):
            x, y = f(c + 0.5, r + 0.5)
            xi, yi = int(x), int(y)
            if not (0 <= xi < width and 0 <= yi < height):
                if -2 <= xi <= width + 1 and -2 <= yi <= height + 1:
                    xi, yi = min(max(xi, 0), width - 1), min(max(yi, 0), height - 1)
                else:
                    return None
            line.append(bits[yi][xi])
        grid.append(line)
    return grid


def _edge(bits, width, height, x, y, tx, ty) -> Optional[float]:
    """
    From a finder's centre toward (tx, ty): how far to the outside of its dark ring
    (3.5 modules). Measured along the line between finders, so rotation doesn't fool it.
    """
    dx, dy = tx - x, ty - y
    length = (dx * dx + dy * dy) ** 0.5
    if not length:
        return None
    dx, dy = dx / length, dy / length
    want, state, i = (1, 0, 1), 0, 0
    limit = length / 2
    while i < limit:
        xi, yi = int(x + dx * i), int(y + dy * i)
        if not (0 <= xi < width and 0 <= yi < height):
            return None
        if bits[yi][xi] != want[state]:
            state += 1
            if state == 3:
                return float(i)
        i += 1
    return None


def _module_size(bits, width, height, tl, tr, bl) -> float:
    """Module size along the lines between the finders (zxing's way), else the row runs."""
    found = []
    for a, b in ((tl, tr), (tr, tl), (tl, bl), (bl, tl)):
        for sign in (1, -1):
            tx, ty = a.x + sign * (b.x - a.x), a.y + sign * (b.y - a.y)
            d = _edge(bits, width, height, a.x, a.y, tx, ty)
            if d:
                found.append(d / 3.5)
    if len(found) >= 3:
        found.sort()
        return sum(found[1:-1]) / (len(found) - 2) if len(found) > 3 else sum(found) / len(found)
    return (tl.module + tr.module + bl.module) / 3.0


def _try_code(bits, width, height, tl, tr, bl) -> Optional[str]:
    module = _module_size(bits, width, height, tl, tr, bl)
    across = (_dist(tl, tr) + _dist(tl, bl)) / 2.0 / module + 7
    dim = int(round(across))
    dim += {0: 1, 1: 0, 2: -1, 3: -2}[dim % 4]
    tried = set()
    for n in (dim, dim + 4, dim - 4):
        if n < 21 or n > 177 or n in tried:
            continue
        tried.add(n)
        src3 = [(3.5, 3.5), (n - 3.5, 3.5), (3.5, n - 3.5)]
        dst3 = [(tl.x, tl.y), (tr.x, tr.y), (bl.x, bl.y)]
        # flat fit from three points: the fourth corner is where a parallelogram puts it
        corner = (tr.x + bl.x - tl.x, tr.y + bl.y - tl.y)
        flat = homography(src3 + [(n - 3.5, n - 3.5)], dst3 + [corner])
        fits = []
        if n > 21 and flat:
            ex, ey = flat(n - 6.5, n - 6.5)
            ax, ay = flat(n - 5.5, n - 6.5)
            bx, by = flat(n - 6.5, n - 5.5)
            found = _alignment(bits, width, height, ex, ey, module, (ax - ex, ay - ey), (bx - ex, by - ey))
            if found:
                fits.append(homography(src3 + [(n - 6.5, n - 6.5)], dst3 + [found]))
        fits.append(flat)
        for f in fits:
            if f is None:
                continue
            grid = _sample(bits, width, height, f, n)
            if grid is None:
                continue
            try:
                return decode_matrix(grid)
            except (ValueError, ZeroDivisionError):
                continue
    return None


def _decode_bits(bits, width, height) -> Optional[str]:
    spots = _finders(bits, width, height)
    for tl, tr, bl in _triples(spots)[:6]:
        text = _try_code(bits, width, height, tl, tr, bl)
        if text is not None:
            return text
    return None


def decode_gray(pixels: bytes, width: int, height: int, stride: Optional[int] = None,
                thorough: bool = False) -> Optional[str]:
    """
    The text of a QR code in an 8-bit grey picture, or None.
    thorough: also a single threshold and light-on-dark codes (a photo; a camera frame
    tries the quick way and the next frame comes soon anyway).
    """
    rows = _rows_of(pixels, width, height, stride or width)
    ways = [lambda: _local_threshold(rows, width, height)]
    if thorough:
        ways.append(lambda: _global_threshold(rows))
    for way in ways:
        bits = way()
        text = _decode_bits(bits, width, height)
        if text is None and thorough:
            text = _decode_bits([r.translate(_FLIP) for r in bits], width, height)
        if text is not None:
            return text
    return None
