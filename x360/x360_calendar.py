#!/usr/bin/env python3
"""English calendar date cards ("Sunday, October 21st") from the Steam art.

The 360 shows a 1024x600 date card (date over a blurred heart) at each new day,
61 of them from 10/21 to 12/23. Steam ships the same cards twice: the original
Japanese set and the English set, both in date order (10/21 .. 1/3).

Pairing is done by pixels, not by order: each 360 card is identical to one
Steam Japanese card (the same art), and the English card is the one at the same
position in the English set. A card must match exactly, and the matches must
run in date order, or the build stops.

Called from x360_menu_art.main(); writes into data/x360_image_edits.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import numpy as np
from PIL import Image

from x360_art import SRC, STEAM

SIZE = "_1024x600.png"
# first and last card (10/21 and 1/3) of each Steam set
EN_SET, JP_SET, DAYS = ("s_0216738E", "s_02A62A36"), ("s_30FD688A", "s_318CF75A"), 75
TEXT = (60, 170, 980, 340)                                     # the date line (the heart is shared)


def _key(path) -> np.ndarray:
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    bg.alpha_composite(im)
    return np.asarray(bg.convert("RGB").crop(TEXT)).astype(np.int16)


def _steam_sets() -> tuple[list[str], list[str]]:
    names = sorted(p.name for p in STEAM.glob("s_*" + SIZE))
    sets = []
    for first, last in (EN_SET, JP_SET):
        sub = names[names.index(first + SIZE):names.index(last + SIZE) + 1]
        if len(sub) != DAYS:
            raise AssertionError(f"Steam set {first}..{last}: {len(sub)} cards, expected {DAYS}")
        sets.append(sub)
    return sets[0], sets[1]


def pairs(log=print) -> list[tuple[str, str]]:
    """(360 card, Steam English card) for every 360 date card."""
    en, jp = _steam_sets()
    jp_keys = [_key(STEAM / n) for n in jp]
    out, last = [], -1
    for p in sorted(SRC.glob("a_*" + SIZE)):
        k = _key(p)
        diffs = [float(np.abs(k - j).mean()) for j in jp_keys]
        i = int(np.argmin(diffs))
        if diffs[i] > 0.5:
            continue                                   # not a date card (maps, title card, ...)
        if i <= last:
            raise AssertionError(f"{p.name}: date out of order")
        last = i
        out.append((p.name, en[i]))
        log(f"  {p.name} <- {en[i]} (day {i})")
    if len(out) != 61:
        raise AssertionError(f"expected 61 date cards, found {len(out)}")
    return out


def render_all(log=print) -> dict[str, Image.Image]:
    return {x: Image.open(STEAM / s).convert("RGBA") for x, s in pairs(log)}


if __name__ == "__main__":
    pairs()
