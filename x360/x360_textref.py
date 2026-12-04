#!/usr/bin/env python3
"""English for strings located by place (record, offset, checksum), with no game
text in the repository.

The tables (data/x360_systext.tsv, x360_theater.tsv, x360_manual.tsv) have the
columns record, offset, sha256, en:
  record   the 360 script record (data/x360_plain/<record>)
  offset   where the original string starts in it (hex)
  sha256   checksum of the original string's bytes there; a different game file
           stops the build instead of writing English in the wrong place
  en       the English, as a template:
             literal text, with \\\\ \\t \\r \\n \\{ \\} escaped: English we wrote
             ourselves for Xbox 360-only text (theater scenes, 360 system messages)
             {<Steam slot id>[a:b]}: characters a..b of that Steam text slot's
             English, read at build time from the player's own Steam copy
             (data/script_pairs.json, written by export_script.py)
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths)

import hashlib
import json
from pathlib import Path

PAIRS = repo.DATA / "script_pairs.json"
_steam: dict | None = None


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def steam_text(sid: str) -> str:
    """The English of one Steam text slot, from the player's Steam copy."""
    global _steam
    if _steam is None:
        if not PAIRS.exists():
            raise SystemExit(f"{PAIRS} is missing: run the Steam English step first (export_script.py)")
        _steam = {r["id"]: r["en_raw"] for r in json.loads(PAIRS.read_text(encoding="utf-8"))}
    if sid not in _steam:
        raise SystemExit(f"Steam text slot {sid} not found: is this the Steam version with the English update?")
    return _steam[sid]


def resolve(t: str) -> str:
    """A template from the `en` column -> the English string."""
    out, i = [], 0
    while i < len(t):
        c = t[i]
        if c == "\\":
            out.append({"t": "\t", "r": "\r", "n": "\n"}.get(t[i + 1], t[i + 1]))
            i += 2
        elif c == "{":
            j = t.index("}", i)
            ref = t[i + 1:j]
            sid, rng = ref[:ref.index("[")], ref[ref.index("[") + 1:-1]
            a, b = map(int, rng.split(":"))
            s = steam_text(sid)
            if b > len(s):
                raise SystemExit(f"Steam text slot {sid} is shorter than expected")
            out.append(s[a:b])
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def read_table(path: Path) -> list[dict]:
    """Rows of a tab-separated table (no quoting: the `en` column is escaped)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    head = lines[0].split("\t")
    rows = []
    for n, line in enumerate(lines[1:], 2):
        if not line:
            continue
        cells = line.split("\t")
        if len(cells) != len(head):
            raise ValueError(f"{path.name}:{n}: {len(cells)} columns, expected {len(head)}")
        rows.append(dict(zip(head, cells)))
    return rows
