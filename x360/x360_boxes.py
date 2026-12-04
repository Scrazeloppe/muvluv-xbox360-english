#!/usr/bin/env python3
"""Which text box each Muv-Luv 360 message is shown in.

The box geometry is set by OM_SetBoxPos(x, y, w, h) (in 1024x600 units), either
inline in a script or by calling a tiny helper script that does only that (e.g.
the standard bottom box, or the large box used for one long rant). For every
message the last such call earlier in the same script decides the box; a script
with none keeps the standard box.

x360_patch.py uses it to decide whether a line keeps its own line breaks: tall
full-page boxes (diary, letters, monologue pages) do; normal dialogue boxes
leave the wrapping to the engine (x360_wordwrap.py).
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths)

import re
import struct
from functools import lru_cache
from pathlib import Path

STANDARD = (96, 424, 832, 168)


def _boxpos(p: bytes) -> list[tuple[int, tuple]]:
    return [(m.start(), struct.unpack_from("<4H", p, m.end()))
            for m in re.finditer(rb"OM_SetBoxPos", p) if m.end() + 8 <= len(p)]


@lru_cache(maxsize=None)
def _events(plain_dir: str) -> dict:
    """{record: [(offset, box)]}, sorted, from inline calls and helper calls."""
    import x360_patch as P
    game = repo.GAME
    vols = {"muvluv13.rio": 0, "muvluv13.rio.002": (game / "muvluv13.rio").stat().st_size}
    recs = P.load_records(plain_dir, set(vols), vols)
    plain = {r["fn"]: Path(plain_dir, r["fn"]).read_bytes() for r in recs}
    helpers = {}
    for r in recs:
        b = _boxpos(plain[r["fn"]])
        if len(b) == 1 and len(plain[r["fn"]]) < 400:
            helpers[P.pair(r["glob"], r["extent"])] = b[0][1]
    out = {}
    for fn, p in plain.items():
        ev = list(_boxpos(p))
        for pr, box in helpers.items():
            ev += [(m.start(), box) for m in re.finditer(re.escape(pr), p)]
        out[fn] = sorted(ev)
    return out


def message_box(plain_dir: str, record: str, pos: int) -> tuple:
    """The box (x, y, w, h) a message is shown in (STANDARD when none is set)."""
    box = None
    for off, b in _events(plain_dir).get(record, ()):
        if off < pos:
            box = b
    return box or STANDARD


def keeps_line_breaks(box: tuple) -> bool:
    """Tall full-page boxes (diary, letters, monologue pages) keep the script's
    own line breaks; normal dialogue boxes let the engine wrap."""
    return box[3] >= 300
