#!/usr/bin/env python3
"""Word-wrap English to a pixel width, using the game font's real glyph widths.

Dialogue is wrapped by the engine itself (x360_wordwrap.py); this is for the
system dialog boxes, which break lines at their width even inside a word
(x360_patch.systext_bytes).

Measured on Xenia screenshots: the engine advances by each glyph's own `advance`
from the .rfr font (fit: 1.04 x advance - 0.4 px per glyph, within 4 px over
7 lines), and the space is RFR.SPACE_PX.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import x360_rfr as RFR

FULL_WIDTH = 29
_adv: dict[int, int] | None = None


def set_font(font_bytes: bytes) -> None:
    """Use these glyph advances (call with the font that will ship)."""
    global _adv
    _adv = RFR.advances(font_bytes)


def width(text: str) -> float:
    if _adv is None:
        raise RuntimeError("x360_wrap.set_font() was not called")
    w = 0.0
    for ch in text:
        if ch == " ":
            w += RFR.SPACE_PX
            continue
        try:
            b = ch.encode("cp932")
        except UnicodeEncodeError:
            b = b"?"
        code = b[0] if len(b) == 1 else (b[0] << 8 | b[1])
        w += 1.04 * _adv.get(code, FULL_WIDTH if len(b) == 2 else 14) - 0.4
    return w


def wrap(text: str, limit: float) -> str:
    """Insert '\\n' at spaces so no line exceeds `limit` native px.
    Existing line breaks are kept; a single word wider than the limit is left
    for the engine to break."""
    out = []
    for para in text.split("\n"):
        out += _balanced(para.split(" "), limit)
    return "\n".join(out)


def _greedy(words: list[str], limit: float) -> list[str]:
    out, line = [], ""
    for word in words:
        cand = word if not line else line + " " + word
        if line and width(cand) > limit:
            out.append(line)
            line = word
        else:
            line = cand
    out.append(line)
    return out


def _balanced(words: list[str], limit: float) -> list[str]:
    """The fewest lines that fit `limit`, made as even as possible: fill to the
    narrowest width that still needs no more lines (no lone word at the end)."""
    lines = _greedy(words, limit)
    k = len(lines)
    if k <= 1:
        return lines
    n = len(words)
    target = width(" ".join(words)) / k
    seg = {}
    for i in range(n):
        for j in range(i + 1, n + 1):
            w = width(" ".join(words[i:j]))
            if w > limit and j > i + 1:
                break
            seg[i, j] = w
    # best[(i, lines left)] = (cost, next break): every line close to the average
    INF = float("inf")
    best = {(n, 0): (0.0, n)}
    for left in range(1, k + 1):
        for i in range(n - 1, -1, -1):
            cand = (INF, None)
            for j in range(i + 1, n + 1):
                if (i, j) not in seg:
                    break
                rest = best.get((j, left - 1))
                if rest is None or rest[0] == INF:
                    continue
                c = rest[0] + (seg[i, j] - target) ** 2
                if c < cand[0]:
                    cand = (c, j)
            best[(i, left)] = cand
    if best.get((0, k), (INF,))[0] == INF:
        return lines
    out, i, left = [], 0, k
    while i < n:
        j = best[(i, left)][1]
        out.append(" ".join(words[i:j]))
        i, left = j, left - 1
    return out
