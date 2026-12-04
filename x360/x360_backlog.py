#!/usr/bin/env python3
"""English backlog pages: Extra (pink, a_002FE0DF) and Unlimited (blue, a_0031EDA3).

Extra
  title    the 360 "Backlog" title sits on the white bubble beside the heart: its pixels are
           filled from the surrounding white (diffusion) and Steam's "Backlog"
           (s_0322E942) is placed over the same spot at its native size, like the
           Steam title art on the Options / Load / Save pages.
  prompts  (A) play voice -> "Play Voice" and (B) back -> "Back", made with the same
           pill tool and the same boxes as the save page's Delete / Back pills
           (the pills are the same art in the same place, so Back is identical).
Unlimited
  title    already English ("BACK LOG").
  prompts  (B) Back is the options page's finished panel (identical pixels there);
           (A) "Play Voice" is drawn like the other blue prompts.

Called from x360_menu_art.main(); writes into data/x360_image_edits.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import numpy as np
from PIL import Image

import x360_menu_frames as MF
from x360_art import SRC, STEAM, rgba, save_all, to_image

PINK = "a_002FE0DF_1280x750.png"
BLUE = "a_0031EDA3_1280x750.png"
TITLE_ART = "s_0322E942_190x54.png"
TITLE_BOX = (66, 91, 236, 130)          # the 360 "Backlog" title and its glow, up to the pink panel (x 236, y 91)
PINK_PROMPTS = [((936, 688, 1141, 740), (980, 1130), "Play Voice"),   # = save page's Delete pill
                ((1149, 688, 1266, 740), (1192, 1256), "Back")]       # = save page's Back pill


def pink(log=print) -> Image.Image:
    import x360_menu_art as MA
    im = Image.open(SRC / PINK).convert("RGBA")
    a = np.asarray(im).astype(int)
    x0, y0, x1, y1 = TITLE_BOX
    sub = a[y0:y1, x0:x1, :3]
    word = sub.min(axis=2) < 246                       # anything not white: letters, outline, glow
    mask = np.zeros(a.shape[:2], bool)
    mask[y0:y1, x0:x1] = word
    mask_im = Image.fromarray((mask * 255).astype(np.uint8)).filter(__import__("PIL.ImageFilter", fromlist=["x"]).MaxFilter(3))
    MF.inpaint(im, mask_im, iters=600)
    art = Image.open(STEAM / TITLE_ART).convert("RGBA")
    art = art.crop(art.getbbox())
    jys, jxs = np.nonzero(word)
    s = 1.0                                             # Steam's native size, like the other page titles
    cx = x0 + (jxs.min() + jxs.max()) / 2
    cy = y0 + (jys.min() + jys.max()) / 2
    im.alpha_composite(art, (round(cx - art.width / 2), round(cy - art.height / 2)))
    log(f"  {PINK}: title 'Backlog' at scale {s:.2f}")
    for box, tb, text in PINK_PROMPTS:
        MF.relabel_pill(im, box, text, text_box=tb, cap=MA.PILL_CAP + 2)
    return im


def blue(log=print) -> Image.Image:
    import x360_options_blue as OB
    a = rgba(SRC / BLUE)
    opts = OB.render_all(log=lambda *_: None)[OB.PAGE]
    o = rgba(opts)
    x0, y0, x1, y1 = OB.BACK_PANEL
    orig_opts = rgba(SRC / OB.PAGE)
    if np.abs(a[y0:y1, x0:x1] - orig_opts[y0:y1, x0:x1]).max() > 2:
        raise AssertionError(f"{BLUE}: (B) panel differs from the options page's")
    a[y0:y1, x0:x1] = o[y0:y1, x0:x1]
    for (bx0, by0, bx1, by1), tx, right, text in BLUE_PROMPTS:
        sx0, sy0, sx1, sy1 = OB._ink_span(a, (tx, by0 + 12, right - 12, by1 - 12), pad=3)
        OB._erase_rows(a, sy0, sy1, sx0, sx1)
        art = OB.word_art(text)
        sc = min(OB.WORD_SCALE, (right - tx) / art.width)
        im = to_image(a)
        im.alpha_composite(OB._scale(art, sc), (tx, round((by0 + by1) / 2 - OB.TEXT_MID * sc)))
        a = rgba(im)
        log(f"  {BLUE}: {text} at scale {sc:.2f}")
    return to_image(a)


BLUE_PROMPTS = [((920, 685, 1128, 738), 974, 1114, "Play Voice")]


def render_all(log=print) -> dict[str, Image.Image]:
    return {PINK: pink(log), BLUE: blue(log)}


if __name__ == "__main__":
    save_all(render_all())
