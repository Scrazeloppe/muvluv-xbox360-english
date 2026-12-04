#!/usr/bin/env python3
"""Find and decode EVERY CRsa-style record in the Xbox 360 .rio volumes.

The 360 header is 12 bytes: 3 varying bytes, then 6E 03 01 00 00, 4 more bytes,
then the encrypted block (same RIO_KEY and checksums as Steam; verified on 40/40
records). This scans whole volumes, so it also finds records the catalog omits.

Run from the AgeReVerse-main folder:

    python x360_dump_crsa.py "...\\muvluv13.rio" "...\\muvluv13.rio.002" --out x360_plain

Writes decoded records to <out>/<volume>_<offset>.bin and prints a table with
size and how many Japanese characters (UTF-16LE) / Shift-JIS-looking runs each
contains. The .bin files hold copyrighted game data: keep them private.
Read-only on the game files.
"""
import repo  # noqa: F401  (repository paths; rUGP on sys.path)
import argparse
import os
import re
import sys

from rUGP.formats.rio import crsa

SIG = bytes.fromhex("6e 03 01 00 00")
HEADER = 12
PREFIX = 3
CHUNK = 64 * 1024 * 1024
JP16 = re.compile(rb"(?:[\x00-\xff][\x30\x4e-\x9f]){3,}")  # kana/CJK as UTF-16LE (loose)


def hits(path):
    last = -1
    with open(path, "rb") as f:
        pos, tail = 0, b""
        while True:
            buf = f.read(CHUNK)
            if not buf:
                break
            data = tail + buf
            base = pos - len(tail)
            i = 0
            while True:
                j = data.find(SIG, i)
                if j < 0:
                    break
                if base + j > last:
                    last = base + j
                    yield last
                i = j + 1
            tail = data[-(len(SIG) - 1):]
            pos += len(buf)


def jp_count(plain):
    n = 0
    for a in (0, 1):
        s = plain[a:len(plain) - ((len(plain) - a) % 2)]
        t = s.decode("utf-16le", "ignore")
        n = max(n, sum(1 for c in t if "぀" <= c <= "ヿ" or "一" <= c <= "鿿"))
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("volumes", nargs="+")
    ap.add_argument("--out", default=str(repo.PLAIN))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    rows, bad = [], 0
    for vol in args.volumes:
        name = os.path.basename(vol)
        with open(vol, "rb") as f:
            for h in hits(vol):
                rec = h - PREFIX
                if rec < 0:
                    continue
                f.seek(rec + HEADER)
                enc = f.read(8)
                try:
                    size = crsa.decode_encrypted_header(enc)
                    if not 0 < size < 64 * 1024 * 1024:
                        raise ValueError("size")
                    f.seek(rec + HEADER)
                    data = f.read(crsa.crsa_encrypted_storage_size(size))
                    plain, _, _ = crsa.decode_crsa_encrypted(data)
                except Exception:
                    bad += 1
                    continue
                path = os.path.join(args.out, f"{name}_{rec:X}.bin")
                with open(path, "wb") as o:
                    o.write(plain)
                rows.append((name, rec, len(plain), jp_count(plain)))
    rows.sort(key=lambda r: -r[3])
    print(f"decoded {len(rows)} records ({bad} signature hits did not decode)")
    print("volume | offset | bytes | japanese chars (utf-16le)")
    for r in rows[:60]:
        print(f"{r[0]} | 0x{r[1]:X} | {r[2]} | {r[3]}")
    tot = sum(r[3] for r in rows)
    print(f"\ntotal records {len(rows)}, total bytes {sum(r[2] for r in rows)}, total JP chars {tot}")
    print(f"records with >=50 JP chars: {sum(1 for r in rows if r[3] >= 50)}")


if __name__ == "__main__":
    sys.exit(main())
