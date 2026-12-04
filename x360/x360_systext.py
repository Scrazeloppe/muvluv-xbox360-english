#!/usr/bin/env python3
"""System / menu text of the Muv-Luv 360 scripts (not dialogue, not choices).

Save/load/delete confirmations, storage-device messages, dialog buttons,
chapter titles for the save slots and similar strings are cp932 CStrings passed
as constant arguments to object methods (count byte, or FF + u16 count, usually
after a 0x09 type byte). Unlike message text they are not copied into command
memory: the containing command's mem_size does not depend on their length (e.g.
32 bytes for strings of 9..180 bytes), so they can be resized like the dialogue
choices: only the bytes move, no target remap.

Which strings are replaced, and with what, is listed in x360_systext.tsv by place:
record, offset of the count byte, sha256 of the original string's bytes (count
included) and the English (a template, see x360_textref.py: Steam's English is
read from the player's copy, 360-only strings are our own English). No Japanese.

    python x360_systext.py            list every system string (untranslated ones first)
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import os
import sys
from collections import defaultdict
from pathlib import Path

import x360_vm_stream as V

TSV = repo.DATA / "x360_systext.tsv"
SYMBOLS = set("…―‥・〜～×○●◎△▲▽▼□■◆◇★☆※→←↑↓")


def _ok_char(ch: str) -> bool:
    o = ord(ch)
    return (0x20 <= o < 0x7F or ch in "\r\n" or 0x3000 <= o <= 0x30FF
            or 0x4E00 <= o <= 0x9FFF or 0xFF01 <= o <= 0xFF5E or ch in SYMBOLS)


def _jp(ch: str) -> bool:
    return 0x3040 <= ord(ch) <= 0x30FF or 0x4E00 <= ord(ch) <= 0x9FFF


def _is_dialogue(s: str) -> bool:
    return s.startswith(("【", "「", "（")) or "\x01" in s or "\x03" in s


def _candidates(p: bytes, skip: set[int]):
    out = []
    for i in range(len(p) - 2):
        if i in skip:
            continue
        n = p[i]
        if n == 0xFF:
            L, t = p[i + 1] | p[i + 2] << 8, i + 3
        else:
            L, t = n, i + 1
        if not 2 <= L < 2000 or t + L > len(p):
            continue
        try:
            s = p[t:t + L].decode("cp932")
        except UnicodeDecodeError:
            continue
        if (all(_ok_char(c) for c in s) and sum(_jp(c) for c in s) >= 2
                and not s.startswith(("$", "-OM_", "OM_"))):
            out.append((i, t + L, s))
    return out


def scan_record(p: bytes, skip: set[int]) -> list[tuple[int, int, str]]:
    """[(count_pos, text_end, text)] without overlaps, longest string first."""
    chosen, used = [], []
    for i, e, s in sorted(_candidates(p, skip), key=lambda x: -(x[1] - x[0])):
        if any(i < ue and us < e for us, ue in used):
            continue
        chosen.append((i, e, s))
        used.append((i, e))
    return sorted(chosen)


def scan(plain_dir: Path) -> dict[str, list[tuple[int, int, str]]]:
    import x360_choices as CH
    choices = CH.x360_choice_map(plain_dir)
    out = {}
    for fn in sorted(os.listdir(plain_dir)):
        p = (plain_dir / fn).read_bytes()
        try:
            rec = V.parse_record(p)
        except Exception:                      # noqa: BLE001 - non-script records
            continue
        skip = set()
        for m in V.message_texts(p, rec):
            skip.update(range(m.count_pos, m.text_end))
        for c, e, _, _ in choices.get(fn, ()):
            skip.update(range(c, e))
        found = [x for x in scan_record(p, skip) if not _is_dialogue(x[2])]
        if found:
            out[fn] = found
    return out


def _escape(s: str) -> str:
    return s.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")


def _string_at(p: bytes, c: int) -> int:
    """End of the CString whose count byte is at c (count, or FF + u16 count)."""
    if p[c] == 0xFF:
        return c + 3 + (p[c + 1] | p[c + 2] << 8)
    return c + 1 + p[c]


def load_table(path: Path = TSV) -> dict[tuple[str, int], tuple[str, str]]:
    """{(record, offset): (sha256, en template)}"""
    import x360_textref as TR
    if not path.exists():
        return {}
    return {(r["record"], int(r["offset"], 16)): (r["sha256"], r["en"]) for r in TR.read_table(path)}


def systext_map(plain_dir: Path) -> dict[str, list[tuple[int, int, str, str]]]:
    """{record: [(count_pos, text_end, jp, en)]} for the places x360_systext.tsv lists.
    Each place's original bytes must match its checksum."""
    import x360_textref as TR
    out = defaultdict(list)
    skip = set(filter(None, os.environ.get("MUVLUV_SYSTEXT_SKIP", "").split(",")))
    plains: dict = {}
    for (fn, c), (sha, template) in sorted(load_table().items()):
        if fn in skip:          # diagnostic: leave this record's system strings untouched
            continue
        if fn not in plains:
            plains[fn] = (Path(plain_dir) / fn).read_bytes()
        p = plains[fn]
        e = _string_at(p, c)
        if TR.sha256(p[c:e]) != sha:
            raise SystemExit(f"x360_systext.tsv: {fn} @0x{c:X} is not the expected string "
                             "(a different version of the 360 game files?)")
        jp = p[c + (3 if p[c] == 0xFF else 1):e].decode("cp932")   # the original, for the checks
        out[fn].append((c, e, jp, TR.resolve(template)))
    return dict(out)


def main() -> int:
    """Every system string found by the scan, and whether the table replaces it."""
    sys.stdout.reconfigure(encoding="utf-8")
    table = load_table()
    rows = [(fn, c, s) for fn, items in scan(repo.PLAIN).items() for c, e, s in items]
    rows.sort(key=lambda r: ((r[0], r[1]) in table, r[0], r[1]))
    for fn, c, s in rows:
        print(f"{'ok ' if (fn, c) in table else '-- '} {fn}@0x{c:X}  {_escape(s)[:100]}")
    print(f"{len(rows)} strings, {sum((fn, c) in table for fn, c, _ in rows)} replaced")
    return 0


if __name__ == "__main__":
    sys.exit(main())
