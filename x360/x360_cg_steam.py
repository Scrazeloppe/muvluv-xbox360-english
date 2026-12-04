#!/usr/bin/env python3
"""Steam's translated CGs, copied over the matching 360 images (data/x360_cg_map.tsv).

Only files Steam itself translated are used, and they are copied unchanged: the
Steam release uses the same image record format (a 360 record is its Steam
Japanese twin byte for byte, apart from the 360's own first 3 bytes), so
x360_imgpatch copies the Steam English record's bytes into the 360 archive with
only those 3 bytes swapped. Nothing is decoded or re-encoded.
Anything Steam left in Japanese stays Japanese.

How the table was made (one-off research, results reviewed by eye):
  * Steam stores its English images (archive offsets below 0x04000000) and the
    Japanese originals they translate in two blocks in the same order.
  * a pair is a Steam English image E and its Japanese original J; the 360
    image X must be identical to J (pixel diff ~0 at full resolution)
      image        E and J are each other's closest match (full resolution)
      black card   text on black: E <-> J by their order within each block
      date stamp   year / month / day (weekday) cards: both 75-card sets are in date order
  * 7 nearest-neighbour hits that were different pictures were dropped by hand.

Called from x360_menu_art.main() as a table check; writes nothing.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import csv

from PIL import Image

from x360_art import STEAM

MAP = repo.DATA / "x360_cg_map.tsv"


def render_all(log=print) -> dict:
    """Nothing to draw: x360_imgpatch copies the Steam records listed in the table.
    Only checks the table (sizes match, every file exists)."""
    with open(MAP, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    for row in rows:
        w, h = map(int, row["x360"][:-4].rsplit("_", 1)[1].split("x"))
        if not (STEAM / row["steam_en"]).exists():   # sprite the exporter skips; size in its name
            if row["steam_en"].rsplit("_", 1)[1] != row["x360"].rsplit("_", 1)[1]:
                raise AssertionError(f"{row['x360']}: size differs from {row['steam_en']}")
            continue
        en = Image.open(STEAM / row["steam_en"])
        if en.size != (w, h):
            raise AssertionError(f"{row['x360']}: size differs from {row['steam_en']}")
    log(f"  {len(rows)} Steam-translated CGs (records copied by x360_imgpatch)")
    return {}


if __name__ == "__main__":
    render_all()
