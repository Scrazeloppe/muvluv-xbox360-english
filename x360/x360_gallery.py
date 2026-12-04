#!/usr/bin/env python3
"""English gallery: the character picker and every girl's / Other page.

Picker (360 a_00DBD48F): the same picture as Steam's s_16B2EBC6 apart from
the labels, so two boxes are copied from Steam (outside them the backgrounds
differ by at most 1 level of compression noise, so no seam):

  title        Steam "Gallery" heart cluster over the 360 "Album" one
  CHIDURU      Steam "CHIZURU" text over the 360 spelling (the other names
               are kept as the 360 draws them)

Picker and the 20 thumbnail pages: the "OK / Back" pills are the same
pixels as the save page's, which is already English. The pixels the save
page's translation changed are copied over: "A OK" 213 px further right,
"B Back" in the same place.

Chizuru's two pages: the D of her title "CHIDURU" is redrawn as a Z (below).

Called from x360_menu_art.main(); writes into data/x360_image_edits.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import numpy as np
from PIL import Image

from x360_art import DST, SRC, STEAM, save_all, to_image

SIZE = "_1280x750.png"

PAGE = "a_00DBD48F"                         # gallery character picker
PLATE = "s_16B2EBC6"                        # Steam gallery menu, English labels
SAVE = "a_140D0E69"                         # finished save page (its pills are already English)
GIRL_PAGES = {                              # thumbnail pages, 1-4 per category
    "Sumika":  ("a_0215E601", "a_021DD149"),
    "Meiya":   ("a_03C9C0EF", "a_03D0AE0D", "a_03D806F3"),
    "Chizuru": ("a_04EE38ED", "a_04F59FE7"),
    "Kei":     ("a_05F83F03", "a_05FF1CF7"),
    "Miki":    ("a_0690255F", "a_0697D1A3"),
    "Mikoto":  ("a_077DA581", "a_0784A289"),
    "Other 1": ("a_07FA53F7", "a_08026BF1", "a_08083F69"),
    "Other 2": ("a_097BCC01", "a_0980C093", "a_0985DAB1", "a_098B3E71"),
}

FROM_STEAM = [
    (0, 0, 300, 160),                       # "Gallery" title hearts
    (352, 440, 520, 490),                   # CHIZURU
]
# (save page box, offset to the gallery pages)
FROM_SAVE = [
    ((840, 694, 912, 732), 213),            # "A OK"
    ((1145, 680, 1275, 750), 0),            # "B Back"
]


def _pills(page: Image.Image) -> Image.Image:
    """Copy the save page's English prompt pixels (only those its translation changed)."""
    jp = np.asarray(Image.open(SRC / (SAVE + SIZE)).convert("RGBA"))
    en = np.asarray(Image.open(DST / (SAVE + SIZE)).convert("RGBA"))
    out = np.asarray(page.convert("RGBA")).copy()
    for (x0, y0, x1, y1), dx in FROM_SAVE:
        src, orig = en[y0:y1, x0:x1], jp[y0:y1, x0:x1]
        changed = (src != orig).any(axis=2)
        # the pills match the save page's exactly; only the area around them may differ a little
        assert (out[y0:y1, x0 + dx:x1 + dx][changed] == orig[changed]).all(), "pill differs from the save page's"
        out[y0:y1, x0 + dx:x1 + dx][changed] = src[changed]
    return Image.fromarray(out, "RGBA")


# ------------------------------------------------------- CHIDURU -> CHIZURU
# Chizuru's own gallery pages draw her name in the top-left title font, which
# has no Z anywhere in the game. The D is replaced with a Z drawn from a shape
# (proportions of the "2" on the Other 2 pages, which in this font is a Z with
# a softer top-right corner; size, bar thickness and slant measured on the D)
# and rendered the way the title art is built, with every colour measured on
# the page's own letters:
#   fill     one colour per row (the gradient runs top to bottom)
#   outline  a dark pink band just inside the glyph edge, ~1.7 px (~2.4 on
#            the bottom edges, as the letters have it)
#   glow     white with a pink glow that is a blurred copy of the letters
#            (fitted: colour = A + B * blur(letters)); where two letters are
#            close their glows add up, as in the original
# The shape is supersampled 8x, so straight, curved and diagonal edges are
# anti-aliased the same way.
TITLE_REGION = (62, 88, 266, 129)          # x0, y0, x1, y1: the name and its glow
D_COLS = (141, 169)                        # the D's columns inside that region
Z_BOX = (143.1, 91.8, 167.7, 123.9)        # D's outer edges (measured on its outline)
Z_BAR, Z_DIAG = 10.0, 12.5                 # bar thickness, diagonal width (horizontal)
Z_SLANT = 1 / 31                           # the letters lean right ~1 px over their height
Z_ROUND, Z_NOTCH = 3.5, 1.0                # outer / inner corner radius
OUTLINE = (1.7, 0.7)                       # outline width; extra on edges facing down (as drawn)
SS = 8                                     # supersampling for the shape


def _edt(mask: np.ndarray) -> np.ndarray:
    """Distance from each pixel centre to the nearest True pixel centre."""
    h, w = mask.shape
    ys, xs = np.arange(h), np.arange(w)
    g = np.full((h, w), 1e6)
    for x in range(w):
        t = np.nonzero(mask[:, x])[0]
        if len(t):
            g[:, x] = np.abs(ys[:, None] - t[None, :]).min(1)
    dx2, g2 = (xs[:, None] - xs[None, :]) ** 2, g ** 2
    return np.sqrt(np.stack([(dx2 + g2[y][None, :]).min(1) for y in range(h)]))


def _sdf(mask: np.ndarray) -> np.ndarray:
    """Signed distance to the mask's edge (pixel edges), negative inside."""
    return np.where(mask, 0.5 - _edt(~mask), _edt(mask) - 0.5)


def _components(mask: np.ndarray) -> list[list[tuple[int, int]]]:
    h, w = mask.shape
    seen = np.zeros_like(mask)
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    out = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        seen[y0, x0] = True
        stack, comp = [(y0, x0)], []
        while stack:
            y, x = stack.pop()
            comp.append((y, x))
            for dy, dx in steps:
                v, u = y + dy, x + dx
                if 0 <= v < h and 0 <= u < w and mask[v, u] and not seen[v, u]:
                    seen[v, u] = True
                    stack.append((v, u))
        out.append(comp)
    return out


def _glyphs(rgb: np.ndarray) -> np.ndarray:
    """Letter pixels (dark outline + the fill it encloses; counters excluded)."""
    g, b = rgb[..., 1], rgb[..., 2]
    outline = g < 172
    h, w = outline.shape
    free = ~outline
    edge = np.zeros_like(free)
    edge[[0, -1], :] = edge[:, [0, -1]] = True
    exterior = np.zeros_like(free)
    for comp in _components(free):
        if any(edge[y, x] for y, x in comp):
            for y, x in comp:
                exterior[y, x] = True
    glyph = outline.copy()
    fill = np.zeros_like(free)
    for comp in _components(free & ~exterior):
        ys, xs = zip(*comp)
        if np.mean(b[ys, xs] - g[ys, xs]) < 20:          # fill (counters glow pink-blue)
            fill[ys, xs] = True
    # letters whose outline has a gap leak into the outside: catch their fill by the
    # fill gradient (one colour per row, measured on the enclosed letters)
    rows = [y for y in range(h) if fill[y].sum() >= 3]
    grad = np.stack([np.median(rgb[y][fill[y]], axis=0) for y in rows])
    per_row = np.stack([np.interp(np.arange(h), rows, grad[:, c]) for c in range(3)], axis=1)
    near = np.abs(rgb - per_row[:, None, :]).max(axis=2) < 10
    glyph = glyph | fill | (near & free & np.isin(np.arange(h), rows)[:, None])
    for comp in _components(~glyph):              # 1-4 px gaps between outline and fill
        if len(comp) <= 4:
            ys, xs = zip(*comp)
            glyph[ys, xs] = True
    return glyph


def _z_sdf(x0: int, y0: int, w: int, h: int) -> np.ndarray:
    """Signed distance (native px) to the Z's edge, on the SS x SS supersampled grid."""
    from PIL import ImageDraw
    l, t, r, btm = Z_BOX
    pts = [(l, t), (r, t), (r, t + Z_BAR), (l + Z_DIAG, btm - Z_BAR), (r, btm - Z_BAR), (r, btm),
           (l, btm), (l, btm - Z_BAR), (r - Z_DIAG, t + Z_BAR), (l, t + Z_BAR)]
    im = Image.new("L", (w * SS, h * SS), 0)
    mid = (t + btm) / 2
    pts = [(px + (mid - py) * Z_SLANT, py) for px, py in pts]
    ImageDraw.Draw(im).polygon([((px - x0 + 0.5) * SS, (py - y0 + 0.5) * SS) for px, py in pts], fill=255)
    s = _sdf(np.asarray(im) > 127) / SS
    s = _sdf(s < -Z_ROUND) / SS - Z_ROUND          # opening: round the outer corners
    return _sdf(s < Z_NOTCH) / SS + Z_NOTCH        # closing: soften the inner corners


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    r = int(3 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(a, r, mode="edge")
    p = np.stack([np.convolve(row, k, mode="valid") for row in p])
    return np.stack([np.convolve(col, k, mode="valid") for col in p.T]).T


def _per_row(reg: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Median colour of the masked pixels on each row (rows without any: interpolated)."""
    rows = [y for y in range(len(mask)) if mask[y].sum() >= 2]
    med = np.stack([np.median(reg[y][mask[y]], axis=0) for y in rows])
    return np.stack([np.interp(np.arange(len(mask)), rows, med[:, c]) for c in range(3)], axis=1)


def fix_chizuru_title(page: Image.Image) -> Image.Image:
    x0, y0, x1, y1 = TITLE_REGION
    arr = np.asarray(page.convert("RGBA")).astype(np.float64)
    reg = arr[y0:y1, x0:x1, :3]
    h, w = reg.shape[:2]
    glyph = _glyphs(reg)
    s_old = _sdf(glyph)
    fill = _per_row(reg, s_old <= -2.5)
    outline = _per_row(reg, glyph & (reg[..., 1] < 160))
    # glow fit on the letters' surroundings (not their counters: those glow from all sides
    # but are still the same model, so they are left in)
    fit = ~glyph & (s_old >= 1.0) & (s_old <= 3.0)
    best = None
    for sigma in (0.8, 1.2, 1.6, 2.0, 2.5, 3.0):
        P = _blur(glyph.astype(float), sigma)[fit]
        X = np.stack([np.ones_like(P), P], axis=1)
        coef, res, *_ = np.linalg.lstsq(X, reg[fit], rcond=None)
        err = float(np.abs(X @ coef - reg[fit]).mean())
        if best is None or err < best[0]:
            best = (err, sigma, coef)
    _, sigma, coef = best
    # the new letters: the others as they are, the D replaced by the Z
    others = glyph.copy()
    cx0, cx1 = D_COLS[0] - x0, D_COLS[1] - x0
    others[:, cx0:cx1 + 1] = False                 # the D (its neighbours' outlines end outside)
    d_only = glyph & ~others
    z_hi = _z_sdf(x0, y0, w, h)
    z_in = (z_hi < 0).reshape(h, SS, w, SS)
    z_cov = z_in.mean(axis=(1, 3))
    gy, gx = np.gradient(z_hi)
    down = np.clip(gy / np.maximum(np.hypot(gx, gy), 1e-9), 0, 1)   # outward normal pointing down
    width = OUTLINE[0] + OUTLINE[1] * down
    z_fill = (z_hi < -width).reshape(h, SS, w, SS).mean(axis=(1, 3))
    z_s = z_hi.reshape(h, SS, w, SS).mean(axis=(1, 3))
    glow = coef[0] + coef[1][None, None, :] * _blur(np.maximum(others, z_cov), sigma)[..., None]
    s_oth, s_d = _sdf(others), _sdf(d_only)
    out = reg.copy()
    for y in range(h):
        for x in range(cx0 - 4, cx1 + 5):
            near = min(z_s[y, x], s_d[y, x])
            if near >= 4.0 or s_oth[y, x] < near - 0.5:
                continue                           # far from the D/Z, or a neighbour's pixel
            cf, co = z_fill[y, x], z_cov[y, x] - z_fill[y, x]
            want = cf * fill[y] + co * outline[y] + (1 - cf - co) * glow[y, x]
            # where the old pixel was plain background (far from the D), fade into it
            t = np.clip(4.0 - z_s[y, x], 0, 1) if s_d[y, x] >= 4.0 else 1.0
            out[y, x] = want * t + reg[y, x] * (1 - t)
    arr[y0:y1, x0:x1, :3] = out
    return to_image(arr)


def render(log=print) -> Image.Image:
    page = Image.open(SRC / (PAGE + SIZE)).convert("RGBA")
    steam = Image.open(STEAM / (PLATE + SIZE)).convert("RGBA")
    for box in FROM_STEAM:
        page.paste(steam.crop(box), box[:2])
        log(f"  {PAGE} <- {PLATE} {box}")
    return _pills(page)


def render_all(log=print) -> dict[str, Image.Image]:
    out = {PAGE + SIZE: render(log)}
    for girl, names in GIRL_PAGES.items():
        for name in names:
            page = Image.open(SRC / (name + SIZE)).convert("RGBA")
            if girl == "Chizuru":
                page = fix_chizuru_title(page)
            out[name + SIZE] = _pills(page)
            log(f"  {name} ({girl})")
    return out


if __name__ == "__main__":
    save_all(render_all())
