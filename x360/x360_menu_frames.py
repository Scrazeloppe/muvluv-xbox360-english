#!/usr/bin/env python3
"""Relabel the Muv-Luv 360 menu screens (options etc.) in English.

Helpers used by x360_menu_art.py for screens whose Japanese is baked into a
full-screen frame plus highlight overlays drawn on top of it:

  relabel_pill  - a rounded label: the lettering is replaced by the pill's own
                  row colours, then white text with the original's shadow colour
                  is drawn, centred in the pill (frames and overlays alike).
  relabel_rows  - a row of "[square] word" options: squares are kept, words are
                  removed (transparent overlays) or inpainted (frames), and the
                  English starts at the same distance after each square, in the
                  colours sampled from the Japanese.
  relabel_text  - free text on a picture (headings, button prompts): inpainted,
                  then redrawn in the sampled colours.

Inpainting is a simple diffusion fill (numpy), fine for the soft pink panels.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import statistics

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

BLACK = r"C:\Windows\Fonts\seguibl.ttf"
BOLD = r"C:\Windows\Fonts\segoeuib.ttf"
SS = 8          # supersampling: glyphs, outlines and shadows are drawn at 8x and downsampled


# ------------------------------------------------------------------ basics
def font_for_cap(path: str, cap: float) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(path, 100)
    t, b = f.getbbox("H")[1], f.getbbox("H")[3]
    return ImageFont.truetype(path, max(6, round(cap * 100 / (b - t) * SS)))


def text_masks(text: str, path: str, cap: float, size, anchor, align: str = "center",
               max_width: float | None = None, strokes: tuple = ()) -> list:
    """[fill mask, stroke masks...], anti-aliased from SS x; anchor = (x, y): text
    centre (or left edge) and cap centre; strokes in output pixels."""
    while True:
        f = font_for_cap(path, cap)
        l, _, r, _ = f.getbbox(text)
        ct, cb = f.getbbox("H")[1], f.getbbox("H")[3]
        if max_width is None or (r - l) / SS <= max_width or cap <= 7:
            break
        cap -= 0.5
    W, H = size
    x = anchor[0] * SS - ((l + r) / 2 if align == "center" else l)
    y = anchor[1] * SS - (ct + cb) / 2
    out = []
    for st in (0,) + tuple(strokes):
        big = Image.new("L", (W * SS, H * SS), 0)
        ImageDraw.Draw(big).text((x, y), text, font=f, fill=255,
                                 stroke_width=round(st * SS), stroke_fill=255)
        out.append(big.resize((W, H), Image.LANCZOS))
    return out


def text_mask(text, path, cap, size, anchor, align="center", max_width=None):
    return text_masks(text, path, cap, size, anchor, align, max_width)[0]


def composite_colour(im: Image.Image, mask: Image.Image, rgb, alpha: float = 1.0) -> None:
    """Paint rgb (a colour, or a callable y -> colour: vertical gradient) through
    mask (0..255) onto im (RGBA), in place."""
    if callable(rgb):
        layer = Image.new("RGBA", im.size)
        d = ImageDraw.Draw(layer)
        bb = mask.getbbox() or (0, 0, 1, 1)
        for yy in range(bb[1], bb[3]):
            d.line([(0, yy), (im.size[0], yy)], fill=tuple(rgb(yy)) + (255,))
    else:
        layer = Image.new("RGBA", im.size, tuple(rgb) + (255,))
    m = mask if alpha >= 1 else mask.point(lambda v: round(v * alpha))
    layer.putalpha(m)
    if im.mode == "RGBA":
        im.alpha_composite(layer)
    else:
        im.paste(layer, (0, 0), m)


def draw_text(im: Image.Image, text: str, font: str, cap: float, anchor, *, align: str = "center",
              max_width=None, fill=(254, 254, 254), edge=None, edge_px: float = 0,
              shadow=None, shadow_off=(1.5, 1.5), glow=None) -> None:
    """Text with optional outline, drop shadow and glow ((rgb, radius, alpha)),
    all from supersampled glyph strokes."""
    strokes = (edge_px,) if edge is not None and edge_px else ()
    extra = (edge_px + 1.5,) if glow else ()
    masks = text_masks(text, font, cap, im.size, anchor, align, max_width, strokes + extra)
    fm = masks[0]
    em = masks[1] if strokes else None
    if glow is not None:
        rgb, radius, alpha = glow
        composite_colour(im, masks[-1].filter(ImageFilter.GaussianBlur(radius)), rgb, alpha)
    if shadow is not None:
        base = em if em is not None else fm
        sm = ImageChops.offset(base, round(shadow_off[0]), round(shadow_off[1]))
        composite_colour(im, sm.filter(ImageFilter.GaussianBlur(0.6)), shadow)
    if em is not None:
        composite_colour(im, em, edge)
    composite_colour(im, fm, fill)


def inpaint(im: Image.Image, mask: Image.Image, iters: int = 400) -> None:
    """Diffusion fill of the masked pixels (RGB), in place."""
    a = np.asarray(im.convert("RGBA")).astype(np.float32)
    m = np.asarray(mask) > 0
    if not m.any():
        return
    ys, xs = np.nonzero(m)
    y0, y1, x0, x1 = max(0, ys.min() - 2), ys.max() + 3, max(0, xs.min() - 2), xs.max() + 3
    sub = a[y0:y1, x0:x1, :3].copy()
    mm = m[y0:y1, x0:x1]
    # start from the mean of the unmasked border
    sub[mm] = sub[~mm].mean(axis=0)
    for _ in range(iters):
        avg = (np.roll(sub, 1, 0) + np.roll(sub, -1, 0) + np.roll(sub, 1, 1) + np.roll(sub, -1, 1)) / 4
        sub[mm] = avg[mm]
    a[y0:y1, x0:x1, :3] = sub
    out = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "RGBA")
    im.paste(out, (0, 0))


def components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Connected components (4-neighbour) of a boolean array: (x0, y0, x1, y1, n)."""
    h, w = mask.shape
    seen = np.zeros_like(mask)
    out = []
    for y in range(h):
        for x in range(w):
            if mask[y, x] and not seen[y, x]:
                stack = [(y, x)]
                seen[y, x] = True
                ys, xs = [], []
                while stack:
                    cy, cx = stack.pop()
                    ys.append(cy)
                    xs.append(cx)
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
                out.append((min(xs), min(ys), max(xs) + 1, max(ys) + 1, len(xs)))
    return out


def median_rgb(pixels) -> tuple[int, int, int]:
    pixels = list(pixels)
    return tuple(int(statistics.median(p[i] for p in pixels)) for i in range(3))


# ------------------------------------------------------------------ pills
def _near(c, ref, t=36) -> bool:
    return sum(abs(c[i] - ref[i]) for i in range(3)) <= t


def _pill_interior(px, box, text_box):
    """The pill's flat fill colour, its inner height, the text columns (tx0, tx1),
    the interior rows (iy0, iy1), each row's fill colour and each row's span
    between the rims."""
    bx0, by0, bx1, by1 = box
    sat = [px[x, y][:3] for y in range(by0, by1) for x in range(bx0, bx1)
           if max(px[x, y][:3]) - min(px[x, y][:3]) > 40 and px[x, y][3] > 200]
    fill = max(set(sat), key=sat.count)                       # the pill's flat colour
    inside = [(x, y) for y in range(by0, by1) for x in range(bx0, bx1) if _near(px[x, y], fill)]
    ix0, iy0 = min(p[0] for p in inside), min(p[1] for p in inside)
    ix1, iy1 = max(p[0] for p in inside) + 1, max(p[1] for p in inside) + 1
    ih = iy1 - iy0
    tx0, tx1 = (ix0 + ih // 3, ix1 - ih // 3) if text_box is None else text_box
    # interior rows: from the middle up/down to the white rim, on a text-free column
    cx = tx1 - 2
    my = (iy0 + iy1) // 2
    top, bot = my, my
    while top > by0 and _near(px[cx, top - 1], fill, 120):
        top -= 1
    while bot < by1 - 1 and _near(px[cx, bot + 1], fill, 120):
        bot += 1
    iy0, iy1 = top, bot + 1
    # per-row fill colour: the most common colour of that row across the text area
    rowcol = {}
    for y in range(iy0, iy1):
        cols = [px[x, y][:3] for x in range(tx0, tx1) if _near(px[x, y], fill, 70)]
        rowcol[y] = max(set(cols), key=cols.count) if cols else fill
    # per-row interior span (between the rims), so repainting never leaves the pill
    span = {}
    for y in range(iy0, iy1):
        xs = [x for x in range(bx0, bx1) if _near(px[x, y], fill, 120)]
        if xs:
            span[y] = (max(tx0, min(xs)), min(tx1, max(xs) + 1))
    return fill, ih, (tx0, tx1), (iy0, iy1), rowcol, span


def _straight_columns(px, box, tx0, tx1):
    """Columns whose top rim starts on the same row as the pill's middle columns;
    there the pill is identical left to right. Returns (text_lo, text_hi): their
    extent, all of them, and those well clear of the curved ends."""
    bx0, by0, bx1, by1 = box

    def rim_top(x):
        for y in range(by0, by1):
            c = px[x, y]
            if c[3] > 200 and sum(c[:3]) < 735:
                return y
        return None
    tops = {x: rim_top(x) for x in range(bx0, bx1)}
    mid_x = (bx0 + bx1) // 2
    straight = [x for x in range(bx0, bx1) if tops[x] is not None and tops[x] == tops[mid_x]]
    text_span = (min(straight), max(straight) + 1) if straight else (tx0, tx1)
    straight_all = list(straight)
    if straight:   # the inner ring curves a few pixels before the outer rim does
        lo_s, hi_s = min(straight) + 8, max(straight) - 8
        straight = [x for x in straight if lo_s <= x <= hi_s]
    return text_span, straight_all, straight


def _letter_mask(im, px, fill, rows, tx, rowcol, span, straight):
    """The lettering and its shadow: anything in a row's span not close to its row
    colour (on the straight section), or white glyphs and their darker shadow (on
    the rounded ends), grown by 2 px and kept inside the pill. Returns the mask's
    pixel access and the shadow pixels seen."""
    iy0, iy1 = rows
    tx0, tx1 = tx
    straight_set = set(straight)
    m = Image.new("L", im.size, 0)
    mp = m.load()
    shadow_px = []
    for y in range(iy0, iy1):
        if y not in span:
            continue
        for x in range(*span[y]):
            c = px[x, y]
            if x in straight_set:
                letter = not _near(c, rowcol[y], 24)
            else:   # rounded ends: only glyphs (white) and their darker shadow, never the ring
                letter = sum(c[:3]) > 735 or sum(c[:3]) < sum(fill) - 20
            if letter:
                mp[x, y] = 255
                if not (c[0] > 245 and c[1] > 245 and c[2] > 245):
                    shadow_px.append(c)
    m = m.filter(ImageFilter.MaxFilter(5))
    mp = m.load()
    for y in range(m.size[1]):           # keep the fill strictly inside the pill
        xa, xb = span.get(y, (0, 0))
        for x in range(max(0, tx0 - 4), min(m.size[0], tx1 + 4)):
            if mp[x, y] and not xa <= x < xb:
                mp[x, y] = 0
    return mp, shadow_px


def _rebuild_lettered_columns(px, mp, box, fill, rows, tx0, straight, straight_all) -> None:
    """On the straight section, rebuild each lettered column whole from the nearest
    clean (text-free) column's profile, and clear it from the mask."""
    _, by0, _, by1 = box
    iy0, iy1 = rows
    clean = [x for x in straight if not any(mp[x, y] for y in range(by0, by1))]
    lettered = sorted({x for x in straight if any(mp[x, y] for y in range(by0, by1))})
    if not (clean and lettered):
        return

    def nearest(cols):
        return min(cols, key=lambda x: min(abs(x - lettered[0]), abs(x - lettered[-1])))

    def glyph(x, y):  # white lettering inside the pill
        return iy0 <= y < iy1 and sum(px[x, y][:3]) > 735
    cx_ = nearest(clean)
    profile = [px[cx_, y] for y in range(by0, by1)]
    if any(glyph(cx_, y) for y in range(by0, by1)):
        # the mask is only drawn inside the text area, so a column just
        # outside it (between an icon and the first glyph) can still hold
        # lettering. Keep that column (its rims and band are the pill's
        # own) and fill its lettered rows from the flat fill above/below.
        good = [y for y in range(iy0, iy1) if _near(px[cx_, y], fill, 24)]
        for y in range(iy0, iy1):
            if y in good:
                continue
            up = [g for g in good if g < y]
            dn = [g for g in good if g > y]
            if up and dn:
                a, b = px[cx_, up[-1]], px[cx_, dn[0]]
                t = (y - up[-1]) / (dn[0] - up[-1])
                profile[y - by0] = tuple(round(a[i] * (1 - t) + b[i] * t) for i in range(3)) + (profile[y - by0][3],)
        # columns left of the text area still holding lettering, up to the icon
        x = tx0 - 1
        while x in straight_all:
            col = [px[x, y] for y in range(iy0, iy1)]
            if any(c[2] > c[0] for c in col) or all(_near(c, fill, 24) for c in col):
                break        # icon (blue) reached, or plain fill
            lettered.insert(0, x)
            x -= 1
    for x in lettered:
        for y in range(by0, by1):
            px[x, y] = profile[y - by0]
        for y in range(by0, by1):
            mp[x, y] = 0


def _blend_masked_runs(px, mp, span, rowcol) -> None:
    """Rounded ends: fill each masked run of a row by blending between the
    unmasked pixels on either side."""
    for y, (xa, xb) in span.items():
        x = xa
        while x < xb:
            if not mp[x, y]:
                x += 1
                continue
            x1 = x
            while x1 < xb and mp[x1, y]:
                x1 += 1
            left = px[x - 1, y] if x > xa else None
            right = px[x1, y] if x1 < xb else None
            left = left or right or rowcol[y] + (255,)
            right = right or left
            for k in range(x, x1):
                t = (k - x + 1) / (x1 - x + 1)
                px[k, y] = tuple(round(left[i] * (1 - t) + right[i] * t) for i in range(3)) + (px[k, y][3],)
            x = x1


def relabel_pill(im: Image.Image, box: tuple[int, int, int, int], text: str,
                 font: str = BLACK, text_box: tuple[int, int] | None = None,
                 cap: float | None = None) -> None:
    """Erase a pill's lettering and draw `text` in its place, in the pill's own
    shadow colour. box = the pill's outer rectangle. text_box = (x0, x1) to keep
    text right of an icon."""
    px = im.load()
    fill, ih, (tx0, tx1), (iy0, iy1), rowcol, span = _pill_interior(px, box, text_box)
    (text_lo, text_hi), straight_all, straight = _straight_columns(px, box, tx0, tx1)
    mp, shadow_px = _letter_mask(im, px, fill, (iy0, iy1), (tx0, tx1), rowcol, span, straight)
    _rebuild_lettered_columns(px, mp, box, fill, (iy0, iy1), tx0, straight, straight_all)
    _blend_masked_runs(px, mp, span, rowcol)
    dark = [c for c in shadow_px if sum(c[:3]) < sum(fill) - 20]
    shadow = median_rgb(dark) if dark else tuple(max(0, v - 30) for v in fill)
    cap = cap or ih * 0.42
    lo, hi = max(tx0, text_lo), min(tx1, text_hi)
    draw_text(im, text, font, cap, ((lo + hi) / 2, (iy0 + iy1) / 2 - 1),
              max_width=hi - lo - 6, shadow=shadow)


# ------------------------------------------------------------------ option rows
def _row_parts(im: Image.Image, box, transparent: bool):
    """Squares and word boxes in a row: ([(x0,y0,x1,y1)], [(x0,y0,x1,y1)]), plus the ink mask."""
    a = np.asarray(im.convert("RGBA")).astype(np.int32)
    x0, y0, x1, y1 = box
    sub = a[y0:y1, x0:x1]
    if transparent:
        ink = sub[:, :, 3] > 40
    else:
        rgb = Image.fromarray(sub[:, :, :3].astype(np.uint8))
        bg = np.asarray(rgb.filter(ImageFilter.MedianFilter(21))).astype(np.int32)
        ink = np.abs(sub[:, :, :3] - bg).sum(axis=2) > 30
    comps = [c for c in components(ink) if c[4] >= 6]
    squares = [c for c in comps if 8 <= c[2] - c[0] <= 24 and 8 <= c[3] - c[1] <= 24
               and abs((c[2] - c[0]) - (c[3] - c[1])) <= 4 and c[4] > 0.6 * (c[2] - c[0]) * (c[3] - c[1])]
    squares.sort()
    words = []
    for i, s in enumerate(squares):
        right = squares[i + 1][0] if i + 1 < len(squares) else x1 - x0
        cs = [c for c in comps if c not in squares and c[0] >= s[2] and c[2] <= right + 2]
        if cs:
            words.append((min(c[0] for c in cs), min(c[1] for c in cs), max(c[2] for c in cs), max(c[3] for c in cs)))
        else:
            words.append(None)
    sq = [(c[0] + x0, c[1] + y0, c[2] + x0, c[3] + y0) for c in squares]
    wd = [None if w is None else (w[0] + x0, w[1] + y0, w[2] + x0, w[3] + y0) for w in words]
    return sq, wd, ink


def relabel_rows(im: Image.Image, box, texts: list[str], transparent: bool, font: str = BOLD,
                 cap: float | None = None) -> float:
    """Returns the text size used (so a highlight overlay can match it exactly)."""
    sq, words, ink = _row_parts(im, box, transparent)
    if len(sq) != len(texts) or None in words:
        raise ValueError(f"row {box}: found {len(sq)} squares / words {words}, expected {len(texts)}")
    x0, y0, x1, y1 = box
    # word colours: fill = the brightest ink; edge = ink pixels touching the fill
    # (the outline itself, not its anti-aliased blend with the background)
    a = np.asarray(im.convert("RGBA")).astype(np.int32)
    word = np.zeros(ink.shape, bool)
    for w in words:
        word[w[1] - y0:w[3] - y0, w[0] - x0:w[2] - x0] = True
    sub = a[y0:y1, x0:x1]
    solid = ink & word
    if transparent:
        solid &= sub[:, :, 3] > 200
    bright = sub[:, :, :3].sum(axis=2)
    thr = np.percentile(bright[solid], 70)
    fillm = solid & (bright >= thr)
    fill = tuple(int(v) for v in np.median(sub[fillm][:, :3], axis=0))
    near_fill = np.zeros_like(fillm)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            near_fill |= np.roll(np.roll(fillm, dy, 0), dx, 1)
    rgb = sub[:, :, :3]
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    edgem = solid & ~fillm & (sat >= np.percentile(sat[solid], 85))
    edge = tuple(int(v) for v in np.median(rgb[edgem], axis=0)) if edgem.any() else fill
    # remove the words
    m = Image.new("L", im.size, 0)
    mp = m.load()
    for w in words:
        for y in range(w[1], w[3]):
            for x in range(w[0], w[2]):
                if ink[y - y0, x - x0]:
                    mp[x, y] = 255
    m = m.filter(ImageFilter.MaxFilter(5))
    if transparent:
        clear = Image.new("RGBA", im.size, (0, 0, 0, 0))
        im.paste(Image.composite(clear, im, m), (0, 0))
    else:
        inpaint(im, m)
    # one text size for the whole row: the largest that fits every item's gap
    base = cap or (sq[0][3] - sq[0][1]) * 1.05
    size = base
    for i, (s, w, t) in enumerate(zip(sq, words, texts) if cap is None else ()):
        right = sq[i + 1][0] - 8 if i + 1 < len(sq) else x1
        f = font_for_cap(font, size)
        l, _, r, _ = f.getbbox(t)
        while (r - l) / SS > right - w[0] and size > 7:
            size -= 0.5
            f = font_for_cap(font, size)
            l, _, r, _ = f.getbbox(t)
    # draw the English after each square, at the original gap
    for i, (s, w, t) in enumerate(zip(sq, words, texts)):
        draw_text(im, t, font, size, (w[0], (s[1] + s[3]) / 2), align="left",
                  fill=fill, edge=edge, edge_px=2.0 if transparent else 1.4)
    return size


# ------------------------------------------------------------------ free text
def relabel_text(im: Image.Image, box, text: str, is_ink, font: str = BLACK,
                 cap_ratio: float = 0.62, fill=None, edge=None, edge_px: float = 2,
                 shadow=None, align: str = "center", gradient: bool = False, glow=None) -> None:
    """Inpaint the pixels in box for which is_ink(rgb) holds, then draw text there."""
    px = im.load()
    x0, y0, x1, y1 = box
    m = Image.new("L", im.size, 0)
    mp = m.load()
    inks = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            if is_ink(px[x, y][:3]):
                mp[x, y] = 255
                inks.append(px[x, y])
    if not inks:
        raise ValueError(f"no lettering found in {box}")
    bb = m.getbbox()
    rows = {}
    if gradient:   # the original lettering's colour row by row (top to bottom)
        for y in range(bb[1], bb[3]):
            row = [px[x, y][:3] for x in range(bb[0], bb[2]) if mp[x, y]]
            if len(row) >= 3:
                rows[y] = median_rgb(row)
    m = m.filter(ImageFilter.MaxFilter(5))
    inpaint(im, m)
    fill = fill or median_rgb(inks)
    cap = (bb[3] - bb[1]) * cap_ratio
    anchor = ((bb[0] + bb[2]) / 2 if align == "center" else bb[0], (bb[1] + bb[3]) / 2)
    if rows:
        ys = sorted(rows)
        raw = {y: rows[y] for y in ys}
        for y in ys:                      # 5-row moving average against banding
            win = [raw[k] for k in ys if abs(k - y) <= 2]
            rows[y] = tuple(round(sum(c[i] for c in win) / len(win)) for i in range(3))
        nb = text_mask(text, font, cap, im.size, anchor, align=align, max_width=(x1 - x0) - 4).getbbox()

        def fill(yy):      # map the new text's height onto the original's gradient
            t = (yy - nb[1]) / max(1, nb[3] - nb[1] - 1)
            src = ys[0] + t * (ys[-1] - ys[0])
            return rows[min(ys, key=lambda k: abs(k - src))]
    draw_text(im, text, font, cap, anchor, align=align, max_width=(x1 - x0) - 4, fill=fill,
              edge=edge, edge_px=edge_px if edge else 0, shadow=shadow, glow=glow)


# ------------------------------------------------------------------ specs
def apply(im: Image.Image, ops) -> Image.Image:
    """ops: [("pill", box, text, kwargs) | ("rows", box, texts, kwargs) | ("text", box, text, kwargs)]."""
    im = im.convert("RGBA")
    for kind, box, text, kw in ops:
        if box is None:
            box = (0, 0) + im.size
        if kind == "pill":
            relabel_pill(im, box, text, **kw)
        elif kind == "rows":
            relabel_rows(im, box, text, **kw)
        elif kind == "text":
            relabel_text(im, box, text, **kw)
        else:
            raise ValueError(kind)
    return im
