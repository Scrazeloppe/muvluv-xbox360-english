#!/usr/bin/env python3
"""Find and export the images in the Muv-Luv 360 archives (Cr6Ti records).

The 360 build stores its pictures (backgrounds, menu screens, buttons, icons)
as Cr6Ti records, the same compressed format the PC build uses. Each record is
an object whose first bytes are object flags (e.g. 30 F3 45, 40 C0 45 instead of
the PC's 00 04 45), followed by the usual little-endian image header. Two
header variants occur:

    standard: payload length u32 at 0x20, pixel data at 0x2C (PC layout)
    short:    payload length u32 at 0x1F, pixel data at 0x2B (one byte fewer)

and both end with a 00 00 trailer. A candidate counts as an image only if the
strict AgeReVerse Cr6Ti decoder accepts it exactly (framing, every run, the
bitstream end and its zero padding), so false hits are rejected.

    python x360_images.py GAME_DIR OUT_DIR [--sheet]

writes OUT_DIR/<a|b>_<offset>_<w>x<h>.png (a = muvluv13.rio, b = .rio.002),
OUT_DIR/index.json, and with --sheet contact sheets OUT_DIR/sheet_NN.png.
Read-only on the game files. The images are game art: keep them private.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import argparse
import json
import mmap
import os
import sys
import time
from pathlib import Path

from rUGP.formats.images import cr6ti_decode as D

VOLUMES = {"a": "muvluv13.rio", "b": "muvluv13.rio.002"}
VARIANTS = {"standard": (0x20, 0x2C), "short": (0x1F, 0x2B)}


def to_pc_record(rec: bytes, variant: str) -> bytes:
    """The 360 record as a standard PC Cr6Ti record (magic 00 04 45)."""
    if variant == "short":
        rec = rec[:0x1F] + b"\x00" + rec[0x1F:]
    return b"\x00\x04\x45" + rec[3:]


def candidates(m: mmap.mmap):
    """Yield (offset, variant, extent) for plausible image headers."""
    pos, n = 0, len(m)
    while True:
        j = m.find(b"\x45\x00", pos)
        if j < 0:
            return
        pos = j + 1
        i = j - 2
        if i < 0 or i + 0x2C > n:
            continue
        h = m[i:i + 0x2C]
        if h[0x12] not in (2, 3):
            continue
        w, hh = h[6] | h[7] << 8, h[8] | h[9] << 8
        if not (1 <= w <= 4096 and 1 <= hh <= 4096):
            continue
        x = int.from_bytes(h[0xA:0xC], "little", signed=True)
        y = int.from_bytes(h[0xC:0xE], "little", signed=True)
        dw = (h[0xE] | h[0xF] << 8) or w
        dh = (h[0x10] | h[0x11] << 8) or hh
        if x < 0 or y < 0 or x + dw > w or y + dh > hh:
            continue
        for variant, (lo, start) in VARIANTS.items():
            L = int.from_bytes(h[lo:lo + 4], "little")
            if 0 < L < (64 << 20) and i + start + L + 2 <= n and m[i + start + L:i + start + L + 2] == b"\x00\x00":
                yield i, variant, start + L + 2
                break


def decode(m: mmap.mmap, off: int, variant: str, extent: int):
    return D.decode_standard_cr6ti_record(to_pc_record(m[off:off + extent], variant))


def contact_sheets(out: Path, index: list[dict], per_sheet: int = 48, cols: int = 6, cell: int = 300) -> int:
    from PIL import Image, ImageDraw
    pages = 0
    for p in range(0, len(index), per_sheet):
        chunk = index[p:p + per_sheet]
        rows = (len(chunk) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cell, rows * (cell + 20)), (40, 40, 40))
        draw = ImageDraw.Draw(sheet)
        for k, e in enumerate(chunk):
            im = Image.open(out / e["file"]).convert("RGBA")
            im.thumbnail((cell - 8, cell - 8))
            bg = Image.new("RGBA", im.size, (90, 90, 90, 255))
            bg.alpha_composite(im)
            cx, cy = (k % cols) * cell, (k // cols) * (cell + 20)
            sheet.paste(bg.convert("RGB"), (cx + 4, cy + 4))
            draw.text((cx + 4, cy + cell - 2), e["file"][:-4], fill=(230, 230, 230))
        pages += 1
        sheet.save(out / f"sheet_{pages:02d}.png")
    return pages


def _export_named(job):
    """Worker: decode the record a name points at (<tag>_<offset>_<w>x<h>.png)."""
    path, name, out = job
    off = int(name.split("_")[1], 16)
    with open(path, "rb") as f:
        m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        for variant, (lo, start) in VARIANTS.items():
            L = int.from_bytes(m[off + lo:off + lo + 4], "little")
            if 0 < L < (64 << 20) and m[off + start + L:off + start + L + 2] == b"\x00\x00":
                try:
                    r = decode(m, off, variant, start + L + 2)
                except Exception:      # noqa: BLE001 - try the other layout
                    continue
                D.write_png_rgba(Path(out) / name, r.header.width, r.header.height, r.rgba)
                return name, None
    return name, "no decodable record"


def export_only(volumes: dict, game: Path, out: Path, names: list[str]) -> None:
    """Decode just the named images (what the menu-art generators read), in parallel."""
    from concurrent.futures import ProcessPoolExecutor
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(game / volumes[n.split("_")[0]], n, out) for n in names if not (out / n).exists()]
    t0 = time.time()
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        bad = [r for r in ex.map(_export_named, jobs) if r[1]]
    if bad:
        raise SystemExit(f"could not decode: {bad[:5]}")
    print(f"{len(jobs)} images written ({len(names) - len(jobs)} already there) in {time.time() - t0:.0f}s")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("game", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--sheet", action="store_true", help="also write contact sheets")
    ap.add_argument("--volume", action="append", metavar="TAG=FILE",
                    help="archive to export instead of the two 360 volumes, e.g. s=muvluv16.rio "
                         "(Steam's main archive, exported as s_<offset>_<w>x<h>.png); repeatable")
    ap.add_argument("--only", nargs=2, metavar=("LIST", "KEY"),
                    help="export just the names listed under KEY in the JSON file LIST "
                         "(data/x360_menu_art_inputs.json: x360 / steam)")
    a = ap.parse_args()
    volumes = dict(v.split("=", 1) for v in a.volume) if a.volume else VOLUMES
    if a.only:
        export_only(volumes, a.game, a.out, json.loads(Path(a.only[0]).read_text(encoding="utf-8"))[a.only[1]])
        return 0
    a.out.mkdir(parents=True, exist_ok=True)
    index, bad, t0 = [], 0, time.time()
    for tag, vol in volumes.items():
        with open(a.game / vol, "rb") as f:
            m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            for off, variant, extent in list(candidates(m)):
                try:
                    r = decode(m, off, variant, extent)
                except Exception:          # noqa: BLE001 - not an image after all
                    bad += 1
                    continue
                hd = r.header
                name = f"{tag}_{off:08X}_{hd.width}x{hd.height}.png"
                if not (a.out / name).exists():
                    D.write_png_rgba(a.out / name, hd.width, hd.height, r.rgba)
                index.append(dict(file=name, volume=vol, offset=off, extent=extent, variant=variant,
                                  width=hd.width, height=hd.height, kind=hd.kind, depth=hd.depth))
                if len(index) % 50 == 0:
                    print(f"{len(index)} images, {bad} rejected, {time.time() - t0:.0f}s", flush=True)
    (a.out / "index.json").write_text(json.dumps(index, indent=1))
    print(f"{len(index)} images written ({bad} candidates rejected) in {time.time() - t0:.0f}s")
    if a.sheet:
        print(f"contact sheets: {contact_sheets(a.out, index)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
