#!/usr/bin/env python3
"""AgeReVerse's extract_crsa_text (local output only), spread over the CPU cores.

    python x360/steam_text_parallel.py --inventory <catalog.json> --volume NAME=PATH
        --game-id muvluv --local-output <audit.csv>

The same CSV, byte for byte, as
    python -m rUGP.tools.text.extract_crsa_text ... --local-output <audit.csv> --force
AgeReVerse's own build_rows() does all the work, unchanged: each worker runs it on
a contiguous slice of the (sorted) record list, and the slices' rows are joined in
order, so the rows come out in the order one build_rows() call gives them.
"""
from __future__ import annotations
import repo  # noqa: F401  (rUGP on sys.path)

import argparse
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from rUGP.tools.text import extract_crsa_text as X


def _sort_key(node):
    # build_rows() sorts its CRsa nodes this way
    return (str(node.get("volume", "")), int(node.get("volume_offset", -1)), str(node.get("logical_path", "")))


def _rows(job):
    nodes, volumes, game_id = job
    local, _template, warnings, n = X.build_rows({"nodes": nodes}, volumes, game_id=game_id)
    return local, warnings, n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inventory", required=True, type=Path)
    ap.add_argument("--volume", action="append", required=True)
    ap.add_argument("--game-id", required=True)
    ap.add_argument("--local-output", required=True, type=Path)
    a = ap.parse_args()
    volumes = X._parse_volume_bindings(a.volume)
    if a.local_output.resolve() in {a.inventory.resolve(), *volumes.values()}:
        raise SystemExit("the output must not overwrite an input")
    nodes = sorted((n for n in X._load_inventory(a.inventory.resolve())["nodes"] if n.get("class") == "CRsa"),
                   key=_sort_key)
    workers = max(1, min(len(nodes), (os.cpu_count() or 2) - 1))
    # small slices so a few large records don't leave the other cores idle
    step = max(1, -(-len(nodes) // (workers * 4)))
    jobs = [(nodes[i:i + step], volumes, a.game_id) for i in range(0, len(nodes), step)]
    with ProcessPoolExecutor(workers) as ex:
        parts = list(ex.map(_rows, jobs))
    rows = [r for local, _, _ in parts for r in local]
    ids = [r["stable_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate extracted stable_id across records")
    warnings = [w for _, ws, _ in parts for w in ws]
    X._atomic_write(a.local_output.resolve(), X._csv_bytes(X.LOCAL_COLUMNS, rows, bom=True))
    print(f"records {sum(n for _, _, n in parts)}; text slots {len(rows)}; warnings {len(warnings)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
