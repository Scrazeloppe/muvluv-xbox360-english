#!/usr/bin/env python3
"""English Music page (title menu -> Jukebox), script record muvluv13.rio_E23D70.

The 360 page is one background (a_0B4A78D7) with the heading, every song title
and the three prompt pills drawn in, plus a pair of 320x48 images per song button:
plain (the title alone) and framed (the title in the yellow cursor frame). The
script places button k's images at its rectangle's (x - 3, y); BUTTONS below lists
them in script order. Steam's page is the same picture without any text
(s_16B78FE0), one 320x48 title image per song and one shared empty frame.

  background  the heading box and every song title are painted with Steam's plate,
              then Steam's "Jukebox" heading (s_3557C968) goes where it best
              matches the 360 heading, as on the Clear List, and each Steam title
              is drawn where the 360 drew its button's plain image. The 360's
              bottom-right picture stays (Steam's two extra songs there are not
              on the 360; their buttons are disabled and have no images).
  buttons     plain = the Steam title; framed = Steam's frame + the title.
  one song    has no Steam title image. Its English (CONSPIRACY below, our own) is
              built from the letters of Steam's title images, so it matches the
              other titles exactly.
  prompts     (A) Play, (X) Stop, (B) Back, with the same pill tool as the other
              pages (Back uses the save page's box, so it comes out the same).

Called from x360_menu_art.main(); writes into data/x360_image_edits.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import numpy as np
from PIL import Image, ImageFilter

from x360_art import SRC, STEAM, over, rgba, save_all, to_image

PAGE = "a_0B4A78D7_1280x750.png"
PLATE = "s_16B78FE0_1280x750.png"          # Steam's Music page without any text
HEADING = "s_3557C968_352x163.png"         # Steam "Jukebox" heading (hearts + word)
FRAME = "s_35582116_320x48.png"            # Steam's empty cursor frame
HEADING_BOX = (0, 0, 330, 175)             # the 360 heading and its hearts
HEADING_FADE = 20
BUTTON_DX = -3                             # where the script draws a button's images
OWN = "own"                                # a title we build ourselves (see CONSPIRACY)

# script order: (x, y) of the button rectangle, 360 plain image, 360 framed image,
# Steam title image (by archive offset). Ids only, no text.
BUTTONS = [
    ((159, 226), "a_0B503EEB", "a_0B5053B1", "s_45D91B76"),
    ((159, 266), "a_0B506AF7", "a_0B5077CF", "s_45D92808"),
    ((159, 306), "a_0B5088DF", "a_0B50A1CD", "s_45D9354E"),
    ((159, 346), "a_0B50BBDB", "a_0B50C8A3", "s_45D94B4E"),
    ((159, 386), "a_0B50D97D", "a_0B50DFA5", "s_45D955F2"),
    ((159, 426), "a_0B50EC5B", "a_0B50F5B5", "s_45D966AC"),
    ((159, 466), "a_0B5104B9", "a_0B510DDD", "s_45D96F2C"),
    ((159, 506), "a_0B511CF1", "a_0B5132D1", "s_45D97BCA"),
    ((159, 546), "a_0B514B79", "a_0B515DA9", "s_45D985D6"),
    ((159, 586), "a_0B5174E5", "a_0B518323", OWN),
    ((479, 146), "a_0B5195B3", "a_0B51A451", "s_45D9A2BC"),
    ((479, 186), "a_0B51B775", "a_0B51BE19", "s_45D9B730"),
    ((479, 226), "a_0B51CB15", "a_0B51D227", "s_45D9C67E"),
    ((479, 266), "a_0B51DF7B", "a_0B51F001", "s_45D9D65A"),
    ((479, 306), "a_0B520465", "a_0B52082B", "s_45D9F1FC"),
    ((479, 346), "a_0B5212D9", "a_0B521B8F", "s_45D9F9F6"),
    ((479, 386), "a_0B5229B1", "a_0B523095", "s_45DA022E"),
    ((479, 426), "a_0B523DD3", "a_0B5242D1", "s_45DA0EA2"),
    ((479, 466), "a_0B524E1B", "a_0B525441", "s_45DA1B48"),
    ((479, 506), "a_0B5260F7", "a_0B5266F7", "s_45DA2A32"),
    ((479, 546), "a_0B527389", "a_0B528191", "s_45DA3644"),
    ((479, 586), "a_0B529443", "a_0B529C3B", "s_45DA471C"),
    ((799, 146), "a_0B52AA75", "a_0B52BBFF", "s_45DA521A"),
    ((799, 186), "a_0B52D16D", "a_0B52D74D", "s_45DA6576"),
    ((799, 226), "a_0B52E3A7", "a_0B52EF77", "s_45DA6F08"),
    ((799, 266), "a_0B530009", "a_0B530D0B", "s_45DA7936"),
    ((799, 306), "a_0B531E9D", "a_0B532591", "s_45DA84C8"),
    ((799, 346), "a_0B533317", "a_0B5340CB", "s_45DA96DA"),
    ((799, 386), "a_0B53538F", "a_0B536553", "s_45DAA4C0"),
    ((799, 426), "a_0B5379EB", "a_0B5381C3", "s_45DAB526"),
]
BTN = "_320x48.png"

# Our English for the 360-only song: each letter is (Steam title image, index of
# that letter among the image's letters, counted left to right without spaces).
CONSPIRACY = [("s_45DA0EA2", 0), ("s_45DA0EA2", 1), ("s_45DA0EA2", 2),   # C o n
              ("s_45DA0EA2", 5),                                         # s
              ("s_45DA521A", 4), ("s_45DA521A", 5), ("s_45DA521A", 1),   # p i r
              ("s_45D91B76", 1), ("s_45D97BCA", 2),                      # a c
              ("s_45DA521A", 14)]                                        # y

PROMPTS = [((882, 688, 1012, 740), (925, 1001), "Play"),
           ((1012, 688, 1145, 740), (1057, 1134), "Stop"),
           ((1149, 688, 1266, 740), (1192, 1256), "Back")]      # = save page's Back pill
PINK = np.array([238, 70, 150], np.float32)
WHITE = np.array([254, 254, 254], np.float32)
OUTLINE = 6                                 # px around a letter's fill that belong to it
OUTLINE_R = 3.5                             # Steam's white outline width around the fill


def title_image(name: str) -> np.ndarray:
    return rgba(STEAM / (name + BTN))


# ------------------------------------------------------------ our own title
def _fill(a: np.ndarray) -> np.ndarray:
    """Pink-fill coverage 0..1 of a title image (white outline = 0)."""
    t = (WHITE[1] - a[..., 1]) / (WHITE[1] - PINK[1])
    return np.clip(t, 0, 1) * (a[..., 3] / 255)


def letters(a: np.ndarray) -> list[tuple[int, int, int, np.ndarray, np.ndarray]]:
    """Letters of a Steam title image, left to right: (x0, x1, lo, fill, alpha).
    x0..x1 are the letter's fill columns; fill/alpha are a full-height slice starting
    at column lo, holding only that letter: its own fill (and anti-aliased edge) and
    the outline around it, none of the neighbouring letters' pixels."""
    fill = _fill(a)
    cols = (fill > 0.5).any(axis=0)
    edges = np.diff(np.concatenate([[0], cols.astype(np.int8), [0]]))
    spans = list(zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]))
    out = []
    for x0, x1 in spans:
        core = np.zeros_like(fill)
        core[:, x0:x1] = fill[:, x0:x1] > 0.5
        own = fill * (_outline(core, 1.5) / 255)            # its fill plus the edge pixels
        alpha = np.minimum(a[..., 3], _outline(own, OUTLINE_R + 1))
        lo, hi = max(0, x0 - OUTLINE), min(a.shape[1], x1 + OUTLINE)
        out.append((int(x0), int(x1), int(lo), own[:, lo:hi], alpha[:, lo:hi]))
    return out


def _outline(F: np.ndarray, r: float = OUTLINE_R) -> np.ndarray:
    """Alpha of Steam's white outline around fill coverage F: a soft disc of radius r."""
    out = np.zeros_like(F)
    n = int(np.ceil(r))
    h, w = F.shape
    for dy in range(-n, n + 1):
        for dx in range(-n, n + 1):
            wgt = float(np.clip(r + 0.5 - np.hypot(dx, dy), 0, 1))
            if wgt <= 0:
                continue
            sh = np.zeros_like(F)
            sh[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] =                 F[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)]
            out = np.maximum(out, sh * wgt)
    return out * 255


def own_title() -> np.ndarray:
    """CONSPIRACY assembled from Steam letters, spaced and centred like Steam's titles."""
    cache = {name: letters(title_image(name)) for name, _ in CONSPIRACY}
    parts = [cache[name][k] for name, k in CONSPIRACY]

    def baseline(ls):                           # most common bottom row of the letters' fills
        rows = [int(np.nonzero((f > 0.5).any(axis=1))[0][-1]) for *_, f, _ in ls]
        return max(set(rows), key=rows.count)
    ref = baseline(cache[CONSPIRACY[0][0]])
    # each source title sits at its own height: shift its letters onto the first one's baseline
    parts = [(x0, x1, lo, np.roll(f, ref - baseline(cache[name]), axis=0),
              np.roll(al, ref - baseline(cache[name]), axis=0))
             for (name, _), (x0, x1, lo, f, al) in zip(CONSPIRACY, parts)]
    gaps = [b[0] - a[1] for ls in cache.values() for a, b in zip(ls, ls[1:]) if b[0] - a[1] < 6]
    gap = int(round(float(np.median(gaps))))
    width = sum(x1 - x0 for x0, x1, *_ in parts) + gap * (len(parts) - 1)
    centres = []
    for *_, sname in BUTTONS:
        if sname != OWN:
            xs = np.nonzero(title_image(sname)[..., 3].max(axis=0) > 0)[0]
            centres.append((xs[0] + xs[-1] + 1) / 2)
    x = int(round(float(np.median(centres)) - width / 2))
    h, w = 48, 320
    F, A = np.zeros((h, w), np.float32), np.zeros((h, w), np.float32)
    for x0, x1, lo, f, al in parts:
        at = x - (x0 - lo)                      # where the slice starts
        sl = slice(max(0, at), min(w, at + f.shape[1]))
        src = slice(sl.start - at, sl.stop - at)
        F[:, sl] = np.maximum(F[:, sl], f[:, src])
        A[:, sl] = np.maximum(A[:, sl], al[:, src])
        x += (x1 - x0) + gap
    A = np.maximum(A, _outline(F))           # mends outlines cut where letters were split
    rgb = WHITE * (1 - F[..., None]) + PINK * F[..., None]
    return np.concatenate([rgb, A[..., None]], axis=2)


# ------------------------------------------------------------ images
def title_of(steam: str) -> np.ndarray:
    return own_title() if steam == OWN else title_image(steam)


def buttons(log=print) -> dict[str, Image.Image]:
    frame = rgba(STEAM / FRAME)
    out = {}
    for (x, y), plain, framed, steam in BUTTONS:
        t = title_of(steam)
        out[plain + BTN] = to_image(t)
        f = frame.copy()
        over(f, t, 0, 0)
        out[framed + BTN] = to_image(f)
    log(f"  {len(BUTTONS)} song buttons (plain + framed)")
    return out


def page(log=print) -> Image.Image:
    import x360_clearlist as CL
    import x360_menu_frames as MF
    import x360_menu_art as MA
    pg = rgba(SRC / PAGE)
    plate = rgba(STEAM / PLATE)
    orig = pg.copy()
    # heading: plate in its box, fading back into the 360 page at the bottom/right edge
    head = rgba(STEAM / HEADING)
    hx, hy, hs = CL._place(orig, head, HEADING_BOX)
    x0, y0, x1, y1 = HEADING_BOX
    yy, xx = np.mgrid[y0:y1, x0:x1]
    wt = np.clip(np.minimum(y1 - 0.5 - yy, x1 - 0.5 - xx) / HEADING_FADE, 0, 1)
    p, q = pg[y0:y1, x0:x1], plate[y0:y1, x0:x1]
    wt = np.where(np.abs(p - q).max(axis=2) > 20, 1.0, wt)[..., None]
    pg[y0:y1, x0:x1] = q * wt + p * (1 - wt)
    # song titles: plate wherever a 360 plain button image has ink (plus its edge)
    ink = np.zeros(pg.shape[:2], np.uint8)
    for (x, y), plain, _, _ in BUTTONS:
        al = np.asarray(Image.open(SRC / (plain + BTN)).getchannel("A"))
        bx = x + BUTTON_DX
        ink[y:y + 48, bx:bx + 320] = np.maximum(ink[y:y + 48, bx:bx + 320], al)
    m = np.asarray(Image.fromarray((ink > 0).astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(5))
                   .filter(ImageFilter.GaussianBlur(1)), np.float32)[..., None] / 255
    pg = plate * m + pg * (1 - m)
    over(pg, head, hx, hy)
    log(f"  {PAGE}: heading at ({hx},{hy}) score {hs:.1f}")
    for (x, y), _, _, steam in BUTTONS:
        over(pg, title_of(steam), x + BUTTON_DX, y)
    im = to_image(pg)
    for box, tb, text in PROMPTS:
        MF.relabel_pill(im, box, text, text_box=tb, cap=MA.PILL_CAP + 2)
    return im


def render_all(log=print) -> dict[str, Image.Image]:
    out = buttons(log)
    out[PAGE] = page(log)
    return out


if __name__ == "__main__":
    save_all(render_all())
