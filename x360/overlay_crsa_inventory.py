#!/usr/bin/env python3
"""Make an inventory JSON for extract_crsa_text.py from a .ruo overlay.

The ICI catalog only knows 55 CRsa objects (tiny stubs). The overlay replaces
many more objects, and some of its records start with the CRsa header bytes.
This script lists those records as pseudo-catalog nodes pointing INTO the
overlay file, so the extractor can try to read them.

Run from the AgeReVerse-main folder:

    python overlay_crsa_inventory.py --ruo "C:\\...\\muvluv16.rio.ruo1" --output overlay-crsa-catalog.json

Read-only on the overlay. UNTESTED on the real file.
"""
import repo  # noqa: F401  (repository paths; rUGP on sys.path)
import argparse
import json
import sys
from pathlib import Path

from rUGP.formats.rio.crypto import decode_extent_offset, decode_extent_size
from rUGP.formats.rio.ruo import read_footer

CRSA_PREFIX = bytes([0x00, 0x05, 0x6E, 0x03, 0x01])
VOLUME_NAME = "muvluv16-overlay"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ruo", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--unit-size", type=int, default=2)
    args = ap.parse_args()
    if args.output.exists():
        sys.exit(f"{args.output} already exists; choose a new file name")

    _, redirects = read_footer(args.ruo, args.unit_size)
    nodes, sizes, other = [], [], 0
    with args.ruo.open("rb") as f:
        for r in redirects:
            src = decode_extent_offset(r.source_raw_offset, args.unit_size)
            dst = decode_extent_offset(r.ruo_raw_offset, args.unit_size)
            size = decode_extent_size(r.replacement_raw_size)
            f.seek(dst)
            if f.read(len(CRSA_PREFIX)) != CRSA_PREFIX:
                other += 1
                continue
            sizes.append(size)
            nodes.append({
                "class": "CRsa",
                "kind": "script",
                "logical_path": f"overlay/{src:#010x}",
                "volume": VOLUME_NAME,
                "volume_offset": dst,
                "global_offset": dst,
                "extent": size,
            })
    doc = {"schema": "muvluv-rugp-rio-inventory/v1", "nodes": nodes}
    args.output.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    sizes.sort(reverse=True)
    print(f"{len(redirects)} redirects: {len(nodes)} start like CRsa, {other} do not")
    print(f"CRsa-like total bytes: {sum(sizes)}")
    print("largest 10 sizes:", [hex(s) for s in sizes[:10]])
    print(f"saved {args.output}; volume name to bind: {VOLUME_NAME}")


if __name__ == "__main__":
    main()
