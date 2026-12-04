#!/usr/bin/env python3
"""Steam's English dialogue font in the 360 dialogue font file.

Steam does not ship a font: its English text is drawn from Windows' Arial with
the setting strStandardFont_ANSI = "Arial%#26%$-B%$-A" (Arial, 26 px, bold,
antialiased), which the PC engine renders with GDI into the same glyph format
the 360's DFG_HEISEIGOTHICW7%#27%$-A.rfr uses (x360_slotfont documents it;
GDI GGO_GRAY4 grey levels 1..15, full coverage stored as 0). This does the
same rendering offline and puts it into the 360 font:
    * every single-byte Latin glyph (0x21 '!' .. 0x7E '~') becomes Arial Bold
    * the Shift-JIS curly quotes (0x8165 ‘ 0x8166 ’ 0x8167 “ 0x8168 ”) become
      Arial's curly quotes at Arial's own (half) width (unused for now: the
      script keeps Steam's straight quotes, which Arial draws upright)
Japanese glyphs (kana, kanji, full-width punctuation, 「」) stay as they are.
The file keeps its name (the executable loads it by name) and its record order
(sorted by code).
"""
from __future__ import annotations
import repo  # noqa: F401

import ctypes
import struct
from ctypes import wintypes as W

import x360_rfr as RFR
import x360_slotfont as SF

FACE = "Arial"
HEIGHT = -26          # 26 px em, as Steam's "%#26" (its lowercase matches Steam's in game)
WEIGHT = 700          # "-B"
LATIN = range(0x21, 0x7F)
CURLY = {0x8165: "‘", 0x8166: "’", 0x8167: "“", 0x8168: "”"}
EXTRA = 1                 # px added to Arial's advance: a very light extra spacing
NAME_CLOSE = 0x817A       # 】 closing the speaker name (x360_rfr trims its cell to bracket + 2 px)
NAME_GAP = 4              # px more after 】, so 「 sits a little apart from the name like Steam


class ArialGdi:
    def __init__(self, face: str = FACE, height: int = HEIGHT, weight: int = WEIGHT):
        gdi = ctypes.WinDLL("gdi32")
        gdi.CreateFontIndirectW.restype = W.HFONT
        gdi.CreateFontIndirectW.argtypes = [ctypes.POINTER(SF._LOGFONTW)]
        gdi.CreateCompatibleDC.restype = W.HDC
        gdi.CreateCompatibleDC.argtypes = [W.HDC]
        gdi.SelectObject.restype = W.HGDIOBJ
        gdi.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
        gdi.GetGlyphOutlineW.restype = W.DWORD
        gdi.GetGlyphOutlineW.argtypes = [W.HDC, W.UINT, W.UINT, ctypes.POINTER(SF._GLYPHMETRICS), W.DWORD,
                                         ctypes.c_void_p, ctypes.POINTER(SF._MAT2)]
        gdi.GetTextFaceW.argtypes = [W.HDC, ctypes.c_int, W.LPWSTR]
        self.gdi = gdi
        lf = SF._LOGFONTW()
        lf.lfHeight = height
        lf.lfWeight = weight
        lf.lfCharSet = 0             # ANSI_CHARSET
        lf.lfFaceName = face
        self.dc = gdi.CreateCompatibleDC(None)
        gdi.SelectObject(self.dc, gdi.CreateFontIndirectW(ctypes.byref(lf)))
        buf = ctypes.create_unicode_buffer(64)
        gdi.GetTextFaceW(self.dc, 64, buf)
        if buf.value != face:
            raise RuntimeError(f"{face} is not available (Windows picked {buf.value})")

    def glyph(self, ch: str):
        gm = SF._GLYPHMETRICS()
        mat = SF._MAT2(SF._FIXED(0, 1), SF._FIXED(0, 0), SF._FIXED(0, 0), SF._FIXED(0, 1))
        n = self.gdi.GetGlyphOutlineW(self.dc, ord(ch), SF.GGO_GRAY4_BITMAP, ctypes.byref(gm), 0, None,
                                      ctypes.byref(mat))
        if n in (0, 0xFFFFFFFF):
            raise ValueError(f"no bitmap for {ch!r}")
        buf = (ctypes.c_ubyte * n)()
        self.gdi.GetGlyphOutlineW(self.dc, ord(ch), SF.GGO_GRAY4_BITMAP, ctypes.byref(gm), n, buf,
                                  ctypes.byref(mat))
        pitch = (gm.w + 3) & ~3
        rows = [[None if buf[y * pitch + x] == 0 else buf[y * pitch + x] % 16 for x in range(gm.w)]
                for y in range(gm.h)]
        return rows, gm.w, gm.h, gm.x, gm.y, gm.adv


def new_glyphs() -> dict:
    """{cp932 code: record bytes} for every glyph this replaces."""
    font = ArialGdi()
    out = {}
    for code, ch in [(c, chr(c)) for c in LATIN] + list(CURLY.items()):
        rows, w, h, x, top, adv = font.glyph(ch)
        # x offset and top are signed bytes (the game's own "_" has top 255 = -1);
        # Arial's y / j overhang (x = -1) and "_" (top = -2) fit that way
        if not (-128 <= x < 128 and -128 <= top < 128 and 0 < adv < 256):
            raise ValueError(f"{ch!r}: metrics x={x} top={top} adv={adv} do not fit a record")
        # Spacing: Arial's own advance plus EXTRA px. (The 360 layout loop at
        # 0x823C8B20 does pen += trunc(advance * 0.862069). Tried and rejected by
        # eye: dividing by that factor (far too wide), Steam's full 2 px gap, and
        # exact rounded steps; the plain advance with a hair more room looked best.)
        adv += EXTRA
        rec = SF.glyph_record(code, rows, w, h, x & 0xFF, top & 0xFF, adv)
        if SF.decode(rec[14:], w, h)[0] != rows:
            raise AssertionError(f"{ch!r} does not decode to what was encoded")
        out[code] = rec
    return out


def _widen(rec: bytes, px: int) -> bytes:
    """The record with its advance (byte 6 + 5) widened by px; pixels unchanged."""
    out = bytearray(rec)
    out[6 + 5] = min(255, out[6 + 5] + px)
    return bytes(out)


def apply(f: bytes) -> bytes:
    """The .rfr with the Latin and curly-quote glyphs replaced (records stay sorted)."""
    p = RFR.pool_start(f)
    start = p + 12
    recs, q = [], start
    while q + 6 <= len(f):
        code, n = struct.unpack_from("<IH", f, q)
        recs.append((code, f[q:q + 6 + n]))
        q += 6 + n
    if q != len(f):
        raise ValueError("glyph table does not end at the end of the file")
    new = SF.glyph_set("dialogue Arial", new_glyphs)   # rendered, or the shipped copy
    missing = set(new) - {c for c, _ in recs}
    if missing:
        raise ValueError(f"font has no record for {sorted(hex(c) for c in missing)}")
    new[NAME_CLOSE] = _widen(dict(recs)[NAME_CLOSE], NAME_GAP)
    pool = b"".join(new.get(code, rec) for code, rec in recs)
    head = bytearray(f[:start])
    struct.pack_into("<Ii", head, p + 4, len(pool), ~len(pool))
    return bytes(head) + pool
