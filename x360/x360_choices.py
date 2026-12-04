#!/usr/bin/env python3
"""Dialogue choices: pull the English from Steam and locate them on the 360.

Steam (PC) stores each choice as an OM_AddSelecter object with the Japanese
UTF-16 string, followed by an OM_SetSelecterEx object with the English one,
in the same script record. The 360 has only the OM_AddSelecter objects, with
a cp932 CString (u8 count, or FF + u16). The choice text is not part of the
command memory layout (the command's target gap is the same whatever the
string length), so replacing it needs no target remapping.

x360_patch.py asks for x360_choice_map(); run by hand, this prints counts only.

    python x360_choices.py
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import csv
import glob
import os
import sys
from pathlib import Path

from rUGP.formats.rio.crsa import CrsaRebuildError, parse_unicode_string_at, read_crsa_record

STEAM = Path(os.environ.get("MUVLUV_STEAM", r"C:\Games\Steam\steamapps\common\Muv-Luv"))
AUDIT = repo.DATA / "overlay-local-audit.csv"   # Steam's script records (build step 2)
PLAIN = repo.PLAIN
MARK = b"\xff\xfe\xff"
ADD = b"OM_AddSelecter"


def _strings(p: bytes):
    out, i = [], p.find(MARK)
    while i >= 0:
        try:
            s = parse_unicode_string_at(p, i)
            out.append(s)
            i = p.find(MARK, s.end_offset)
        except (CrsaRebuildError, AssertionError, IndexError):
            i = p.find(MARK, i + 1)
    return out


def _is_en(t: str) -> bool:
    return bool(t) and all(ord(c) < 0x3000 for c in t)


def steam_choices() -> list[tuple[str, int, str, str]]:
    """[(record, position, jp, en)] in archive order."""
    csv.field_size_limit(10 ** 9)
    recs = {}
    with AUDIT.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            recs.setdefault(int(r["block_offset"]), r["logical_path"])
    out = []
    for off, name in sorted(recs.items()):
        p = read_crsa_record(STEAM / "muvluv16.rio.ruo1", off).plaintext
        if ADD not in p:
            continue
        ss = _strings(p)
        for a, b in zip(ss, ss[1:]):
            if not _is_en(a.text) and _is_en(b.text) and b.marker_offset - a.end_offset < 200:
                out.append((name, a.marker_offset, a.text, b.text))
    return out


def x360_slots(p: bytes, jps: set[bytes]) -> list[tuple[int, int, bytes]]:
    """[(count_pos, text_end, jp_bytes)] of the choice strings in one 360 record.

    The first use declares the class inline (FFFF ... "OM_AddSelecter" count
    text); later ones use its cached tag word (2 bytes, high byte >= 0x80)
    followed by the count and text. Only strings equal to a Steam choice count.
    """
    out = []
    d = p.find(ADD)
    while d >= 0 and p[d + len(ADD)] == ord("P"):     # OM_AddSelecterPicture: menu, not a choice
        d = p.find(ADD, d + 1)
    if d < 0:
        return out
    d += len(ADD)
    L = p[d]
    if p[d + 1:d + 1 + L] in jps:
        out.append((d, d + 1 + L, p[d + 1:d + 1 + L]))
    j = d + 1 + L
    while j < len(p) - 3:
        L2 = p[j + 2]
        if L2 and p[j + 1] >= 0x80 and p[j + 3:j + 3 + L2] in jps:
            out.append((j + 2, j + 3 + L2, p[j + 3:j + 3 + L2]))
            j += 3 + L2
        else:
            j += 1
    return out


_CHOICE_MAP: dict = {}


def x360_choice_map(plain_dir: Path = PLAIN) -> dict[str, list[tuple[int, int, bytes, str]]]:
    """{360 record file: [(count_pos, text_end, jp_bytes, english)]}.
    A 360 record is paired with the Steam record whose choice list is the same.
    Computed once per folder and run (the patcher and the system-text scan both ask);
    each caller gets its own copy of the dict and lists."""
    key = str(Path(plain_dir).resolve())
    if key not in _CHOICE_MAP:
        _CHOICE_MAP[key] = _x360_choice_map(plain_dir)
    return {k: list(v) for k, v in _CHOICE_MAP[key].items()}


def _x360_choice_map(plain_dir: Path) -> dict[str, list[tuple[int, int, bytes, str]]]:
    steam = {}
    for name, _, jp, en in steam_choices():
        steam.setdefault(name, []).append((jp, en))
    jps = {jp.encode("cp932") for v in steam.values() for jp, _ in v}
    out = {}
    for fn in sorted(glob.glob(str(Path(plain_dir) / "*"))):
        p = open(fn, "rb").read()
        if ADD not in p:
            continue
        slots = x360_slots(p, jps)
        if not slots:
            continue
        seq = [s[2].decode("cp932") for s in slots]
        m = [v for v in steam.values() if [jp for jp, _ in v] == seq]
        if not m:
            raise ValueError(f"{os.path.basename(fn)}: no Steam record with choices {seq}")
        out[os.path.basename(fn)] = [(c, e, jp, en) for (c, e, jp), (_, en) in zip(slots, m[0])]
    return out


def main() -> int:
    import argparse
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    m = x360_choice_map()
    print(f"360 dialogue choices with Steam English: {sum(map(len, m.values()))} in {len(m)} records")
    return 0


if __name__ == "__main__":
    sys.exit(main())
