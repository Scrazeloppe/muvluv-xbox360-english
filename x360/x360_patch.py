#!/usr/bin/env python3
"""Build the English Xbox 360 Muv-Luv archives from the original game files.

Reads the ORIGINAL game files (never modified) and writes a patched copy of
muvluv13.rio, muvluv13.rio.002, muvluv13.rio.ici and the .rfr font to OUT\\game.

Per record (format facts: see x360_vm_stream.py):
  * replace each message with its Steam English (x360_en_match, plus the
    by-place tables x360_theater.tsv / x360_manual.tsv), the dialogue choices
    (x360_choices) and the menu/system strings (x360_systext); lines without
    an English match stay Japanese;
  * shift each later placed command's target, and the header allocation, by
    text_mem_size(new) - text_mem_size(old);
  * remap every CVmFlagOp destination old target -> new target;
  * re-encrypt (encode_crsa_encrypted; the 12-byte record header is kept).
Per archive:
  * every record and edited object goes where the layout lock puts it
    (x360_layout.py), so saves keep working from release to release;
  * every reference (encoded offset, encoded extent) to a moved object is
    rewritten: the raw TOC copies in muvluv13.rio and the copies inside scripts;
  * if muvluv13.rio.002 grew, the .ici declares the new size (x360_ici.py).

    python x360_patch.py GAME_DIR --out OUT
    python x360_patch.py GAME_DIR --out OUT --verify

Writes binary game data: keep the output private.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import argparse
import os
import re
import shutil
import struct
import sys
from pathlib import Path

import x360_boxes as BOXES
import x360_ici as ICI
import x360_layout as LAYOUT
import x360_rfr as RFR
import x360_vm_stream as V
import x360_wrap as X360_WRAP
from rUGP.formats.rio import crsa, crypto

VOL1, VOL2, ICI_NAME = "muvluv13.rio", "muvluv13.rio.002", "muvluv13.rio.ici"
HEADER = 12
TOC_SCAN = 16 * 1024 * 1024
SIGNATURE = bytes.fromhex("6e 03 01 00 00")
CHUNK = 64 * 1024 * 1024
PLAIN_DIR = str(repo.PLAIN)


def load_records(plain_dir: str, vol_names: set, bases: dict) -> list[dict]:
    """The decrypted script records in plain_dir (named "<volume>_<offset hex>.bin"),
    sorted by global offset: volume, offset, global offset, plaintext size, extent."""
    recs = []
    for fn in os.listdir(plain_dir):
        m = re.match(r"(.+)_([0-9A-F]+)\.bin$", fn)
        if not m or m.group(1) not in vol_names:
            continue
        vol, off = m.group(1), int(m.group(2), 16)
        n = os.path.getsize(os.path.join(plain_dir, fn))
        extent = HEADER + crsa.crsa_encrypted_storage_size(n)
        recs.append(dict(vol=vol, off=off, glob=bases[vol] + off, plain=n, extent=extent, fn=fn))
    recs.sort(key=lambda r: r["glob"])
    return recs

# Characters the Steam English uses that cp932 (the 360's character set) lacks.
EN_REPLACE = {"—": "―", "–": "-", "〜": "～", "’": "'", "‘": "'", "“": '"', "”": '"',
              "é": "e", "è": "e", "ê": "e", "à": "a", "á": "a", "ö": "o", "ü": "u", "ï": "i"}
# Control bytes that end a message (01 end-of-message, 02, 0A line break, 0D, 05);
# they are carried over from the Japanese line unchanged.
TRAIL_CONTROLS = {0x01, 0x02, 0x05, 0x0A, 0x0D}
# Dialogue lines are not wrapped here: default.xex word-wraps them itself
# (x360_wordwrap.py). Only the system dialog boxes are wrapped (systext_bytes).
EN_STATS = {"lines": 0, "substituted": 0, "unencodable": 0, "choices": 0, "system": 0}
_english = None


def load_english() -> dict:
    """{(record, count_pos): Steam English}, paired in story order by
    x360_en_match (covers every message, not only "dialogue-like" ones)."""
    import x360_en_match as M
    rows, result, _ = M.match_all()
    english = {k: rows[i]["en"] for k, (i, _) in result.items() if rows[i]["en"].strip()}
    english.update(load_manual())
    return english


MANUAL = [repo.DATA / "x360_theater.tsv",   # 360-only scenes: our own translation
          repo.DATA / "x360_manual.tsv"]    # single lines the story-order pairing misses


def load_manual(plain_dir: str | None = None) -> dict:
    """{(record, count_pos): English} for the messages these tables list by place.
    They win over the story-order pairing (which can mispair short lines there).
    Each place must be a message whose original text matches the row's checksum."""
    import x360_textref as TR
    plain_dir = Path(plain_dir or PLAIN_DIR)
    out = {}
    for path in MANUAL:
        for row in TR.read_table(path):
            fn, off = row["record"], int(row["offset"], 16)
            p = (plain_dir / fn).read_bytes()
            m = [m for m in V.message_texts(p, V.parse_record(p)) if m.count_pos == off]
            if len(m) != 1 or TR.sha256(p[m[0].text_pos:m[0].text_end]) != row["sha256"]:
                raise SystemExit(f"{path.name}: {fn} @0x{off:X} is not the expected message "
                                 "(a different version of the 360 game files?)")
            out[(fn, off)] = TR.resolve(row["en"])
    return out


def english_bytes(en: str, original: bytes, keep_breaks: bool = True) -> bytes:
    """Steam English -> cp932 bytes, keeping the Japanese line's trailing controls."""
    # Steam lines sometimes end with their own "\n"; the Japanese line's trailing
    # controls (which already include its line break) replace it.
    s = en.replace("\\n", "\n").rstrip("\n ")
    if not keep_breaks:
        # Steam's breaks inside a message suit its wider box; in a dialogue box
        # they leave short lines next to the engine's own word wrap
        s = " ".join(part.strip() for part in s.split("\n") if part.strip())
    fixed = "".join(EN_REPLACE.get(ch, ch) for ch in s)
    if fixed != s:
        EN_STATS["substituted"] += 1
    out = bytearray()
    for ch in fixed:
        try:
            out += ch.encode("cp932")
        except UnicodeEncodeError:
            out += b"?"
            EN_STATS["unencodable"] += 1
    end = len(original)
    while end > 0 and original[end - 1] in TRAIL_CONTROLS:
        end -= 1
    EN_STATS["lines"] += 1
    return bytes(out).rstrip(b" ") + original[end:]


def load_choices(plain_dir: str) -> dict:
    """{record file: [(count_pos, text_end, jp_bytes, english)]} for the
    dialogue choices (see x360_choices.py)."""
    import x360_choices as CH
    return CH.x360_choice_map(Path(plain_dir))


def choice_bytes(en: str) -> bytes:
    """A choice's Steam English as cp932 (choices are short: not wrapped)."""
    s = "".join(EN_REPLACE.get(ch, ch) for ch in en.replace("\n", " ").strip())
    EN_STATS["choices"] += 1
    return s.encode("cp932", errors="replace")


def load_systext(plain_dir: str) -> dict:
    """{record file: [(count_pos, text_end, jp, english)]} for menu / system
    strings translated in x360_systext.tsv (see x360_systext.py)."""
    import x360_systext as ST
    return ST.systext_map(Path(plain_dir))


SYSTEXT_WRAP_PX = 500   # dialog boxes break lines by themselves at ~521 px (measured), even mid-word


def systext_bytes(en: str) -> bytes:
    """A system string's English as cp932. Multi-line messages (dialog boxes) are
    word-wrapped to the box width here, joined with the game's own CR LF."""
    s = "".join(EN_REPLACE.get(ch, ch) for ch in en)
    if "\r\n" in s:      # dialog boxes (story text with plain LF is left alone)
        tail = s[len(s.rstrip("\r\n")):]
        parts = s.rstrip("\r\n").replace("\r\n", "\n").split("\n")
        merged = []          # a break inside a sentence was only for the old layout
        for part in parts:
            if merged and merged[-1] and merged[-1][-1] not in ".?!:" and part:
                merged[-1] += " " + part
            else:
                merged.append(part)
        parts = merged
        lines = []
        for part in parts:
            lines += X360_WRAP.wrap(part, limit=SYSTEXT_WRAP_PX).split("\n")
        s = "\r\n".join(lines) + tail
    EN_STATS["system"] += 1
    return s.encode("cp932", errors="replace")


def english_edit(fn: str):
    """The message edit for record `fn`: its Steam English, or None to keep a line."""
    global _english
    if _english is None:
        _english = load_english()

    def edit(text: bytes, m) -> bytes | None:
        en = _english.get((fn, m.count_pos))
        if not en:
            return None
        keep = BOXES.keeps_line_breaks(BOXES.message_box(PLAIN_DIR, fn, m.count_pos))
        return english_bytes(en, text, keep_breaks=keep)
    return edit


def _layout(p: bytes, rec, splices) -> dict:
    """Field positions in the new plaintext, mapped from the original parse.

    `splices` = [(old_start, old_end, new_len)]. Edited data can contain byte
    runs that the heuristic command locator would mistake for commands, so
    rebuilt records are checked through these mapped positions, never by
    locating commands again.
    """
    import bisect
    splices = sorted(splices)

    def new_pos_loop(old: int) -> int:
        d = 0
        for s, e, n in splices:
            if s < old:
                if old < e:
                    raise AssertionError("field inside an edited string")
                d += n - (e - s)
        return old + d

    # the same answer by bisection: the splices that start before `old` are a prefix
    # of the sorted list, so their size changes are a prefix sum; when no two
    # splices overlap, only the last of them can contain `old`
    starts = [s for s, _, _ in splices]
    shift = [0]
    for s, e, n in splices:
        shift.append(shift[-1] + n - (e - s))

    def new_pos_fast(old: int) -> int:
        i = bisect.bisect_left(starts, old)
        if i and old < splices[i - 1][1]:
            raise AssertionError("field inside an edited string")
        return old + shift[i]

    overlap = any(splices[k + 1][0] < splices[k][1] for k in range(len(splices) - 1))
    new_pos = new_pos_loop if overlap else new_pos_fast

    return dict(
        targets=[(new_pos(c.body - 4), c.target) for c in rec.commands if c.target != V.UNPLACED],
        flagops=[(new_pos(pos), dest) for c, pos, dest in V.flagop_destinations(p, rec)],
        texts=[(new_pos(m.count_pos), m.command.index) for m in V.message_texts(p, rec)],
    )


def _layout_pos(splices, old: int) -> int:
    return old + sum(n - (e - s) for s, e, n in splices if s < old)


def check_layout(new: bytes, layout: dict, remap: dict, allocation: int) -> None:
    if struct.unpack_from("<I", new, 12)[0] != allocation:
        raise AssertionError("allocation not as expected")
    for pos, old in layout["targets"]:
        if struct.unpack_from("<I", new, pos)[0] != remap.get(old, old):
            raise AssertionError(f"target at 0x{pos:X} not as expected")
    for pos, old in layout["flagops"]:
        if struct.unpack_from("<I", new, pos)[0] != remap.get(old, old):
            raise AssertionError(f"FlagOp destination at 0x{pos:X} not as expected")


def rebuild_record(p: bytes, edit, info: dict | None = None, choices=()) -> tuple[bytes, int]:
    """Return (new plaintext, number of messages edited).

    `choices` = [(count_pos, text_end, new_text)]: dialogue-choice strings to
    replace. They are not part of the command memory layout, so they only move
    bytes, never targets.

    If `info` is given it receives the mapped field layout, the target remap
    and the new allocation for later checks of the written file.
    """
    rec = V.parse_record(p)
    new_text = {}
    for m in V.message_texts(p, rec):
        old = p[m.text_pos:m.text_end]
        t = edit(old, m)
        if t is not None and t != old:
            new_text[m.command.index] = (m, t)
    if not new_text and not choices:
        if info is not None:
            info.update(layout=_layout(p, rec, []), remap={}, allocation=rec.allocation)
        return p, 0

    shift_at = {}
    for idx, (m, t) in new_text.items():
        d = V.text_mem_size(len(t)) - V.text_mem_size(m.length)
        if d:
            shift_at[idx] = d
    remap, acc = {}, 0
    for c in rec.commands:
        acc += shift_at.get(c.index, 0)
        if c.target != V.UNPLACED:
            remap[c.target] = c.target + acc
    remap[rec.allocation] = rec.allocation + acc

    out = bytearray(p)
    struct.pack_into("<I", out, 12, rec.allocation + acc)
    for c in rec.commands:
        if c.target != V.UNPLACED:
            struct.pack_into("<I", out, c.body - 4, remap[c.target])
    for c, pos, dest in V.flagop_destinations(p, rec):
        struct.pack_into("<I", out, pos, remap[dest])
    edits = [(m.count_pos, m.text_end, V.encode_count(len(t)) + t) for m, t in new_text.values()]
    edits += [(c, e, V.encode_count(len(t)) + t) for c, e, t in choices]
    splices = []
    for start, end, repl in sorted(edits, key=lambda x: -x[0]):
        splices.append((start, end, len(repl)))
        out[start:end] = repl
    new = bytes(out)

    layout = _layout(p, rec, splices)
    check_layout(new, layout, remap, rec.allocation + acc)
    for pos, idx in layout["texts"]:
        if idx in new_text:
            t = new_text[idx][1]
            if new[pos:pos + len(V.encode_count(len(t))) + len(t)] != V.encode_count(len(t)) + t:
                raise AssertionError("edited text not where expected")
    for c, e, t in choices:
        pos = _layout_pos(splices, c)
        if new[pos:pos + len(V.encode_count(len(t))) + len(t)] != V.encode_count(len(t)) + t:
            raise AssertionError("edited choice not where expected")
    if info is not None:
        info.update(layout=layout, remap=remap, allocation=rec.allocation + acc, splices=splices)
    return new, len(new_text)


def pair(glob: int, extent: int) -> bytes:
    return struct.pack("<II", crypto.encode_extent_offset(glob, 2), crypto.encode_extent_size(extent))


def english_font(game: Path) -> tuple[str, bytes]:
    """The game's .rfr font with side bearings added to the Latin glyphs
    (x360_rfr.add_side_bearings); wrapping is measured with this font."""
    import glob
    path = Path(glob.glob(str(game / "*.rfr"))[0])
    font = RFR.add_side_bearings(path.read_bytes())
    # Latin and curly-quote glyphs: Arial Bold 26, as Steam draws English
    import x360_dialoguefont
    font = x360_dialoguefont.apply(font)
    X360_WRAP.set_font(font)
    return path.name, font


def _start_image_edits(game: Path, plain_dir: str, bases: dict):
    """Work out the image edits (x360_imgpatch) in a thread; returns a join function.

    They read only the original game files, plain_dir and bases, never the script
    records rebuilt meanwhile, and most of their time is spent waiting on worker
    processes, so running them alongside gives the same result sooner."""
    import threading
    import x360_imgpatch as IMG
    job = {}

    def run():
        try:
            job["edits"] = IMG.load_edits(game, plain_dir, bases, pair)
        except BaseException as e:   # noqa: BLE001  (raised again in the caller's thread)
            job["error"] = e
    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    def join() -> list:
        thread.join()
        if "error" in job:
            raise job["error"]
        return job["edits"]
    return join


def _object_edits(game: Path, image_edits: list) -> list:
    """Every edited object besides the script records: the images, the speaker
    colour table (x360_settings) and the save/load slot fonts (x360_slotfont)."""
    import types
    import x360_settings as SET
    import x360_slotfont
    old_obj, new_obj, _ = SET.settings_object(game)
    return (image_edits
            + [types.SimpleNamespace(file="settings (speaker colours)", vol=SET.VOL, img_off=SET.OFFSET,
                                     obj_off=SET.OFFSET, old_extent=len(old_obj), new_object=new_obj,
                                     raw=True)]
            + x360_slotfont.slot_font_edits(game))


def _rebuild_records(recs: list, plain_dir: str) -> int:
    """Put the English into every record; returns the number of messages edited."""
    choice_map = load_choices(plain_dir)
    sys_map = load_systext(plain_dir)
    edited = 0
    for r in recs:
        with open(os.path.join(plain_dir, r["fn"]), "rb") as f:
            r["old_plain"] = f.read()
        r["info"] = {}
        r["choices"] = [(c, e, choice_bytes(en)) for c, e, _, en in choice_map.get(r["fn"], ())]
        r["systext"] = [(c, e, systext_bytes(en)) for c, e, _, en in sys_map.get(r["fn"], ())]
        r["new_plain"], n = rebuild_record(r["old_plain"], english_edit(r["fn"]), r["info"],
                                           r["choices"] + r["systext"])
        edited += n
    return edited


def plan(game: Path, plain_dir: str, update_lock: bool = False) -> dict:
    """Everything the output must contain, computed from the originals.

    Every record and edited object is placed through the layout lock
    (x360_layout.py), so reference pairs stay the same from release to
    release and players' saves keep working."""
    font = english_font(game)
    vols = {VOL1: game / VOL1, VOL2: game / VOL2}
    bases = {VOL1: 0, VOL2: vols[VOL1].stat().st_size}
    recs = load_records(plain_dir, set(vols), bases)
    join_images = _start_image_edits(game, plain_dir, bases)
    edited = _rebuild_records(recs, plain_dir)

    vol2_size = vols[VOL2].stat().st_size
    placer = LAYOUT.Placer(LAYOUT.load(), VOL2, vol2_size, update_lock)
    moved = 0
    for r in recs:
        r["new_extent"] = HEADER + crsa.crsa_encrypted_storage_size(len(r["new_plain"]))
        # the pair names the reserved extent; the data inside may be shorter
        r["new_vol"], r["new_off"], r["res_extent"] = placer.place(
            r["fn"], r["vol"], r["off"], r["extent"], r["new_extent"])
        moved += (r["new_vol"], r["new_off"]) != (r["vol"], r["off"])
        r["new_glob"] = bases[r["new_vol"]] + r["new_off"]
        r["old_pair"] = pair(r["glob"], r["extent"])
        r["new_pair"] = pair(r["new_glob"], r["res_extent"])
    if len({r["old_pair"] for r in recs}) != len(recs):
        raise AssertionError("duplicate reference pair")
    changes = {r["old_pair"]: r["new_pair"] for r in recs if r["old_pair"] != r["new_pair"]}

    images = _object_edits(game, join_images())
    for im in images:
        im.new_vol, im.new_off, im.res_extent = placer.place(
            im.file, im.vol, im.obj_off, im.old_extent, len(im.new_object), fixed=getattr(im, "raw", False))
        moved += (im.new_vol, im.new_off) != (im.vol, im.obj_off)
        old_pr = pair(bases[im.vol] + im.obj_off, im.old_extent)
        new_pr = pair(bases[im.new_vol] + im.new_off, im.res_extent)
        if old_pr in changes:
            raise AssertionError(f"{im.file}: reference pair collides with a script record")
        if old_pr != new_pr:
            changes[old_pr] = new_pr
    script_refs = 0
    for r in recs:
        b = bytearray(r["new_plain"])
        script_refs += _rewrite(b, changes)
        r["new_plain"] = bytes(b)
    end = placer.end
    return dict(vols=vols, bases=bases, recs=recs, edited=edited, moved=moved, images=images,
                vol2_size=vol2_size, new_vol2_size=end if end > vol2_size + (vol2_size & 1) else vol2_size,
                changes=changes, script_refs=script_refs, font=font,
                lock=placer.result(), lock_changed=placer.changed)


def _rewrite(buf: bytearray, changes: dict) -> int:
    n = 0
    for old, new in changes.items():
        i = buf.find(old)
        while i >= 0:
            buf[i:i + 8] = new
            n += 1
            i = buf.find(old, i + 8)
    return n


def _report_plan(P: dict, update_lock: bool) -> None:
    if update_lock:
        LAYOUT.save(P["lock"])
        print(f"layout lock written: {LAYOUT.LOCK} ({len(P['lock']['items'])} objects"
              + (f"; moved or re-reserved: {', '.join(P['lock_changed'])}" if P["lock_changed"] else "")
              + "). Saves standing inside a moved object will not load in this build.")
    elif LAYOUT.load() is None:
        print(f"note: no layout lock yet ({LAYOUT.LOCK}); this build's layout is not kept "
              "for the next one (--update-lock writes it)")


def _report_stats(P: dict) -> None:
    print(f"{len(P['recs'])} records; messages edited {P['edited']}")
    print(f"English lines inserted: {EN_STATS['lines']}; lines with substituted characters: "
          f"{EN_STATS['substituted']}; characters not in cp932 (written as '?'): {EN_STATS['unencodable']}; "
          f"dialogue choices: {EN_STATS['choices']}; menu/system strings: {EN_STATS['system']}")
    print(f"records moved to the end of {VOL2}: {P['moved']}; "
          f"volume {P['vol2_size']} -> {P['new_vol2_size']} bytes")


def _copy_volumes(P: dict, gout: Path) -> None:
    """Copy both volumes, then rewrite the references in the TOC copy."""
    for name in (VOL1, VOL2):
        print(f"copying {name} ...", flush=True)
        shutil.copyfile(P["vols"][name], gout / name)
    with open(gout / VOL1, "r+b") as f:
        toc = bytearray(f.read(TOC_SCAN))
        toc_refs = _rewrite(toc, P["changes"])
        f.seek(0)
        f.write(toc)
    print(f"references rewritten: {toc_refs} in the TOC, {P['script_refs']} inside scripts")


def _record_bytes(r: dict, src) -> bytes:
    """A rebuilt record as stored: its original 12-byte header, the re-encrypted
    plaintext, then zeros to its old extent (in place) or to its reservation
    (x360_layout.py) and an even end (moved)."""
    src.seek(r["off"])
    head = src.read(HEADER + 8)
    block = crsa.encode_crsa_encrypted(r["new_plain"], template_header=head[HEADER:])
    data = head[:HEADER] + block
    if (r["new_vol"], r["new_off"]) == (r["vol"], r["off"]):
        return data + bytes(r["extent"] - len(data))
    data += bytes(r["res_extent"] - len(data))
    return data + bytes(len(data) & 1)


def _object_bytes(im) -> bytes:
    """An edited object as stored: zeros up to its reservation (the pair names
    that extent, x360_layout.py), and to an even end when moved."""
    data = im.new_object
    data += bytes(getattr(im, "res_extent", len(data)) - len(data))
    if (im.new_vol, im.new_off) != (im.vol, im.obj_off):
        data += bytes(len(data) & 1)
    return data


def _write_objects(P: dict, gout: Path) -> None:
    handles = {n: open(gout / n, "r+b") for n in (VOL1, VOL2)}
    try:
        if P["moved"] and P["vol2_size"] & 1:
            handles[VOL2].seek(P["vol2_size"])
            handles[VOL2].write(b"\0")
        for r in P["recs"]:
            data = _record_bytes(r, handles[r["vol"]])
            handles[r["new_vol"]].seek(r["new_off"])
            handles[r["new_vol"]].write(data)
        for im in P["images"]:
            handles[im.new_vol].seek(im.new_off)
            handles[im.new_vol].write(_object_bytes(im))
        if P["images"]:
            print(f"images replaced: {len(P['images'])} "
                  f"({sum((i.new_vol, i.new_off) != (i.vol, i.obj_off) for i in P['images'])} moved)")
    finally:
        for h in handles.values():
            h.close()


def _write_ici_and_font(P: dict, game: Path, gout: Path) -> None:
    dec, header = ICI.decode((game / ICI_NAME).read_bytes())
    if P["new_vol2_size"] != P["vol2_size"]:
        dec, hits = ICI.grow_volume(dec, 1, P["new_vol2_size"])
        print(f"ICI: {VOL2} size rewritten at {len(hits)} places")
    (gout / ICI_NAME).write_bytes(ICI.encode(dec, header))
    name, font = P["font"]
    (gout / name).write_bytes(font)
    print(f"font: {name} with side bearings on the Latin glyphs")


def build(game: Path, out: Path, plain_dir: str, debug_menu: bool = False,
          update_lock: bool = False) -> None:
    P = plan(game, plain_dir, update_lock)
    _report_plan(P, update_lock)
    if debug_menu:                       # DEBUG BUILD ONLY (x360_debugmenu.py)
        import x360_debugmenu
        print(x360_debugmenu.install(P, game))
    _report_stats(P)
    gout = out / "game"
    gout.mkdir(parents=True, exist_ok=True)
    _copy_volumes(P, gout)
    _write_objects(P, gout)
    _write_ici_and_font(P, game, gout)
    print(f"wrote {gout}")


# ---- verify: independent checks on a written build; each yields (passed, message)

def _check_ici(game: Path, gout: Path, vols: dict):
    """The .ici declares the real file sizes."""
    arcs = ICI.layout(ICI.decode((gout / ICI_NAME).read_bytes())[0])
    yield (all(a.size == vols[n].stat().st_size for a, n in zip(arcs, (VOL1, VOL2))),
           f"ICI volume sizes match the files ({[a.size for a in arcs]})")
    yield (gout / ICI_NAME).stat().st_size == (game / ICI_NAME).stat().st_size, "ICI file size unchanged"


def _check_records(recs: list, vols: dict):
    """Every record decodes from its new place to exactly the planned plaintext."""
    base2 = vols[VOL1].stat().st_size
    good = 0
    for r in recs:
        name, off = (VOL1, r["new_glob"]) if r["new_glob"] < base2 else (VOL2, r["new_glob"] - base2)
        with open(vols[name], "rb") as f:
            f.seek(off)
            data = f.read(r["new_extent"])
        try:
            plain, used, _ = crsa.decode_crsa_encrypted(data[HEADER:])
            good += data[3:8] == SIGNATURE and plain == r["new_plain"] and used == r["new_extent"] - HEADER
        except Exception:  # noqa: BLE001
            pass
    yield good == len(recs), f"records decode from their new location to the planned plaintext: {good}/{len(recs)}"


def _check_references(P: dict, bufs: list):
    """Every new pair present, no stale pair left."""
    new_total = sum(b.count(r["new_pair"]) for b in bufs for r in P["recs"])
    stale = sum(b.count(old) for b in bufs for old in P["changes"])
    yield new_total == 2137, f"reference pairs pointing at the new locations: {new_total} (expected 2137)"
    yield stale == 0, f"stale references to old locations: {stale}"


def _check_objects(P: dict, vols: dict, bufs: list):
    """Edited images decode at their new place to the encoded pixels and are referenced."""
    import x360_imgpatch as IMG
    img_ok = 0
    for im in P["images"]:
        with open(vols[im.new_vol], "rb") as f:
            f.seek(im.new_off)
            data = f.read(len(im.new_object))
        npr = pair(P["bases"][im.new_vol] + im.new_off, getattr(im, "res_extent", len(im.new_object)))
        try:
            same = data == im.new_object if getattr(im, "raw", False) or getattr(im, "copied", False) else \
                IMG.decode_object(data, im) == im.expected_rgba
            img_ok += same and sum(b.count(npr) for b in bufs) > 0
        except Exception:  # noqa: BLE001
            pass
    yield img_ok == len(P["images"]), \
        f"edited images and objects at their new place and referenced: {img_ok}/{len(P['images'])}"
    st = next((im for im in P["images"] if getattr(im, "raw", False)), None)
    if st is not None:
        with open(vols[st.new_vol], "rb") as f:
            f.seek(st.new_off)
            txt = f.read(len(st.new_object))[6:].decode("cp932")
        yield (all(f":{n}/" in txt for n in ("Takeru", "Sumika", "Meiya", "Akane")),
               "colour table carries the English speaker names")


def _check_layouts(recs: list):
    """Through the mapped layout: choices and system strings in place, targets
    strictly increase, the allocation is past the last one, every FlagOp lands
    on a command."""
    flag_ok = flag_n = 0
    order_ok = 0
    for r in recs:
        p, info = r["new_plain"], r["info"]
        lay = info["layout"]
        tg = [struct.unpack_from("<I", p, pos)[0] for pos, _ in lay["targets"]]
        alloc = struct.unpack_from("<I", p, 12)[0]
        order_ok += all(a < b for a, b in zip(tg, tg[1:])) and tg[-1] < alloc == info["allocation"]
        valid = set(tg) | {alloc}
        for pos, _ in lay["flagops"]:
            flag_n += 1
            flag_ok += struct.unpack_from("<I", p, pos)[0] in valid

    def placed(key):
        found = 0
        for r in recs:
            sp = r["info"].get("splices", [])
            for c, e, t in r[key]:
                pos = _layout_pos(sp, c)
                head = V.encode_count(len(t))
                found += r["new_plain"][pos:pos + len(head) + len(t)] == head + t
        return found, sum(len(r[key]) for r in recs)
    found, n_ch = placed("choices")
    yield found == n_ch == 222, f"dialogue choices in English at their mapped places: {found}/{n_ch} (expected 222)"
    found, n_sys = placed("systext")
    yield found == n_sys > 0, f"menu/system strings in English at their mapped places: {found}/{n_sys}"
    yield order_ok == len(recs), f"targets increase and end below the allocation: {order_ok}/{len(recs)} records"
    yield flag_ok == flag_n, f"FlagOp destinations land on commands: {flag_ok}/{flag_n}"


def _changed_outside(original: Path, written: Path, spans: list) -> int:
    """Bytes that differ between the two files outside the given [start, end) spans."""
    n = 0
    orig_size = original.stat().st_size
    with open(original, "rb") as a, open(written, "rb") as b:
        pos = 0
        while pos < orig_size:
            x = a.read(CHUNK)
            y = b.read(len(x))
            if x != y:
                for k in range(0, len(x), 4096):
                    if x[k:k + 4096] == y[k:k + 4096]:
                        continue
                    for i in range(k, min(k + 4096, len(x))):
                        if x[i] != y[i] and not any(s <= pos + i < e for s, e in spans):
                            n += 1
            pos += len(x)
    return n


def _check_untouched(P: dict, vols: dict):
    """Nothing else changed: the volumes match the originals outside the written ranges."""
    written = {VOL1: [(0, TOC_SCAN)], VOL2: []}
    for r in P["recs"]:
        written[r["vol"]].append((r["off"], r["off"] + r["extent"]))
        written[r["new_vol"]].append((r["new_off"], r["new_off"] + r["new_extent"] + 1))
    for im in P["images"]:
        written[im.vol].append((im.obj_off, im.obj_off + im.old_extent))
        written[im.new_vol].append((im.new_off, im.new_off + len(im.new_object) + 1))
    for name in (VOL1, VOL2):
        n = _changed_outside(P["vols"][name], vols[name], sorted(written[name]))
        yield n == 0, f"{name}: no changed bytes outside the rewritten records/TOC"


def verify(game: Path, out: Path, plain_dir: str) -> int:
    """Independent checks on the written files."""
    P = plan(game, plain_dir)
    gout = out / "game"
    vols = {VOL1: gout / VOL1, VOL2: gout / VOL2}
    with open(vols[VOL1], "rb") as f:
        bufs = [f.read(TOC_SCAN)] + [r["new_plain"] for r in P["recs"]]   # where references live
    checks = [_check_ici(game, gout, vols), _check_records(P["recs"], vols), _check_references(P, bufs),
              _check_objects(P, vols, bufs), _check_layouts(P["recs"]), _check_untouched(P, vols)]
    ok = True
    for passed, msg in (c for group in checks for c in group):
        print(("ok    " if passed else "FAIL  ") + msg)
        ok &= bool(passed)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("game", type=Path, help="original game folder (the one holding muvluv13.rio)")
    ap.add_argument("--mode", choices=["english"], default="english",
                    help="kept for older command lines; English is the only build")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--plain", default=str(repo.PLAIN))
    ap.add_argument("--verify", action="store_true", help="check an existing output folder")
    ap.add_argument("--debug-menu", action="store_true",
                    help="DEBUG BUILD: Clear List state switcher (x360_debugmenu.py); never use for releases")
    ap.add_argument("--update-lock", action="store_true",
                    help="accept layout changes (an object that outgrew its reservation, or newly moved) "
                         "and write data/x360_layout.lock.json; saves inside changed objects will not load")
    args = ap.parse_args()
    if args.verify:
        if args.update_lock or args.debug_menu:
            raise SystemExit("--verify checks release builds only")
        return verify(args.game, args.out, args.plain)
    if args.debug_menu and args.out.resolve() == (repo.OUTPUT / "x360_english").resolve():
        raise SystemExit("--debug-menu must not write to output/x360_english (use output/x360_debug)")
    build(args.game, args.out, args.plain, args.debug_menu, args.update_lock)
    return 0


if __name__ == "__main__":
    sys.exit(main())
