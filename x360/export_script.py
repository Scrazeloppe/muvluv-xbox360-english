#!/usr/bin/env python3
"""Turn overlay-local-audit.csv (from AgeReVerse's extract_crsa_text) into
readable script files. Runs entirely on your machine.

Usage:
    python export_script.py overlay-local-audit.csv
    python export_script.py overlay-local-audit.csv --codes tags --prefix mygame

Writes, next to the CSV (nothing is modified):
    <prefix>_en.txt     English lines, one per row, grouped by script record
    <prefix>_jp.txt     Japanese lines, same layout
    <prefix>_pairs.tsv  seq, record, jp, en  (tabs/newlines escaped)
    <prefix>_pairs.json full data incl. raw text with control codes and stable ids

--codes strip (default): drop the engine control codes in the .txt/.tsv files
--codes tags           : show them as <01>, <03> ... so you can see them
Raw text with the real control characters is always kept in the JSON.

The output contains the game's copyrighted text. Keep it private.
"""
import repo  # noqa: F401  (repository paths; rUGP on sys.path)
import argparse
import csv
import json
import sys
from pathlib import Path

csv.field_size_limit(10**9)


def render(text, mode):
    out = []
    for ch in text:
        o = ord(ch)
        if ch == "\n":
            out.append("\\n")
        elif o < 0x20:
            if mode == "tags":
                out.append(f"<{o:02X}>")
        else:
            out.append(ch)
    return "".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv_path", type=Path)
    ap.add_argument("--prefix", default="script")
    ap.add_argument("--codes", choices=["strip", "tags"], default="strip")
    ap.add_argument("--pairs-only", action="store_true",
                    help="keep only rows that have both Japanese and English")
    args = ap.parse_args()

    out_dir = args.csv_path.resolve().parent
    paths = {k: out_dir / f"{args.prefix}_{k}" for k in ("en.txt", "jp.txt", "pairs.tsv", "pairs.json")}
    for p in paths.values():
        if p.exists():
            sys.exit(f"{p.name} already exists; delete it or use --prefix")

    with args.csv_path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    records, data = [], []
    last = None
    n = 0
    with paths["en.txt"].open("w", encoding="utf-8") as fen, \
         paths["jp.txt"].open("w", encoding="utf-8") as fjp, \
         paths["pairs.tsv"].open("w", encoding="utf-8", newline="") as ftsv:
        ftsv.write("seq\trecord\tjp\ten\n")
        for r in rows:
            jp_raw, en_raw = r["source_text"], r["existing_translation_text"]
            if not jp_raw and not en_raw:
                continue
            if args.pairs_only and not (jp_raw and en_raw):
                continue
            n += 1
            rec = r["logical_path"]
            jp, en = render(jp_raw, args.codes), render(en_raw, args.codes)
            if rec != last:
                head = f"=== record {rec} ===\n"
                fen.write(head)
                fjp.write(head)
                last = rec
                records.append(rec)
            fen.write(en + "\n")
            fjp.write(jp + "\n")
            ftsv.write(f"{n}\t{rec}\t{jp.replace(chr(9), ' ')}\t{en.replace(chr(9), ' ')}\n")
            data.append({"seq": n, "id": r["stable_id"], "record": rec,
                         "kind": r["slot_kind"], "jp_raw": jp_raw, "en_raw": en_raw,
                         "jp": jp, "en": en})
    paths["pairs.json"].write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    both = sum(1 for d in data if d["jp"] and d["en"])
    print(f"{n} rows exported from {len(records)} records ({both} with both languages)")
    for p in paths.values():
        print("wrote", p.name)


if __name__ == "__main__":
    main()
