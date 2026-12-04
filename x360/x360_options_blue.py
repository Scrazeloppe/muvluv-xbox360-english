#!/usr/bin/env python3
"""English options screen for Unlimited (the blue page, a_01FEFC27) and its overlays.

Elements, and how each is done:

  labels   7 arrow buttons on the page (blue frame) and 7 highlight overlays
           (gold frame, 360x64). The Japanese is painted out (each pixel row of
           the flat button interior is interpolated across the text) and Steam's
           blue option label is placed in the middle. Steam has no "Auto-Skip
           Speed": it is joined from two Steam labels ("Auto-Skip " + "Speed").
  rows     4 rows of hexagon choices. The bright rows are the overlays
           (440x84); the page shows the same art at about half opacity over the
           background. So the overlays are translated (Japanese glyphs removed,
           squares and hexagons kept, the word drawn in Steam's label style)
           and the page's rows are re-made from them over Steam's clean plate
           (s_16787EF2, the same background without any controls).
  prompts  (A) Select, (Y) Defaults, (B) Back: painted out like the labels,
           drawn in Steam's label style.

Called from x360_menu_art.main(); writes into data/x360_image_edits.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import numpy as np
from PIL import Image

import x360_menu_frames as MF
from x360_art import SRC, STEAM, rgba, save_all, to_image

PAGE = "a_01FEFC27_1280x750.png"
PLATE = "s_16787EF2_1280x750.png"
STYLE = "s_167E307A_408x38.png"          # Steam blue label ("Voice Skip"): style for drawn words

LABEL_ART = {
    "Voice Skip": "s_167E307A_408x38.png", "Auto-Read Speed": "s_167E6588_408x38.png",
    "Auto-Skip Mode": "s_167EA2D8_408x38.png", "Music Volume": "s_168035C6_408x38.png",
    "Sound Effects Volume": "s_1680727E_408x38.png", "Voice Volume": "s_1680AF80_408x38.png",
}
# (page box, overlay file, label)
LABELS = [
    ((213, 144, 561, 199), "a_020471FB_360x64.png", "Voice Skip"),
    ((214, 274, 562, 329), "a_0204A4E3_360x64.png", "Auto-Read Speed"),
    ((214, 414, 562, 469), "a_0204E5FB_360x64.png", "Auto-Skip Mode"),
    ((214, 554, 562, 609), "a_02052141_360x64.png", "Auto-Skip Speed"),
    ((706, 144, 1054, 199), "a_02055EBD_360x64.png", "Music Volume"),
    ((706, 274, 1054, 329), "a_020593D1_360x64.png", "Sound Effects Volume"),
    ((707, 414, 1056, 469), "a_0205C51D_360x64.png", "Voice Volume"),
]
ROWS = {   # overlay: words, left to right
    "a_0205FC3B_440x84.png": ["On", "Off"],
    "a_02062501_440x84.png": ["Fast", "Medium", "Slow"],
    "a_02065769_440x84.png": ["Read Text", "All Text"],
    "a_02067FD9_440x84.png": ["Normal", "High Speed"],
}
# (panel box, text starts after the button icon at x, label)
PROMPTS = [((659, 685, 861, 738), 706, "Select"), ((873, 685, 1128, 738), 918, "Defaults"),
           ((1140, 685, 1268, 738), 1186, "Back")]
# Unlimited save / load pages: same prompt strip, but (A) is a short OK panel and
# (X) Delete Data is new ((A) says "OK": "Select" does not fit at full size); (B) Back is the options page's finished panel (identical pixels)
SAVELOAD = ["a_01E2D357_1280x750.png", "a_140FD167_1280x750.png"]     # load, save
SAVELOAD_PROMPTS = [((757, 685, 885, 738), 809, 875, "OK"), ((899, 685, 1127, 738), 955, 1113, "Delete")]
BACK_PANEL = (1135, 680, 1275, 745)
LABEL_SCALE = 0.9      # Steam label canvas (38 px) -> about the Japanese lettering's height
WORD_SCALE = 0.78      # drawn choice words and prompts (largest; shrunk together to fit)


def _crop_x(im: Image.Image) -> Image.Image:
    """Crop left/right only: Steam labels share a canvas height and baseline, keep them."""
    b = im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    return im.crop((b[0], 0, b[2], im.height))


def _scale(im: Image.Image, s: float) -> Image.Image:
    return im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)


TEXT_MID = 23.5        # vertical centre of the lettering on a Steam label canvas (rows 9..38)


def _gaps(im: Image.Image) -> list[int]:
    """Columns where a Steam label is empty (spaces between words)."""
    a = np.asarray(im.getchannel("A")) > 8
    cols = a.any(axis=0)
    return [x for x in range(1, len(cols) - 1) if not cols[x]]


def label_art(text: str) -> Image.Image:
    if text in LABEL_ART:
        return _crop_x(Image.open(STEAM / LABEL_ART[text]).convert("RGBA"))
    if text == "Auto-Skip Speed":                      # "Auto-Skip " + "Speed", both Steam
        a = _crop_x(Image.open(STEAM / LABEL_ART["Auto-Skip Mode"]).convert("RGBA"))
        b = _crop_x(Image.open(STEAM / LABEL_ART["Auto-Read Speed"]).convert("RGBA"))
        ga, gb = _gaps(a), _gaps(b)
        cut_a = min(ga)                                # end of "Auto-Skip"
        cut_b = max(gb)                                # start of "Speed"
        space = max(ga) - min(ga) + 1                  # the label's word space
        left = a.crop((0, 0, cut_a, a.height))
        right = b.crop((cut_b + 1, 0, b.width, b.height))
        out = Image.new("RGBA", (left.width + space + right.width, max(a.height, b.height)), (0, 0, 0, 0))
        out.alpha_composite(left, (0, 0))
        out.alpha_composite(right, (left.width + space, 0))
        return out
    raise KeyError(text)


def word_art(text: str) -> Image.Image:
    """A word in Steam's blue label style, on the label canvas (38 px, shared baseline)
    plus room below for descenders."""
    import x360_menu_art as MA
    style = Image.open(STEAM / STYLE).convert("RGBA")
    tall = Image.new("RGBA", (style.width, style.height + 12), (0, 0, 0, 0))
    tall.paste(style, (0, 0))
    return _crop_x(MA.render_glow(tall, text))


def _erase_rows(a: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> None:
    """Replace a[y0:y1, x0:x1] by interpolating each row between columns x0-1 and x1."""
    left, right = a[y0:y1, x0 - 1], a[y0:y1, x1]
    t = (np.arange(x1 - x0) + 1) / (x1 - x0 + 1)
    a[y0:y1, x0:x1] = left[:, None] * (1 - t[None, :, None]) + right[:, None] * t[None, :, None]


def _ink_span(a: np.ndarray, box, pad: int = 4) -> tuple[int, int, int, int]:
    """Bounding box of the lettering inside box (cyan glyphs and glow brighter than the panel)."""
    x0, y0, x1, y1 = box
    g = a[y0:y1, x0:x1, 1]
    ink = g > np.median(g) + 30
    ys, xs = np.nonzero(ink)
    return (x0 + xs.min() - pad, y0 + ys.min() - pad, x0 + xs.max() + pad + 1, y0 + ys.max() + pad + 1)


def letter_mid(art: Image.Image) -> float:
    """Middle between cap top and baseline (descenders ignored): Steam's label canvases
    do not all put the lettering at the same height."""
    core = np.asarray(art.getchannel("A")) > 200
    cnt = core.sum(axis=1)
    rows = np.nonzero(cnt)[0]
    base = max(r for r in rows if cnt[r] > 0.25 * cnt.max())
    return (rows.min() + base) / 2


def interior(a: np.ndarray, box, clean_dx: int, tol: float = 6.0):
    """(column profile, first, last) of a button's flat interior: the inside of these
    buttons is the same in every column, so one clean column (clean_dx from the box's
    left edge) stands for all of it; first..last are the columns that match it."""
    x0, y0, x1, y1 = box
    ref = a[y0:y1, x0 + clean_dx].copy()
    same = [x for x in range(x0, x1) if np.abs(a[y0:y1, x] - ref).mean() < tol]
    return ref, min(same) - x0, max(same) - x0


def relabel(a: np.ndarray, box, ref, first: int, last: int, art: Image.Image) -> np.ndarray:
    """Repaint the button interior (columns first..last) with the clean column, centre art."""
    x0, y0, x1, y1 = box
    a = a.copy()
    a[y0:y1, x0 + first:x0 + last + 1] = ref[:, None]
    im = to_image(a)
    mid = letter_mid(art)
    cx = x0 + (first + last + 1) / 2
    im.alpha_composite(art, (round(cx - art.width / 2), round((y0 + y1) / 2 - mid)))
    return rgba(im)


# ------------------------------------------------------------------ rows
def row_overlay(name: str):
    """Bright choice row with the Japanese glyphs removed (hexagons and squares kept),
    and where each English word goes."""
    im = Image.open(SRC / name).convert("RGBA")
    a = rgba(im)
    on = a[..., 3] > 24
    comps = MF.components(on)
    hexes = [c for c in comps if c[2] - c[0] > 80]                       # hexagon outlines
    def filled(c):
        x0, y0, x1, y1 = c[:4]
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        return on[cy - 2:cy + 3, cx - 2:cx + 3].all()       # checkboxes are filled; a kanji's 口 is empty
    squares = sorted((c for c in comps if 12 <= c[2] - c[0] <= 26 and 12 <= c[3] - c[1] <= 26
                      and abs((c[2] - c[0]) - (c[3] - c[1])) <= 3 and filled(c)), key=lambda c: c[0])
    if squares:                                 # checkboxes all have the first one's size
        w0 = squares[0][2] - squares[0][0]
        squares = [c for c in squares if abs((c[2] - c[0]) - w0) <= 1]
    words = ROWS[name]
    if len(squares) != len(words):
        raise AssertionError(f"{name}: {len(squares)} squares for {len(words)} words")
    glyph = np.zeros_like(on)
    for c in comps:
        if c in hexes or c in squares:
            continue
        x0, y0, x1, y1 = c[:4]
        glyph[y0:y1 + 1, x0:x1 + 1] |= on[y0:y1 + 1, x0:x1 + 1]
    # remove glyphs, keeping hexagon pixels that share the boxes
    for c in comps:
        if c in hexes or c in squares:
            continue
        x0, y0, x1, y1 = c[:4]
        a[y0 - 2:y1 + 3, x0 - 2:x1 + 3, 3] = 0
    slots = []                                   # (x, centre y, room, word): after each square
    for k, (sq, word) in enumerate(zip(squares, words)):
        right = squares[k + 1][0] - 30 if k + 1 < len(squares) else max(c[2] for c in hexes) - 24
        slots.append((sq[2] + 8, (sq[1] + sq[3]) / 2, right - (sq[2] + 8), word))
    return to_image(a), slots


def draw_words(im: Image.Image, slots, scale: float) -> Image.Image:
    for x, cy, room, word in slots:
        art = _scale(word_art(word), scale)
        im.alpha_composite(art, (x, round(cy - TEXT_MID * scale)))
    return im


def fit_scale(slots, largest: float) -> float:
    """One size for every word: the largest that fits each word's room."""
    return min([largest] + [room / word_art(word).width for _, _, room, word in slots])


def find_row(page: np.ndarray, plate: np.ndarray, ov: np.ndarray, guess):
    gx, gy = guess
    h, w = ov.shape[:2]
    al, c = ov[..., 3:4] / 255, ov[..., :3]
    best = None
    for dy in range(gy - 8, gy + 9):
        for dx in range(gx - 8, gx + 9):
            sub, pl = page[dy:dy + h, dx:dx + w, :3], plate[dy:dy + h, dx:dx + w, :3]
            m = np.broadcast_to(al > 0.1, sub.shape)            # only where the overlay has pixels
            X = (al * (c - pl))[m]
            Y = (sub - pl)[m]
            k = float(X @ Y / (X @ X))
            err = float(np.abs(Y - k * X).mean())
            if best is None or err < best[0]:
                best = (err, dx, dy, k)
    return best


# ------------------------------------------------------------------ all
def render_all(log=print) -> dict[str, Image.Image]:
    out = {}
    page = rgba(SRC / PAGE)
    plate = rgba(STEAM / PLATE)
    # rows: translate the overlays, then re-make the page's dim rows from them
    rows = {name: row_overlay(name) for name in ROWS}
    scale = fit_scale([sl for _, slots in rows.values() for sl in slots], WORD_SCALE)
    for name, (blank, slots) in rows.items():
        ov = rgba(SRC / name)
        err, dx, dy, k = min((find_row(page, plate, ov, g) for g in _row_guesses(ov)), key=lambda r: r[0])
        if err > 4:
            raise AssertionError(f"{name}: page row not found (error {err:.1f})")
        en = draw_words(blank, slots, scale)
        out[name] = en
        e = rgba(en)
        h, w = e.shape[:2]
        region = (ov[..., 3] > 0) | (e[..., 3] > 0)
        pl = plate[dy:dy + h, dx:dx + w]
        new = pl[..., :3] + k * e[..., 3:4] / 255 * (e[..., :3] - pl[..., :3])
        page[dy:dy + h, dx:dx + w, :3][region] = new[region]
        log(f"  {name}: page row at ({dx},{dy}), opacity {k:.2f}, fit error {err:.1f}")
    # labels on the page and their highlight overlays (one scale for all, like one font size)
    arts = {text: label_art(text) for _, _, text in LABELS}
    lscale = min([LABEL_SCALE] + [(box[2] - box[0] - 90) / arts[t].width for box, _, t in LABELS])
    ref_box = LABELS[0][0]                       # the voice-skip label: short, lots of clean interior
    ref, first, last = interior(page, ref_box, 45)
    ov0 = rgba(SRC / LABELS[0][1])
    oref, ofirst, olast = interior(ov0, (0, 0, ov0.shape[1], ov0.shape[0]), 45)
    log(f"  label interior: page columns {first}..{last}, overlays {ofirst}..{olast}")
    for box, ovname, text in LABELS:
        art = _scale(arts[text], lscale)
        x0, y0, x1, y1 = box
        page = relabel(page, (x0, ref_box[1] - ref_box[1] + y0, x1, y0 + ref_box[3] - ref_box[1]),
                       ref, first, last, art)
        ov = rgba(SRC / ovname)
        out[ovname] = to_image(relabel(ov, (0, 0, ov.shape[1], ov.shape[0]), oref, ofirst, olast, art))
    # prompts (one size for all three)
    pscale = min([WORD_SCALE] + [(x1 - 14 - tx) / word_art(t).width for (x0, y0, x1, y1), tx, t in PROMPTS])
    for (x0, y0, x1, y1), tx, text in PROMPTS:
        sx0, sy0, sx1, sy1 = _ink_span(page, (tx, y0 + 8, x1 - 14, y1 - 8))
        _erase_rows(page, sy0, sy1, sx0, sx1)
        im = to_image(page)
        im.alpha_composite(_scale(word_art(text), pscale), (tx + 4, round((y0 + y1) / 2 - TEXT_MID * pscale)))
        page = rgba(im)
    out[PAGE] = to_image(page)
    # save / load: (A) OK and (X) Delete drawn like the options prompts, (B) copied
    for name in SAVELOAD:
        a = rgba(SRC / name)
        if np.abs(a[BACK_PANEL[1]:BACK_PANEL[3], BACK_PANEL[0]:BACK_PANEL[2]] -
                  rgba(SRC / PAGE)[BACK_PANEL[1]:BACK_PANEL[3], BACK_PANEL[0]:BACK_PANEL[2]]).max() > 2:
            raise AssertionError(f"{name}: (B) panel differs from the options page's")
        x0, y0, x1, y1 = BACK_PANEL
        a[y0:y1, x0:x1] = page[y0:y1, x0:x1]
        for (bx0, by0, bx1, by1), tx, right, text in SAVELOAD_PROMPTS:
            # glyph rows only: the panel's slanted bottom-right bevel and bottom border
            # must stay out of the painted-out area (they would streak across it)
            sx0, sy0, sx1, sy1 = _ink_span(a, (tx, by0 + 12, right - 12, by1 - 12), pad=3)
            _erase_rows(a, sy0, sy1, sx0, sx1)
            art = word_art(text)
            sc = min(pscale, (right - tx) / art.width)
            im = to_image(a)
            im.alpha_composite(_scale(art, sc), (tx, round((by0 + by1) / 2 - TEXT_MID * sc)))
            a = rgba(im)
            log(f"  {name}: {text} at scale {sc:.2f} (prompts {pscale:.2f})")
        out[name] = to_image(a)
    return out


def _row_guesses(ov: np.ndarray):
    """Candidate positions of a row overlay on the page: the four rows sit 130 px apart."""
    for k in range(4):
        yield (212, 200 + 130 * k)


if __name__ == "__main__":
    save_all(render_all())
