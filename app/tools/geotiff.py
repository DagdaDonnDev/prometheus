"""
Read the plain GeoTIFFs the map bootstrap downloads, with no GDAL or Pillow.

Covers what WorldClim and similar grids use: one band, strips or tiles,
no compression / LZW / Deflate, horizontal predictor, 8/16/32-bit integers
or 32/64-bit floats, either byte order. Returns a numpy array plus where
the grid sits (top-left corner and cell size in degrees) and its nodata.

    grid = read("wc2.1_10m_tmin_07.tif")
    grid.data[row, col], grid.west, grid.north, grid.cell, grid.nodata
"""

import struct
import zlib
from dataclasses import dataclass
from typing import Optional

import numpy as np

_TYPES = {1: "B", 2: "s", 3: "H", 4: "I", 5: "II", 6: "b", 7: "B", 8: "h", 9: "i",
          11: "f", 12: "d", 16: "Q"}
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 11: 4, 12: 8, 16: 8}


@dataclass
class Grid:
    data: np.ndarray          # rows × columns, north at row 0
    west: float               # longitude of the left edge
    north: float              # latitude of the top edge
    cell: float               # degrees per cell (square cells)
    nodata: Optional[float]


def _tags(raw: bytes, bo: str) -> dict:
    """Step 1: the first directory's tags, as tuples (strings stay strings)."""
    offset = struct.unpack(bo + "I", raw[4:8])[0]
    count = struct.unpack(bo + "H", raw[offset:offset + 2])[0]
    tags = {}
    for i in range(count):
        entry = raw[offset + 2 + 12 * i: offset + 14 + 12 * i]
        tag, kind, n = struct.unpack(bo + "HHI", entry[:8])
        size = _SIZES.get(kind, 1) * n
        data = entry[8:8 + size] if size <= 4 else raw[struct.unpack(bo + "I", entry[8:12])[0]:][:size]
        if kind == 2:
            tags[tag] = data.rstrip(b"\0").decode("latin-1")
        elif kind in _TYPES:
            fmt = _TYPES[kind]
            tags[tag] = struct.unpack(bo + fmt * n, data[:size]) if kind != 5 else \
                struct.unpack(bo + "I" * (2 * n), data[:size])
    return tags


def lzw_decode(data: bytes) -> bytes:
    """Step 2: TIFF's LZW (most significant bit first, codes widen one code early)."""
    out = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    width, bits, nbits, prev = 9, 0, 0, None
    pos, end = 0, len(data)
    while True:
        while nbits < width:
            if pos >= end:
                return bytes(out)
            bits = (bits << 8) | data[pos]
            pos += 1
            nbits += 8
        nbits -= width
        code = (bits >> nbits) & ((1 << width) - 1)
        bits &= (1 << nbits) - 1
        if code == 257:                       # end of information
            return bytes(out)
        if code == 256:                       # clear: start the table again
            del table[258:]
            width, prev = 9, None
            continue
        if prev is None:
            entry = table[code]
        elif code < len(table):
            entry = table[code]
            table.append(prev + entry[:1])
        else:                                 # the code being made right now
            entry = prev + prev[:1]
            table.append(entry)
        out += entry
        prev = entry
        if len(table) + 1 >= (1 << width) and width < 12:
            width += 1


def read(path) -> Grid:
    """Step 3: the whole band, decompressed piece by piece."""
    raw = open(path, "rb").read()
    bo = "<" if raw[:2] == b"II" else ">"
    if struct.unpack(bo + "H", raw[2:4])[0] != 42:
        raise ValueError("not a classic TIFF (BigTIFF isn't handled)")
    t = _tags(raw, bo)
    width, height = t[256][0], t[257][0]
    bits = t.get(258, (1,))[0]
    compression = t.get(259, (1,))[0]
    predictor = t.get(317, (1,))[0]
    sample = t.get(339, (1,))[0]                      # 1 unsigned, 2 signed, 3 float
    if t.get(277, (1,))[0] != 1:
        raise ValueError("only one band is handled")
    kind = {3: "f", 2: "i", 1: "u"}[sample] + str(bits // 8)
    dtype = np.dtype(kind).newbyteorder(bo)

    # Pieces: strips (full width) or tiles
    if 324 in t:
        pw, ph = t[322][0], t[323][0]
        offsets, counts = t[324], t[325]
    else:
        pw, ph = width, t.get(278, (height,))[0]
        offsets, counts = t[273], t[279]
    across = -(-width // pw)
    out = np.empty((-(-height // ph) * ph, across * pw), dtype=dtype)
    for i, (off, n) in enumerate(zip(offsets, counts)):
        piece = raw[off:off + n]
        if compression == 5:
            piece = lzw_decode(piece)
        elif compression in (8, 32946):
            piece = zlib.decompress(piece)
        elif compression != 1:
            raise ValueError(f"compression {compression} isn't handled")
        rows = len(piece) // (pw * dtype.itemsize)
        block = np.frombuffer(piece[:rows * pw * dtype.itemsize], dtype=dtype).reshape(rows, pw)
        if predictor == 2:                            # each value stored as the step from its left neighbour
            block = np.cumsum(block, axis=1, dtype=dtype)
        elif predictor == 3:
            raise ValueError("floating-point predictor isn't handled")
        r, c = divmod(i, across)
        out[r * ph: r * ph + rows, c * pw: (c + 1) * pw] = block
    data = out[:height, :width].astype(dtype.newbyteorder("="))

    # Where it sits: ModelPixelScale + ModelTiepoint (pixel corner → lon/lat)
    scale = t.get(33550, (360 / width, 180 / height, 0))
    tie = t.get(33922, (0, 0, 0, -180.0, 90.0, 0))
    nodata = None
    if 42113 in t:
        try:
            nodata = float(t[42113].strip())
        except ValueError:
            pass
    return Grid(data, tie[3] - tie[0] * scale[0], tie[4] + tie[1] * scale[1], scale[0], nodata)
