#!/usr/bin/env python3
"""Extract Shift-JIS (cp932) length-prefixed strings from the decoded 360 records.

The 360 stores text as MFC-style CStrings: a count byte (FF xx xx / FF FF FF xxxxxxxx
for long ones), then that many BYTES of cp932 text. Dialogue looks like
【name】「...」 with control bytes 01/0A inside. This walks every decoded record
and keeps strings that decode cleanly and contain real Japanese.

    python x360_extract_text.py x360_plain --out x360_script.tsv

Output TSV columns: seq, record (file name), offset, kind, text (control codes
escaped as \\n, <01>, <02>...). kind = "dialogue" if it has 【 or 「 or >=4 kana,
otherwise "other". Prints stats at the end (no text). The TSV is copyrighted
game text: keep it private. Read-only on its inputs.
"""
import repo  # noqa: F401  (repository paths; rUGP on sys.path)
import argparse
import glob
import os
import re
import sys

KANA = re.compile("[ぁ-ゖァ-ヺ]")
OK_CTRL = {1, 2, 3, 5, 9, 10, 12, 13}


def decode_count(d, o):
    if o >= len(d):
        return None
    b = d[o]
    if b < 0xFF:
        return b, 1
    if o + 3 > len(d):
        return None
    m = int.from_bytes(d[o + 1:o + 3], "little")
    if m < 0xFFFF:
        return m, 3
    if o + 7 > len(d):
        return None
    return int.from_bytes(d[o + 3:o + 7], "little"), 7


def try_string(d, o):
    c = decode_count(d, o)
    if not c:
        return None
    n, k = c
    if n < 2 or n > 20000 or o + k + n > len(d):
        return None
    raw = d[o + k:o + k + n]
    try:
        t = raw.decode("cp932")
    except UnicodeDecodeError:
        return None
    for ch in t:
        if ord(ch) < 0x20 and ord(ch) not in OK_CTRL:
            return None
        if ch == "�":
            return None
    if not (len(KANA.findall(t)) >= 1 or "【" in t or "「" in t):
        return None
    return t, o + k + n


def esc(t):
    out = []
    for ch in t:
        if ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append(" ")
        elif ord(ch) < 0x20:
            out.append(f"<{ord(ch):02X}>")
        else:
            out.append(ch)
    return "".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--out", default=str(repo.DATA / "x360_script.tsv"))
    args = ap.parse_args()
    if os.path.exists(args.out):
        sys.exit(f"{args.out} exists; delete it or choose --out")
    files = sorted(glob.glob(os.path.join(args.folder, "*.bin")))
    seq = dialog = other = 0
    per = []
    with open(args.out, "w", encoding="utf-8", newline="") as fo:
        fo.write("seq\trecord\toffset\tkind\ttext\n")
        for p in files:
            d = open(p, "rb").read()
            i, nd = 0, 0
            while i < len(d):
                r = try_string(d, i)
                if r:
                    t, end = r
                    kind = "dialogue" if ("【" in t or "「" in t or len(KANA.findall(t)) >= 4) else "other"
                    seq += 1
                    if kind == "dialogue":
                        dialog += 1
                        nd += 1
                    else:
                        other += 1
                    fo.write(f"{seq}\t{os.path.basename(p)}\t0x{i:X}\t{kind}\t{esc(t)}\n")
                    i = end
                else:
                    i += 1
            per.append((nd, os.path.basename(p)))
    per.sort(reverse=True)
    print(f"{seq} strings ({dialog} dialogue-like, {other} other) from {len(files)} records")
    print(f"records with >=20 dialogue-like strings: {sum(1 for n, _ in per if n >= 20)}")
    print("top records by dialogue-like strings:")
    for n, f in per[:15]:
        print(f"  {n:6d}  {f}")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
