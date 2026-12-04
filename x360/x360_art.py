#!/usr/bin/env python3
"""Shared by the menu art (x360_menu_art.py) and its page generators.

Folders: SRC holds the 360 image exports, STEAM the Steam ones (both written by
x360_images.py in build step 4), DST the finished English images that
x360_imgpatch.py puts into the game.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths)

from pathlib import Path

import numpy as np
from PIL import Image

SRC = repo.OUTPUT / "x360_images"
STEAM = repo.OUTPUT / "steam_images"
DST = repo.DATA / "x360_image_edits"


def rgba(im: Image.Image | Path | str) -> np.ndarray:
    """An image (or the image file at a path) as a float32 RGBA array."""
    if not isinstance(im, Image.Image):
        im = Image.open(im)
    return np.asarray(im.convert("RGBA")).astype(np.float32)


def to_image(a: np.ndarray) -> Image.Image:
    """A float RGBA array back to an image (rounded, clipped to 0..255)."""
    return Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8), "RGBA").copy()


def over(dst: np.ndarray, src: np.ndarray, x: int, y: int) -> None:
    """Porter-Duff 'over' of src onto dst at (x, y), in place (straight alpha)."""
    h, w = src.shape[:2]
    d = dst[y:y + h, x:x + w]
    sa, da = src[..., 3:4] / 255, d[..., 3:4] / 255
    oa = sa + da * (1 - sa)
    rgb = np.where(oa > 0, (src[..., :3] * sa + d[..., :3] * da * (1 - sa)) / np.maximum(oa, 1e-6), 0)
    d[..., :3], d[..., 3:4] = rgb, oa * 255


def save_all(images: dict[str, Image.Image]) -> int:
    """Write a generator's images ({file name: image}) into DST; returns how many."""
    DST.mkdir(parents=True, exist_ok=True)
    for name, im in images.items():
        im.save(DST / name)
    return len(images)
