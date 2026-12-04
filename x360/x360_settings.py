#!/usr/bin/env python3
"""Speaker colours for the Muv-Luv 360: English names in the colour table.

The engine colours each message by its speaker: the name in 【...】 is looked up
in CTxtStDlg_arraySerifSetting, a list of `alias:alias:.../colour/flag` entries
in the game's default-settings object (CStdb "CDatabaseBase", muvluv13.rio
0x349BE: 3 header bytes, then a FF+u16 counted cp932 string). Unmatched names
fall into the first entry, "others" (0xFFA064 = the orange every
English line showed).

The 360 table has only Japanese aliases; Steam's identical table adds an English
alias to each entry (surname:given name:English name), which is what makes the colours work
for English names. This takes the English aliases from the Steam table (same
entries, same colours) and adds them to the 360 table. Colours are 0xRRGGBB.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import mmap
import os
from pathlib import Path

VOL = "muvluv13.rio"
OFFSET = 0x349BE
EXTENT = 564
KEY = "CTxtStDlg_arraySerifSetting="
STEAM = Path(os.environ.get("MUVLUV_STEAM", r"C:\Games\Steam\steamapps\common\Muv-Luv")) / "muvluv16.rio"


def steam_table() -> str:
    with open(STEAM, "rb") as f:
        m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        i = m.find(KEY.encode("utf-16-le"))
        j = m.find("}".encode("utf-16-le"), i)
        if i < 0 or j < 0:
            raise ValueError("Steam colour table not found")
        return m[i:j + 2].decode("utf-16-le")


def _entries(table: str) -> list[str]:
    body = table[table.index("{") + 1:table.rindex("}")]
    return [e for e in body.split("//") if e]


def merged_table(x360: str, steam: str) -> str:
    """The 360 table with each entry's missing aliases (the English names)
    appended from the Steam entry that shares its Japanese aliases."""
    st = {}
    for e in _entries(steam):
        names, col, flag = e.rsplit("/", 2)
        st[col, flag] = [a for a in names.lstrip("_").split(":") if a]
    out = []
    for e in _entries(x360):
        names, col, flag = e.rsplit("/", 2)
        lead = "_" if names.startswith("_") else ""
        have = [a for a in names.lstrip("_").split(":") if a]
        extra = [a for a in st.get((col, flag), []) if a not in have]
        out.append(lead + ":".join(have + extra) + f"/{col}/{flag}")
    return KEY + "{" + "//".join(out) + "//}"


def _used_names() -> dict[str, int]:
    """How often each speaker name occurs in 【...】 in the 360 script."""
    import csv
    import re
    from collections import Counter
    csv.field_size_limit(10**9)
    used = Counter()
    with open(repo.DATA / "x360_script.tsv", encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            m = re.match(r"【([^】]+)】", r["text"])
            if m:
                used[m.group(1)] += 1
    return used


def compact_table(x360: str, steam: str, budget: int) -> str:
    """Like merged_table, but fitting `budget` cp932 bytes: every English name
    is kept; Japanese aliases are added back, most-used first, while they fit. The game reads this object through a
    reference that cannot be moved, so the table must fit the original slot."""
    used = _used_names()
    full = [e.rsplit("/", 2) for e in _entries(merged_table(x360, steam))]
    rows = []
    for names, col, flag in full:
        lead = "_" if names.startswith("_") else ""
        aliases = [a for a in names.lstrip("_").split(":") if a]
        ascii_names = [a for a in aliases if a.isascii()]
        jp = [a for a in aliases if not a.isascii()]
        rows.append([lead, jp, [a for a in jp if lead], ascii_names, col, flag])

    def render():
        parts = [r[0] + ":".join([a for a in r[1] if a in r[2]] + r[3]) + f"/{r[4]}/{r[5]}" for r in rows]
        return KEY + "{" + "//".join(parts) + "//}"
    if len(render().encode("cp932")) > budget:
        raise ValueError(f"colour table needs {len(render().encode('cp932'))} bytes, slot has {budget}")
    # Japanese aliases back in, most-used speaker names first (for any line
    # still in Japanese), then the rest, while the slot has room
    order = sorted(((used.get(a, 0), i, a) for i, r in enumerate(rows) for a in r[1] if a not in r[2]),
                   key=lambda t: -t[0])
    for _, i, a in order:
        rows[i][2].append(a)
        rows[i][2].sort(key=rows[i][1].index)
        if len(render().encode("cp932")) > budget:
            rows[i][2].remove(a)
    return render()


def settings_object(game: Path) -> tuple[bytes, bytes, int]:
    """(original object, new object of the same size, number of aliases added)."""
    with open(game / VOL, "rb") as f:
        f.seek(OFFSET)
        old = f.read(EXTENT)
    if old[3] != 0xFF:
        raise ValueError("settings object layout not as expected")
    n = old[4] | old[5] << 8
    text = old[6:6 + n].decode("cp932")
    a = text.index(KEY)
    b = text.index("}", a) + 1
    rest = len((text[:a] + text[b:]).encode("cp932"))
    new_table = compact_table(text[a:b], steam_table(), n - rest)
    new_text = text[:a] + new_table + text[b:]
    data = new_text.encode("cp932")
    added = sum(1 for e in _entries(new_table) for x in e.rsplit("/", 2)[0].split(":") if x.isascii() and x)
    new = old[:3] + b"\xff" + len(data).to_bytes(2, "little") + data
    new += bytes(len(old) - len(new))       # same slot size; the count marks the string end
    assert len(new) == len(old)
    return old, new, added


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    old, new, added = settings_object(repo.GAME)
    t = new[6:].decode("cp932")
    print(t[t.index(KEY):t.index("}", t.index(KEY)) + 1])
    print(f"{len(old)} -> {len(new)} bytes, {added} aliases added")
