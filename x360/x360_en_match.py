#!/usr/bin/env python3
"""Pair every 360 message with its Steam English line.

Unlike match_360_to_steam.py (which only saw "dialogue-like" strings and paired
duplicate lines in file order), this works on every message the patcher edits
and uses story order:

  1. Steam pairs (script_pairs.tsv) are kept in Steam script order; both sides
     are normalized (control codes, line breaks and spaces removed).
  2. A 360 message whose Japanese occurs exactly once in Steam is an anchor.
  3. Every other message (repeated lines such as "……。") takes the occurrence
     nearest to where its neighbours in the same 360 record landed: the slot
     right after the previous message's Steam line, between the surrounding
     anchors, preferring occurrences not used yet.

    python x360_en_match.py [--report x360_en_map.tsv]

The report holds game text: keep it private.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import argparse
import csv
import os
import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

import x360_vm_stream as V

csv.field_size_limit(10**9)
FUZZY_MIN, FUZZY_SPAN = 0.85, 40   # similarity needed; neighbours at most this many Steam lines apart
STRIP = re.compile(r"\\n|[\s\u3000\x00-\x1f]")


def norm(t: str) -> str:
    return STRIP.sub("", t)


def load_steam(path: str = str(repo.DATA / "script_pairs.tsv")):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)]
    rows = [r for r in rows if r["jp"].strip()]
    index = defaultdict(list)
    for i, r in enumerate(rows):
        index[norm(r["jp"])].append(i)
    return rows, index


def match_all(plain_dir: str = str(repo.PLAIN), steam_path: str = str(repo.DATA / "script_pairs.tsv")):
    """Return {(record file, count_pos): (steam row index, method)} and stats."""
    rows, index = load_steam(steam_path)
    used = Counter()
    result = {}
    stats = Counter()
    for fn in sorted(os.listdir(plain_dir)):
        p = open(os.path.join(plain_dir, fn), "rb").read()
        rec = V.parse_record(p)
        msgs, texts = [], []
        for m in V.message_texts(p, rec):
            try:
                t = p[m.text_pos:m.text_end].decode("cp932")
            except UnicodeDecodeError:
                t = ""
            msgs.append((m, index.get(norm(t), [])))
            texts.append(t)
        # anchors
        assigned = [c[0] if len(c) == 1 else None for _, c in msgs]
        # fill repeated lines from their neighbours, forward pass
        prev = None
        for k, (m, cands) in enumerate(msgs):
            if assigned[k] is not None:
                prev = assigned[k]
                continue
            if not cands:
                continue
            nxt = next((assigned[j] for j in range(k + 1, len(msgs)) if assigned[j] is not None), None)
            want = prev + 1 if prev is not None else (nxt - 1 if nxt is not None else cands[0])
            lo = prev if prev is not None else -1
            hi = nxt if nxt is not None else len(rows)
            inside = [c for c in cands if lo < c < hi] or cands
            best = min(inside, key=lambda c: (used[c] > 0, abs(c - want)))
            assigned[k] = best
            prev = best
        # fuzzy fallback: a message with no exact Steam line (the two scripts differ by a
        # character or two, e.g. a different kanji for the same word) takes the most similar Steam line lying
        # between its matched neighbours, if it is clearly the same line
        fuzzy = set()
        for k, (m, cands) in enumerate(msgs):
            if assigned[k] is not None or cands:
                continue
            t = norm(texts[k])
            if len(t) < 8:
                continue
            lo = next((assigned[j] for j in range(k - 1, -1, -1) if assigned[j] is not None), None)
            hi = next((assigned[j] for j in range(k + 1, len(msgs)) if assigned[j] is not None), None)
            if lo is None or hi is None or not 0 < hi - lo <= FUZZY_SPAN:
                continue
            best = max(((SequenceMatcher(None, t, norm(rows[c]["jp"])).ratio(), c)
                        for c in range(lo + 1, hi)), default=(0, None))
            if best[0] >= FUZZY_MIN:
                assigned[k] = best[1]
                fuzzy.add(k)
        for k, (m, cands) in enumerate(msgs):
            i = assigned[k]
            if i is None:
                stats["no Steam line"] += 1
                continue
            used[i] += 1
            method = "fuzzy" if k in fuzzy else "unique" if len(cands) == 1 else "context"
            stats[method] += 1
            result[(fn, m.count_pos)] = (i, method)
    return rows, result, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=str(repo.DATA / "x360_en_map.tsv"))
    a = ap.parse_args()
    rows, result, stats = match_all()
    total = sum(stats.values())
    print(f"messages {total}: " + ", ".join(f"{k} {v}" for k, v in stats.most_common()))
    empty = sum(1 for i, _ in result.values() if not rows[i]["en"].strip())
    print(f"matched lines whose Steam English is empty: {empty}")
    with open(a.report, "w", encoding="utf-8", newline="") as f:
        f.write("record\toffset\tsteam_seq\tmethod\tjp\ten\n")
        for (fn, pos), (i, method) in sorted(result.items()):
            r = rows[i]
            f.write(f"{fn}\t0x{pos:X}\t{r['seq']}\t{method}\t{r['jp']}\t{r['en']}\n")
    print("wrote", a.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
