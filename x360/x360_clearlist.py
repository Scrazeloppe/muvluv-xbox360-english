#!/usr/bin/env python3
"""English Clear List (Extra / Unlimited ending lists) from the Steam art.

The 360 draws the Clear List as a full-screen base page per list (title,
heading, "???" pills, silhouettes, completion box, button prompts) plus one
transparent full-screen overlay per unlocked state, drawn on top: the chibi
and its ending pill(s). Unlimited has three overlays per girl (normal ending
only, her own ending only, both); the pill of an ending not yet seen is the
base page's "???" pill showing through.

Steam ships the same art as separate pieces with English text. So:

  overlays   transparent 1280x750 with the Steam piece(s) at the position
             where their chibi matches the 360 overlay's chibi
  base pages Japanese labels painted out with the matching Steam background
             (a clean plate: same page without labels), then Steam's
             "Clear List" title, list heading and "Completion Rate" tab;
             the "/" of the counter is put back; "Back" is copied from the
             finished save page (same pixels there), "Change Page" uses the
             menu pill code

Called from x360_menu_art.main(); writes into data/x360_image_edits.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import numpy as np
from PIL import Image

from x360_art import DST, SRC, STEAM, over, rgba, save_all, to_image

SIZE = "_1280x750.png"

EXTRA_PAGE, UNLIMITED_PAGE = "a_0BD1C54D", "a_0BD6938B"
PLATE = {EXTRA_PAGE: "s_2EF19A20", UNLIMITED_PAGE: "s_39006C3E"}   # Steam background = page without labels

EXTRA = {   # 360 overlay: Steam piece
    "a_0BD4C601": "s_38FE8092_344x160",   # Sumika
    "a_0BD50E05": "s_38FECBD0_344x160",   # Meiya
    "a_0BD56513": "s_38FF2630_344x160",   # Miki
    "a_0BD5BA3D": "s_38FF7DF2_344x160",   # Kei
    "a_0BD5F227": "s_38FFB956_344x160",   # Chizuru
    "a_0BD63245": "s_38FFFD02_344x160",   # Common Ending 1
    "a_0BD66369": "s_3900351A_344x160",   # Common Ending 2
}
# girl: (Steam "Normal Ending" piece, Steam own-ending piece,
#        360 overlays for normal only / own only / both)
UNLIMITED = {
    "Meiya":   ("s_39038310", "s_3903DF7C", ("a_0BD9ADAB", "a_0BDA0C03", "a_0BDA6A47")),
    "Chizuru": ("s_39043BCE", "s_39048552", ("a_0BDACBD7", "a_0BDB1959", "a_0BDB664D")),
    "Miki":    ("s_3904CF12", "s_3905258E", ("a_0BDBB68D", "a_0BDC108F", "a_0BDC698F")),
    "Kei":     ("s_39057AFC", "s_3905B79A", ("a_0BDCC5DB", "a_0BDD074F", "a_0BDD476F")),
    "Mikoto":  ("s_3905F382", "s_390636FE", ("a_0BDD8ADB", "a_0BDDD2E7", "a_0BDE1AE1")),
}
YUUKO = ("a_0BDE6627", "s_39067AF2")
UNL = "_448x160"

TITLE = "s_38FD45A8_352x163"
HEADING = {EXTRA_PAGE: "s_38FD9AAE_241x59", UNLIMITED_PAGE: "s_39028EB0_241x59"}
COMPLETION = "s_38FDA81C_397x125"
# 360 boxes (x0, y0, x1, y1) holding each Japanese label, painted out with the plate
TITLE_BOX = (0, 0, 330, 175)
HEADING_BOX = {EXTRA_PAGE: (505, 292, 755, 358), UNLIMITED_PAGE: (515, 108, 766, 176)}
COMPLETION_BOX = (436, 506, 842, 642)
SLASH_BOX = (600, 570, 670, 625)          # the counter's "/" (kept from the 360 page)
BACK = ("a_140D0E69", (1145, 680, 1275, 750))   # finished save page: its Back pill, same place
CHANGE_PAGE = ((906, 688, 1141, 740), (952, 1130), "Change Page")


def _load(name: str, folder=SRC) -> np.ndarray:
    if not name.endswith(".png"):
        name += SIZE if folder is SRC or name in PLATE.values() else ".png"
    return rgba(folder / name)


def steam(name: str) -> np.ndarray:
    return _load(name if name.endswith(".png") else name + ".png", STEAM)


def best_offset(art: np.ndarray, target: np.ndarray, guess: tuple[int, int], radius: int = 24,
                use=None) -> tuple[int, int, float]:
    """(x, y, score): where art's opaque pixels best match target (RGBA, premultiplied on grey)."""
    def flat(a):
        al = a[..., 3:4] / 255
        return np.concatenate([a[..., :3] * al + 128 * (1 - al), a[..., 3:4]], axis=2)
    A, T = flat(art), flat(target)
    m = art[..., 3] >= 250 if use is None else use
    h, w = art.shape[:2]
    best = None
    for step, rad, centre in ((2, radius, guess), (1, 3, None)):
        cx, cy = centre if centre else best[:2]
        for dy in range(-rad, rad + 1, step):
            for dx in range(-rad, rad + 1, step):
                x, y = cx + dx, cy + dy
                if x < 0 or y < 0 or x + w > T.shape[1] or y + h > T.shape[0]:
                    continue
                s = float(np.abs(A[m] - T[y:y + h, x:x + w][m]).mean())
                if best is None or s < best[2]:
                    best = (x, y, s)
    return best


def bbox_guess(art: np.ndarray, target: np.ndarray) -> tuple[int, int]:
    ay, ax = np.nonzero(art[..., 3] > 0)
    ty, tx = np.nonzero(target[..., 3] > 0)
    return int(tx.min() - ax.min()), int(ty.min() - ay.min())


def chibi_mask(art: np.ndarray) -> np.ndarray:
    """Opaque pixels that are not the pink/white pill (the chibi), for alignment."""
    r, g, b, a = (art[..., i] for i in range(4))
    pill = (r > 200) & (np.abs(g - b) < 60) & (r - g > -5)      # white, pink fills, pink ink
    return (a >= 250) & ~pill


# ------------------------------------------------------------------ overlays
def overlays(log=print) -> dict[str, Image.Image]:
    out = {}
    blank = np.zeros((750, 1280, 4), np.float32)
    for name, piece in EXTRA.items():
        tgt, art = _load(name), steam(piece)
        x, y, s = best_offset(art, tgt, bbox_guess(art, tgt), use=chibi_mask(art))
        im = blank.copy()
        over(im, art, x, y)
        out[name] = to_image(im)
        log(f"  {name} <- {piece} at ({x},{y}) score {s:.1f}")
    for girl, (normal, own, names) in UNLIMITED.items():
        a_n, a_o = steam(normal + UNL), steam(own + UNL)
        tgt = _load(names[2])                        # both endings: both pills + chibi
        both = a_n.copy()
        over(both, a_o, 0, 0)
        x, y, s = best_offset(both, tgt, bbox_guess(both, tgt), use=chibi_mask(a_n) & chibi_mask(a_o))
        for name, arts in zip(names, ((a_n,), (a_o,), (a_n, a_o))):
            im = blank.copy()
            for a in arts:
                over(im, a, x, y)
            out[name] = to_image(im)
        log(f"  {girl}: {', '.join(names)} at ({x},{y}) score {s:.1f}")
    name, piece = YUUKO
    tgt, art = _load(name), steam(piece + UNL)
    x, y, s = best_offset(art, tgt, bbox_guess(art, tgt), use=chibi_mask(art))
    im = blank.copy()
    over(im, art, x, y)
    out[name] = to_image(im)
    log(f"  {name} <- {piece} at ({x},{y}) score {s:.1f}")
    return out


# ---------------------------------------------------------------- base pages
def _paint_out(page: np.ndarray, plate: np.ndarray, box) -> None:
    x0, y0, x1, y1 = box
    page[y0:y1, x0:x1] = plate[y0:y1, x0:x1]


def _place(page: np.ndarray, art: np.ndarray, box) -> tuple[int, int, float]:
    """Steam art where it best matches the Japanese label it replaces (frame, pill shape)."""
    x0, y0, x1, y1 = box
    guess = (round((x0 + x1 - art.shape[1]) / 2), round((y0 + y1 - art.shape[0]) / 2))
    return best_offset(art, page, guess, radius=30)


def base_page(name: str, log=print) -> Image.Image:
    import x360_menu_frames as MF
    import x360_menu_art as MA
    page, plate = _load(name), _load(PLATE[name], STEAM)
    orig = page.copy()
    title, heading, comp = steam(TITLE + ".png"), steam(HEADING[name] + ".png"), steam(COMPLETION + ".png")
    labels = [(TITLE_BOX, title), (HEADING_BOX[name], heading)]
    if name == EXTRA_PAGE:
        labels.append((COMPLETION_BOX, comp))
    placed = [(box, art, _place(orig, art, box)) for box, art in labels]   # positions from the Japanese page
    for box, art, (x, y, s) in placed:
        _paint_out(page, plate, box)
    for box, art, (x, y, s) in placed:
        over(page, art, x, y)
        log(f"  {name} label {box} at ({x},{y}) score {s:.1f}")
    if name == EXTRA_PAGE:                       # put the counter's "/" back on the new box fill
        x0, y0, x1, y1 = SLASH_BOX
        o, p = orig[y0:y1, x0:x1, :3], page[y0:y1, x0:x1, :3]
        ink = o.min(axis=(0, 1))                 # darkest slash colour
        t = np.clip((255 - o.mean(axis=2, keepdims=True)) / max(1.0, 255 - float(ink.mean())), 0, 1)
        page[y0:y1, x0:x1, :3] = p * (1 - t) + ink * t
    # button prompts: Back from the finished save page (identical pixels there), Change Page relabelled
    src, (bx0, by0, bx1, by1) = BACK
    page[by0:by1, bx0:bx1] = _load(src + SIZE, DST)[by0:by1, bx0:bx1]
    im = to_image(page)
    box, tb, text = CHANGE_PAGE
    MF.relabel_pill(im, box, text, text_box=tb, cap=MA.PILL_CAP + 2)
    return im


def render_all(log=print) -> dict[str, Image.Image]:
    out = overlays(log)
    for name in (EXTRA_PAGE, UNLIMITED_PAGE):
        out[name] = base_page(name, log)
    return {k + SIZE: v for k, v in out.items()}


if __name__ == "__main__":
    save_all(render_all())
