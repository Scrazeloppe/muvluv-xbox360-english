#!/usr/bin/env python3
"""English glyphs for the save/load slot fonts, drawn the way the originals were.

The slot text (x360_xex.SLOT_TEXT: "Save Date", "Play Time", "0h 2m 52s", ...)
is drawn with two small bitmap fonts that hold only the 74 characters the
Japanese text needed (No Data, digits, some punctuation, the kana and kanji);
missing characters are simply not drawn ("Save Date" came out as "a Dat").
    pink (Extra)      HG創英角ﾎﾟｯﾌﾟ体   GDI height 18   muvluv13.rio 0x1E2B35E
    blue (Unlimited)  HG創英角ｺﾞｼｯｸUB   GDI height 19   muvluv13.rio 0x1E94E7C
The originals are Windows GDI GetGlyphOutline(GGO_GRAY4_BITMAP) output of those
fonts: with the font installed, GDI reproduces the stored metrics (all half-width
ones) and about 95% of the stored pixel values (the rest is rasterizer drift
between Windows versions). So every missing printable ASCII character is drawn
with the same call; the font's own 74 glyphs are left untouched. Needs the two
fonts installed (HGSoeiKakupoptai, HGSoeiKakugothicUB) and Windows.

Font object (serialized CFontAttr, "S5RF"): ... u32 count at pool-12,
"pool", u32 pool size, u32 ~pool size, then glyph records (each padded so that
6 + size is a multiple of 4; the list is not sorted):
    u32 code, u16 size, u8 code & 0xFF, u8 width, u8 height, u8 x offset,
    u8 top (baseline to bitmap top), u8 advance, 00 01, pixel data
Pixel data, row by row: a byte with top bits
    00  n > 0: n transparent pixels;  00 itself: the rest of the row is empty
    01  a run of value v = (b >> 2) & 15; the run length is b & 3, or the next
        byte when b & 3 == 0
    11  the same, and the row ends after it
v is the GDI grey level (1..15 sixteenths of coverage) with full coverage (16)
stored as 0; no pixel = level 0. (Decoding every glyph of the 15,581 in the
game's .rfr font this way uses each record exactly.)
"""
from __future__ import annotations
import repo  # noqa: F401

import ctypes
import struct
from ctypes import wintypes as W

VOL = "muvluv13.rio"
FONTS = {          # object offset: (GDI face, GDI height, object size)
    0x1E2B35E: ("HG創英角ﾎﾟｯﾌﾟ体", -18, 8172),
    0x1E94E7C: ("HG創英角ｺﾞｼｯｸUB", -19, 8028),
}
GGO_GRAY4_BITMAP = 5          # 17 levels, 0..16
SHIFTJIS_CHARSET = 128


def decode(d: bytes, w: int, h: int):
    rows, i = [], 0
    for y in range(h):
        row = []
        while True:
            b = d[i]
            i += 1
            op = b >> 6
            if op == 0:
                if b == 0:
                    break
                row += [None] * b
                continue
            if op == 2:
                raise ValueError(f"opcode 2 ({b:02x}) in row {y}")
            n = b & 3
            if n == 0:
                n = d[i]
                i += 1
            row += [(b >> 2) & 15] * n
            if op == 3:
                break
        if len(row) > w:
            raise ValueError(f"row {y} is {len(row)} pixels, glyph is {w}")
        rows.append(row + [None] * (w - len(row)))
    return rows, i


def encode(rows) -> bytes:
    out = bytearray()
    for row in rows:
        last = max((x for x, v in enumerate(row) if v is not None), default=-1)
        if last < 0:
            out.append(0)
            continue
        x = 0
        while x <= last:
            if row[x] is None:
                n = 0
                while row[x + n] is None:
                    n += 1
                x += n
                while n:
                    k = min(n, 63)
                    out.append(k)
                    n -= k
                continue
            v = row[x]
            n = 1
            while x + n <= last and row[x + n] == v and n < 255:
                n += 1
            op = 0xC0 if x + n > last else 0x40
            if n <= 3:
                out.append(op | v << 2 | n)
            else:
                out += bytes([op | v << 2, n])
            x += n
    return bytes(out)


# ---------------------------------------------------------------- Windows GDI

class _LOGFONTW(ctypes.Structure):
    _fields_ = [("lfHeight", W.LONG), ("lfWidth", W.LONG), ("lfEscapement", W.LONG), ("lfOrientation", W.LONG),
                ("lfWeight", W.LONG), ("lfItalic", W.BYTE), ("lfUnderline", W.BYTE), ("lfStrikeOut", W.BYTE),
                ("lfCharSet", W.BYTE), ("lfOutPrecision", W.BYTE), ("lfClipPrecision", W.BYTE),
                ("lfQuality", W.BYTE), ("lfPitchAndFamily", W.BYTE), ("lfFaceName", W.WCHAR * 32)]


class _GLYPHMETRICS(ctypes.Structure):
    _fields_ = [("w", W.UINT), ("h", W.UINT), ("x", W.LONG), ("y", W.LONG), ("adv", W.SHORT), ("advy", W.SHORT)]


class _FIXED(ctypes.Structure):
    _fields_ = [("fract", W.WORD), ("value", W.SHORT)]


class _MAT2(ctypes.Structure):
    _fields_ = [("m11", _FIXED), ("m12", _FIXED), ("m21", _FIXED), ("m22", _FIXED)]


class GdiFont:
    def __init__(self, face: str, height: int):
        gdi = ctypes.WinDLL("gdi32")
        gdi.CreateFontIndirectW.restype = W.HFONT
        gdi.CreateFontIndirectW.argtypes = [ctypes.POINTER(_LOGFONTW)]
        gdi.CreateCompatibleDC.restype = W.HDC
        gdi.CreateCompatibleDC.argtypes = [W.HDC]
        gdi.SelectObject.restype = W.HGDIOBJ
        gdi.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
        gdi.GetGlyphOutlineA.restype = W.DWORD
        gdi.GetGlyphOutlineA.argtypes = [W.HDC, W.UINT, W.UINT, ctypes.POINTER(_GLYPHMETRICS), W.DWORD,
                                         ctypes.c_void_p, ctypes.POINTER(_MAT2)]
        gdi.GetTextFaceW.argtypes = [W.HDC, ctypes.c_int, W.LPWSTR]
        self.gdi = gdi
        lf = _LOGFONTW()
        lf.lfHeight = height
        lf.lfWeight = 400
        lf.lfCharSet = SHIFTJIS_CHARSET
        lf.lfFaceName = face
        self.dc = gdi.CreateCompatibleDC(None)
        gdi.SelectObject(self.dc, gdi.CreateFontIndirectW(ctypes.byref(lf)))
        buf = ctypes.create_unicode_buffer(64)
        gdi.GetTextFaceW(self.dc, 64, buf)
        if buf.value not in (face, "HGSoeiKakupoptai", "HGSoeiKakugothicUB"):
            raise RuntimeError(f"font {face} is not installed (Windows picked {buf.value}); "
                               "install HGSoeiKakupoptai and HGSoeiKakugothicUB")

    def glyph(self, code: int):
        """(stored-value rows, w, h, x, top, advance) for a cp932 code."""
        gm = _GLYPHMETRICS()
        mat = _MAT2(_FIXED(0, 1), _FIXED(0, 0), _FIXED(0, 0), _FIXED(0, 1))
        n = self.gdi.GetGlyphOutlineA(self.dc, code, GGO_GRAY4_BITMAP, ctypes.byref(gm), 0, None, ctypes.byref(mat))
        if n in (0, 0xFFFFFFFF):
            raise ValueError(f"no bitmap for {code:#x}")
        buf = (ctypes.c_ubyte * n)()
        self.gdi.GetGlyphOutlineA(self.dc, code, GGO_GRAY4_BITMAP, ctypes.byref(gm), n, buf, ctypes.byref(mat))
        pitch = (gm.w + 3) & ~3
        rows = [[None if buf[y * pitch + x] == 0 else buf[y * pitch + x] % 16 for x in range(gm.w)]
                for y in range(gm.h)]
        return rows, gm.w, gm.h, gm.x, gm.y, gm.adv


# ---------------------------------------------------------------- font objects

def glyph_record(code: int, rows, w: int, h: int, xo: int, top: int, advance: int) -> bytes:
    data = bytes([code & 0xFF, w, h, xo, top, advance, 0, 1]) + encode(rows)
    data += bytes((-(6 + len(data))) % 4)
    return struct.pack("<IH", code, len(data)) + data


def table(obj: bytes):
    """(pool position, {code: record bytes} in file order) of a font object."""
    p = obj.find(b"pool")
    q, recs = p + 12, {}
    while q < len(obj):
        code, n = struct.unpack_from("<IH", obj, q)
        recs[code] = obj[q:q + 6 + n]
        q += 6 + n
    if q != len(obj):
        raise ValueError("glyph table does not end at the object end")
    return p, recs


def check_against_game(font: GdiFont, recs: dict) -> float:
    """Share of the font's own half-width glyphs GDI reproduces in metrics."""
    same = n = 0
    for code, r in recs.items():
        if code >= 0x80:
            continue
        n += 1
        try:
            _, w, h, x, y, a = font.glyph(code)
        except ValueError:
            continue
        same += (w, h, x, y, a) == (r[7], r[8], r[9], r[10], r[11])
    return same / max(n, 1)


def render_missing(obj: bytes, font: GdiFont, chars: str) -> dict:
    """{code: record} for every character of chars the font lacks, drawn with GDI."""
    _, recs = table(obj)
    if check_against_game(font, recs) < 0.9:
        raise AssertionError("GDI does not reproduce the game's glyph metrics (wrong font or size?)")
    out = {}
    for ch in chars:
        if ord(ch) in recs:
            continue
        rows, w, h, x, top, adv = font.glyph(ord(ch))
        if not (0 <= x < 256 and 0 <= top < 256 and 0 < adv < 256):
            continue                      # e.g. "_" (below the baseline): not storable, unused
        rec = glyph_record(ord(ch), rows, w, h, x, top, adv)
        if decode(rec[14:], w, h)[0] != rows:
            raise AssertionError(f"glyph {ch!r} does not decode to what was encoded")
        out[ord(ch)] = rec
    return out


def extend(obj: bytes, new: dict) -> bytes:
    """The font object with the new records appended; its own glyphs stay as they are."""
    p, recs = table(obj)
    added = b"".join(rec for code, rec in sorted(new.items()) if code not in recs)
    n_new = sum(1 for code in new if code not in recs)
    pool = b"".join(recs.values()) + added
    head = bytearray(obj[:p + 12])
    struct.pack_into("<I", head, p - 12, struct.unpack_from("<I", head, p - 12)[0] + n_new)
    struct.pack_into("<Ii", head, p + 4, len(pool), ~len(pool))
    return bytes(head) + pool


ASCII = "".join(chr(c) for c in range(0x21, 0x7F))

# Shipped glyphs: rendering needs Windows and the fonts (the HG fonts come with
# Japanese Office; Arial with Windows). When they are present the glyphs are
# rendered and saved here; when not, the saved ones are used, so the build
# never depends on the fonts being installed. Small: only the added glyphs.
GLYPH_CACHE = repo.DATA / "x360_glyphs.json"


def glyph_set(key: str, render) -> dict:
    """{code: record}: rendered by render() when the fonts are available (and
    saved under key), otherwise the saved copy."""
    import json
    cache = json.loads(GLYPH_CACHE.read_text(encoding="utf-8")) if GLYPH_CACHE.exists() else {}
    try:
        glyphs = render()
    except (OSError, RuntimeError, AttributeError) as e:    # no Windows / font not installed
        if key not in cache:
            raise RuntimeError(f"{key}: fonts not available ({e}) and no saved glyphs in {GLYPH_CACHE}") from e
        print(f"{key}: fonts not installed, using the shipped glyphs", flush=True)
        return {int(c): bytes.fromhex(h) for c, h in cache[key].items()}
    saved = {str(c): r.hex() for c, r in glyphs.items()}
    if cache.get(key) != saved:
        cache[key] = saved
        GLYPH_CACHE.write_text(json.dumps(cache, indent=0, sort_keys=True), encoding="utf-8")
    return glyphs


def slot_font_edits(game) -> list:
    """Patcher edits (same shape as the image edits) for both slot fonts."""
    import types
    out = []
    with open(game / VOL, "rb") as f:
        for off, (face, height, ext) in FONTS.items():
            f.seek(off)
            obj = f.read(ext)
            if b"S5RF" not in obj[:0x80]:
                raise ValueError(f"slot font not found at 0x{off:X}")
            glyphs = glyph_set(f"slot font {off:X}", lambda: render_missing(obj, GdiFont(face, height), ASCII))
            new = extend(obj, glyphs)
            out.append(types.SimpleNamespace(file=f"slot font 0x{off:X}", vol=VOL, img_off=off, obj_off=off,
                                             old_extent=ext, new_object=new, copied=True))
    return out
