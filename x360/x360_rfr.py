#!/usr/bin/env python3
"""Read the Xbox 360 rUGP bitmap font (*.rfr, a serialized CFontAttr).

Layout found so far:
    CFontAttr header ... "S5RF" block ... "pool" u32 pool_size u32 ?
    then glyph records until the end of the file:
        u32 code        cp932 code (0x21 '!' ... 0x8140 ...)
        u16 size        bytes that follow (metrics + pixel data)
        u8  code_low    low byte of code (repeated)
        u8  width       bitmap width  (px)
        u8  height      bitmap height (px)
        u8  x_offset    left bearing  (px)
        u8  y_top       distance from baseline to bitmap top (px)
        u8  advance     horizontal advance (px)
        u8  00, u8 01   (unknown)
        ... compressed pixel data

    python x360_rfr.py FONT.rfr        (prints a summary and the ASCII metrics)
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import struct
import sys
from dataclasses import dataclass


@dataclass
class Glyph:
    code: int
    pos: int          # record start (the u32 code)
    size: int
    width: int
    height: int
    x_offset: int
    y_top: int
    advance: int
    extra: bytes      # the two bytes after advance
    data_pos: int     # start of pixel data
    end: int          # start of the next record

    @property
    def advance_pos(self) -> int:
        return self.pos + 6 + 5


def pool_start(f: bytes) -> int:
    p = f.find(b"pool")
    if p < 0:
        raise ValueError("no pool tag")
    return p


def glyphs(f: bytes) -> list[Glyph]:
    p = pool_start(f) + 12          # "pool", u32 size, u32 ?
    out = []
    while p + 14 <= len(f):
        code, size = struct.unpack_from("<IH", f, p)
        h = f[p + 6:p + 14]
        if h[0] != code & 0xFF:
            raise ValueError(f"record at 0x{p:X} (code 0x{code:X}): code byte mismatch {h.hex(' ')}")
        end = p + 6 + size
        out.append(Glyph(code, p, size, h[1], h[2], h[3], h[4], h[5], h[6:8], p + 14, end))
        p = end
    return out


# Engine facts (fitted on Xenia screenshots, see x360_wrap.py): the engine
# advances by each glyph's `advance`; the space (0x20) has no glyph and is
# drawn about SPACE_PX wide. The retail Latin glyphs have zero side bearings
# (advance == bitmap width), so letters touch.
SPACE_PX = 12.5
LATIN = range(0x21, 0x7F)


QUOTES = (0x22, 0x27, 0x60)   # drawn 3 px above cap height: they touched the line above
CAP_TOP = 21                  # y_top of the capitals (H)
BRACKETS = (0x8175, 0x8176, 0x8179, 0x817A)   # 「 」 【 】 around speaker names and speech


def add_side_bearings(f: bytes, left: int = 1, right: int = 2) -> bytes:
    """Give every single-byte Latin glyph `left`/`right` px of breathing room by
    moving its bitmap right (x_offset) and widening its advance (the bitmaps
    include the dark outline, so 1 px each side still let outlines touch), and
    lower the quote marks to cap height. Metrics only: pixel data and file size
    are unchanged."""
    out = bytearray(f)
    n = 0
    for g in glyphs(f):
        if g.code in LATIN:
            out[g.pos + 6 + 3] = min(255, g.x_offset + left)
            out[g.pos + 6 + 5] = min(255, g.x_offset + left + g.width + right)
            if g.code in QUOTES and g.y_top > CAP_TOP:
                out[g.pos + 6 + 4] = CAP_TOP
            n += 1
        elif g.code in BRACKETS:
            # full-width brackets sit in a half-empty cell (17 px blank on the
            # inner side): tighten them to the glyph itself, like Latin
            out[g.pos + 6 + 3] = left
            out[g.pos + 6 + 5] = min(255, left + g.width + right)
    if n != len(LATIN):
        raise ValueError(f"expected {len(LATIN)} Latin glyphs, patched {n}")
    return bytes(out)


def advances(f: bytes) -> dict[int, int]:
    return {g.code: g.advance for g in glyphs(f)}


def main() -> int:
    f = open(sys.argv[1], "rb").read()
    gs = glyphs(f)
    print(f"{len(gs)} glyphs; last record ends at 0x{gs[-1].end:X} of 0x{len(f):X}")
    single = [g for g in gs if g.code < 0x100]
    print(f"single-byte glyphs: {len(single)}; double-byte: {len(gs) - len(single)}")
    from collections import Counter
    print("double-byte advances:", Counter(g.advance for g in gs if g.code >= 0x100).most_common(4))
    print("single-byte advances:", Counter(g.advance for g in single).most_common(8))
    print("extra bytes:", Counter(g.extra.hex() for g in gs).most_common(4))
    print("code  ch  w  h  x  top adv")
    for g in single:
        ch = chr(g.code) if 0x20 <= g.code < 0x7F else "?"
        print(f"{g.code:4X}  {ch}  {g.width:2d} {g.height:2d} {g.x_offset:2d} {g.y_top:3d} {g.advance:3d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
