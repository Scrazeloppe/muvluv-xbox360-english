#!/usr/bin/env python3
"""Put edited images back into the Muv-Luv 360 archives.

Edited PNGs go in x360_image_edits/ under the exact names x360_images.py
exported (e.g. a_00784423_312x48.png = muvluv13.rio offset 0x784423, 312x48),
at the original size. For each one:

  * the original Cr6Ti record is read and its header used as the template;
  * the PNG is encoded with AgeReVerse's deterministic Cr6Ti encoder and the
    result converted back to the 360 header layout (see x360_images.py);
  * the object the game references is located: a reference pair
    (offset, size), as the patcher uses for scripts, stored in a script's
    plaintext or in the TOC, whose object starts at most 8 bytes before the
    image record and ends exactly where the record ends. Exactly one such
    object must exist, otherwise the image is refused (nested images, e.g.
    frames of an animation object, are not supported yet).

x360_patch.py then writes the new object in place when it fits, otherwise at
the end of muvluv13.rio.002, and rewrites the reference pair like it does for
moved scripts.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import functools
import json
import mmap
import os
import re
import struct
from dataclasses import dataclass
from pathlib import Path

from rUGP.formats.images import cr6ti_decode as D
from rUGP.formats.images import cr6ti_encode as E
from rUGP.formats.rio import crypto

import x360_images as XI

EDITS = repo.DATA / "x360_image_edits"

# How the 360 engine applies colour deltas (as AgeReVerse's CRip008 decoder
# models the native code): channels live in the image's own precision (7 bits =
# even values 0..254 for our templates), the shared green step is added and the
# per-channel steps are added WITHOUT clamping, so a value leaving 0..254
# overflows into the next channel (colour streaks in-game). The red/blue part of
# the shared step is clamped (the engine at 254, AgeReVerse's decoder at 255: at
# most 1 level apart, re-synced at the next clamp). So the encoder keeps green
# and the red/blue residual steps inside 0..254 and never clamps dg, and every
# edited image is checked for zero such out-of-range steps.
MAXV = 254
NAME = re.compile(r"^([ab])_([0-9A-F]{8})_(\d+)x(\d+)\.png$")
TOC_SCAN = 16 * 1024 * 1024


@dataclass
class ImageEdit:
    file: str
    vol: str          # volume holding the image
    img_off: int      # offset of the Cr6Ti record in that volume
    obj_off: int      # offset of the referenced object (<= img_off)
    old_extent: int   # size of the referenced object
    new_object: bytes
    expected_rgba: bytes
    width: int
    height: int
    variant: str
    copied: bool = False  # Steam record copied as it is (checked by bytes, not decoded)


@functools.lru_cache(maxsize=1 << 21)
def _safe_solve_delta(kind, current_r, current_g, current_b, previous_dg, target_r, target_g, target_b):
    prediction = E._clamp8(current_g + previous_dg * 2) - current_g
    if kind == 3:
        if prediction < -128:
            prediction += 256
        if prediction > 127:
            prediction -= 256
    ph = E.trunc_toward_zero(prediction)
    dg_lo = max(-128, -(current_g // 2))              # green: unclamped in the engine
    dg_hi = min(127, (MAXV - current_g) // 2)
    raw_lo, raw_hi = max(-127, dg_lo - ph), min(127, dg_hi - ph)
    desired = int((target_g - current_g) // 2) - ph
    cands = {-ph, raw_lo, raw_hi}
    for d in range(desired - 3, desired + 4):
        cands.add(min(raw_hi, max(raw_lo, d)))
    best = None
    for raw_g in cands:
        if not raw_lo <= raw_g <= raw_hi:
            continue
        dg = raw_g + ph
        g = current_g + dg * 2
        out = []
        for cur, tgt in ((current_r, target_r), (current_b, target_b)):
            base = E._clamp8(cur + dg * 2)                # shared step: clamped (engine: at 254)
            be = min(base, MAXV)
            rlo, rhi = max(-127, -(be // 2)), min(127, (MAXV - be) // 2)
            raw = min(rhi, max(rlo, round((tgt - base) / 2)))
            v = base + raw * 2
            out.append((raw, v & 0xFE if kind == 3 else v))
        (rr, vr), (rb, vb) = out
        err = abs(g - target_g) + abs(vr - target_r) + abs(vb - target_b)
        key = (err, E.SIGNED_CODE_LENGTH[raw_g] + E.SIGNED_CODE_LENGTH[rr] + E.SIGNED_CODE_LENGTH[rb])
        if best is None or key < best[0]:
            best = (key, (raw_g, rr, rb, vr, g, vb, dg))
    return best[1]


def _solve_delta(kind, current_r, current_g, current_b, previous_dg, target_r, target_g, target_b):
    return _safe_solve_delta(kind, current_r, current_g, current_b, previous_dg, target_r, target_g, target_b)


E.solve_delta = _solve_delta


def _pc_to_360(pc: bytes, original: bytes, variant: str) -> bytes:
    if variant == "short":
        pc = pc[:0x1F] + pc[0x20:]
    return original[:3] + pc[3:]


def _locate_record(m: mmap.mmap, off: int) -> tuple[str, int]:
    for variant, (lo, start) in XI.VARIANTS.items():
        L = int.from_bytes(m[off + lo:off + lo + 4], "little")
        if 0 < L < (64 << 20) and m[off + start + L:off + start + L + 2] == b"\x00\x00":
            try:
                XI.decode(m, off, variant, start + L + 2)
                return variant, start + L + 2
            except Exception:          # noqa: BLE001
                continue
    # flag bit 0x08 with an embedded object in place of the empty slot at 0x1E
    # (00 00): the length field sits after that object. Only replaced whole, by a
    # copied Steam record ("embedded" variant).
    if m[off + 0x16] & 0x08:
        for p in range(0x20, 0x70):
            L = int.from_bytes(m[off + p:off + p + 4], "little")
            if 0 < L < (64 << 20) and m[off + p + 0xC + L:off + p + 0xC + L + 2] == b"\x00\x00":
                return "embedded", p + 0xC + L + 2
    # kind-3 sprite with a short header (byte 0x1A = 3 or 4, length at 0x1D, 4 zero
    # bytes, data, no trailer). The 360 copy is the Steam one without 4 of its 8
    # zero bytes and without its 2-byte tail ("sprite" variant; Steam copies only).
    if m[off + 0x12] == 3 and m[off + 0x1A] in (3, 4) and m[off + 0x21:off + 0x25] == b"\x00" * 4:
        L = int.from_bytes(m[off + 0x1D:off + 0x21], "little")
        if 0 < L < (64 << 20):
            return "sprite", 0x25 + L
    raise ValueError(f"no Cr6Ti record at 0x{off:X}")


def _locate_chunk(job) -> list:
    """_locate_record for some offsets of one file (worker process safe); a record
    that is not found comes back as its exception, raised where it is used."""
    path, offs = job
    with open(path, "rb") as h, mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ) as m:
        out = []
        for off in offs:
            try:
                out.append(_locate_record(m, off))
            except ValueError as e:
                out.append(e)
        return out


LOCATED = repo.OUTPUT / "image_cache" / "located.json"


def _locate_key(path, off: int, stats: dict, version: str) -> str:
    """Cache key of one located record: the locating code, the archive file (its
    name, size and modification time) and the offset."""
    st = stats[path]
    return f"{version}|{Path(path).name}|{st.st_size}|{st.st_mtime_ns}|{off}"


def _locate_version() -> str:
    """Hash of the code that decides where a record ends (cache key part)."""
    import hashlib
    import inspect
    h = hashlib.sha256(inspect.getsource(_locate_record).encode())
    for f in (D.__file__, XI.__file__):
        h.update(Path(f).read_bytes())
    return h.hexdigest()[:16]


def locate_all(items, weights: dict | None = None) -> dict:
    """{(path, offset): (variant, extent) or ValueError} for every item, the same
    _locate_record check (each record fully decoded) spread over the CPU cores.
    weights[(path, offset)] (pixels) hands the largest images out first, one at a
    time, so no core sits idle at the end while another decodes a big picture.
    Results are remembered in LOCATED, so a rebuild from unchanged archive files
    skips the decoding."""
    from concurrent.futures import ProcessPoolExecutor
    weights = weights or {}
    items = sorted(dict.fromkeys(items), key=lambda it: -weights.get(it, 0))
    version = _locate_version()
    stats = {path: os.stat(path) for path in {path for path, _ in items}}
    try:
        cache = json.loads(LOCATED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    cache = {k: v for k, v in cache.items() if k.startswith(version + "|")}   # older code's entries
    out, todo = {}, []
    for path, off in items:
        hit = cache.get(_locate_key(path, off, stats, version))
        if hit is None:
            todo.append((path, off))
        else:
            out[(Path(path), off)] = ValueError(hit["error"]) if "error" in hit else (hit["variant"], hit["extent"])
    jobs = [(str(path), [off]) for path, off in todo]
    workers = max(1, (os.cpu_count() or 2) - 1)
    if workers > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(min(workers, len(jobs))) as ex:
            results = list(ex.map(_locate_chunk, jobs))
    else:
        results = [_locate_chunk(j) for j in jobs]
    for (path, off), (res,) in zip(todo, results):
        out[(Path(path), off)] = res
        cache[_locate_key(path, off, stats, version)] = (
            {"error": str(res)} if isinstance(res, Exception) else {"variant": res[0], "extent": res[1]})
    if todo:
        LOCATED.parent.mkdir(parents=True, exist_ok=True)
        LOCATED.write_text(json.dumps(cache), encoding="utf-8")
    return out


def _occurring(patterns: set, buffers: list) -> set:
    """The 8-byte patterns that occur at least once (at any byte position) in any of
    the buffers. Every 8-byte window is read as a little-endian integer, once per
    starting position mod 8, and looked up among the patterns."""
    import numpy as np
    if not patterns:
        return set()
    want = np.array(sorted(int.from_bytes(p, "little") for p in patterns), dtype=np.uint64)
    found = set()
    for buf in buffers:
        for a in range(8):
            m = (len(buf) - a) // 8          # windows starting at a, a+8, ... with 8 bytes left
            if m <= 0:
                continue
            arr = np.frombuffer(buf, dtype="<u8", count=m, offset=a)
            hit = arr[np.isin(arr, want)]
            found.update(int(x).to_bytes(8, "little") for x in np.unique(hit))
    return found


def _located(found: dict, path, off: int) -> tuple[str, int]:
    r = found[(Path(path), off)]
    if isinstance(r, Exception):
        raise r
    return r


def _steam_sprite_to_360(rec: bytes) -> bytes:
    """Steam short-header kind-3 sprite record -> the 360's layout (see _locate_record)."""
    L = int.from_bytes(rec[0x1D:0x21], "little")
    return rec[:0x21] + rec[0x25:0x29 + L]


CACHE = repo.OUTPUT / "image_cache"


def _code_version() -> str:
    """Hash of the code that decides the encoded bytes (cache key part): AgeReVerse's
    encoder and decoder, the record layouts, and this module's encoding rules (the
    delta solver it gives the encoder, and the checks every encoded image passes)."""
    import hashlib
    import inspect
    h = hashlib.sha256(str(MAXV).encode())
    for fn in (_safe_solve_delta.__wrapped__, _solve_delta, _make_step_counter, count_unsafe_steps, _encode_checked):
        h.update(inspect.getsource(fn).encode())
    for p in (Path(E.__file__), Path(D.__file__), Path(XI.__file__)):
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def _encode_checked(job):
    """Encode one image (worker process safe) and run every check; returns (pc, expected)."""
    name, template, rgba, kind = job
    pc, expected, _ = E.encode_cr6ti(template, rgba)
    if D.decode_standard_cr6ti_record(pc).rgba != expected:
        raise AssertionError(f"{name}: encoder output does not decode to its own expectation")
    if kind in (2, 3) and count_unsafe_steps(pc):
        raise AssertionError(f"{name}: has colour steps outside 0..254 (would streak in-game)")
    return pc, expected


def encode_all(jobs: list) -> list:
    """[(pc, expected)] for jobs, from the on-disk cache where the PNG, template and
    encoder code are unchanged, the rest encoded in parallel (identical output)."""
    import hashlib
    import zlib
    from concurrent.futures import ProcessPoolExecutor
    CACHE.mkdir(parents=True, exist_ok=True)
    ver = _code_version()
    keys = [hashlib.sha256(ver.encode() + t + r).hexdigest() for _, t, r, _ in jobs]
    results = [None] * len(jobs)
    todo = []
    for i, k in enumerate(keys):
        f = CACHE / f"{k}.bin"
        if f.exists():
            blob = zlib.decompress(f.read_bytes())
            n = int.from_bytes(blob[:4], "little")
            results[i] = (blob[4:4 + n], blob[4 + n:])
        else:
            todo.append(i)
    if todo:
        workers = min(len(todo), max(1, (os.cpu_count() or 2) - 1))
        if workers > 1:
            with ProcessPoolExecutor(workers) as ex:
                done = list(ex.map(_encode_checked, [jobs[i] for i in todo]))
        else:
            done = [_encode_checked(jobs[i]) for i in todo]
        for i, (pc, expected) in zip(todo, done):
            results[i] = (pc, expected)
            blob = len(pc).to_bytes(4, "little") + pc + expected
            (CACHE / f"{keys[i]}.bin").write_bytes(zlib.compress(blob, 6))
    print(f"images: {len(jobs) - len(todo)} from cache, {len(todo)} encoded", flush=True)
    return results


# Steam-translated CGs: the Steam release stores its images in the same record format
# (a 360 record is its Steam Japanese twin byte for byte, apart from the 360's own
# first 3 bytes), so the Steam English record is copied in with only those 3 bytes
# swapped: no decoding, no re-encoding (x360_cg_steam.py).
STEAM_RIO = Path(os.environ.get("MUVLUV_STEAM_RIO", r"C:\Games\Steam\steamapps\common\Muv-Luv\muvluv16.rio"))
CG_MAP = repo.DATA / "x360_cg_map.tsv"


STEAM_NAME = re.compile(r"([stu])_([0-9A-F]{8})_(\d+)x(\d+)\.png$")


def _is_short_sprite(m, off: int) -> bool:
    """A kind-3 sprite record with the short header (see _locate_record)."""
    return m[off + 0x12] == 3 and m[off + 0x1A] in (3, 4)


class _SteamArchives:
    """Steam's three archives, memory-mapped: s_ = muvluv16.rio, t_ = muvluv16.rio.002,
    u_ = muvluv16.rio.ruo1 (Steam's overlay)."""

    def __enter__(self):
        self.files = {p: STEAM_RIO.with_name(STEAM_RIO.name + ext) for p, ext in (("s", ""), ("t", ".002"), ("u", ".ruo1"))}
        self.handles = {p: open(fn, "rb") for p, fn in self.files.items() if fn.exists()}
        self.maps = {p: mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ) for p, h in self.handles.items()}
        return self

    def __exit__(self, *exc):
        for mm in self.maps.values():
            mm.close()
        for h in self.handles.values():
            h.close()


def _cg_rows() -> tuple[list, dict]:
    """The CG table's rows, and a full Steam export's index if there is one (optional:
    without it every record is found from its name, s_<offset>_<w>x<h>.png, in the
    archive itself)."""
    import csv
    if not CG_MAP.exists():
        return [], {}
    index_file = repo.OUTPUT / "steam_images" / "index.json"
    index = {e["file"]: e for e in json.loads(index_file.read_text(encoding="utf-8"))} if index_file.exists() else {}
    with open(CG_MAP, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t")), index


def _steam_wants(rows: list, index: dict, steam: _SteamArchives) -> tuple[list, dict]:
    """The Steam records _steam_records needs located: ([(path, offset)], {item: pixels})."""
    want, size = [], {}
    for row in rows:
        mt = STEAM_NAME.match(row["steam_en"])
        if index.get(row["steam_en"]) is None and mt:
            off = int(mt[2], 16)
            if not _is_short_sprite(steam.maps[mt[1]], off):
                want.append((steam.files[mt[1]], off))
                size[want[-1]] = int(mt[3]) * int(mt[4])
    return want, size


def _steam_records(rows: list, index: dict, steam: _SteamArchives, found: dict) -> dict:
    """360 file name -> (Steam English record bytes, width, height), from the CG table."""
    out = {}
    for row in rows:
        e = index.get(row["steam_en"])
        if e is not None:
            rec = steam.maps["s"][e["offset"]:e["offset"] + e["extent"]]
            out[row["x360"]] = (XI.to_pc_record(rec, e["variant"]), e["width"], e["height"])
            continue
        # a record the Steam exporter skips: short-header sprite, 360-style (40 c0)
        # 6/7/6 record, or one in the .002 volume / the overlay
        mt = STEAM_NAME.match(row["steam_en"])
        m, off = steam.maps[mt[1]], int(mt[2], 16)
        if _is_short_sprite(m, off):
            L = int.from_bytes(m[off + 0x1D:off + 0x21], "little")
            rec = bytes(m[off:off + 0x29 + L + 2])
        else:
            variant, extent = _located(found, steam.files[mt[1]], off)
            if variant in ("sprite", "embedded"):
                raise ValueError(f"{row['steam_en']}: unexpected {variant} record")
            rec = XI.to_pc_record(m[off:off + extent], variant)
        out[row["x360"]] = (rec, int(mt[3]), int(mt[4]))
    return out


def _prepare_edit(f: str, game: Path, maps: dict, found: dict, raw: dict, edit_dir: Path):
    """One file's place and its encode job: ((f, vol, off, w, h, variant, extent,
    original record), job). The job is ("raw", Steam record) for a copied Steam CG,
    else (f, template, RGBA bytes, kind) for encode_all."""
    from PIL import Image
    mt = NAME.match(f)
    if not mt:
        raise ValueError(f"{f}: name must be <a|b>_<OFFSET>_<w>x<h>.png as exported")
    vol = XI.VOLUMES[mt[1]]
    off, w, h = int(mt[2], 16), int(mt[3]), int(mt[4])
    variant, extent = _located(found, game / vol, off)
    original = maps[vol][off:off + extent]
    place = (f, vol, off, w, h, variant, extent, original)
    if f in raw:                                  # Steam record, copied as it is
        rec, sw, sh = raw[f]
        if (sw, sh) != (w, h):
            raise ValueError(f"{f}: Steam record is {sw}x{sh}")
        return place, ("raw", rec)
    if variant == "embedded":
        raise ValueError(f"{f}: record with an embedded object; only Steam records can replace it")
    template = XI.to_pc_record(original, variant)
    hd = D.parse_standard_cr6ti_record(template)
    if (hd.width, hd.height) != (w, h):
        raise ValueError(f"{f}: name says {w}x{h}, record is {hd.width}x{hd.height}")
    im = Image.open(edit_dir / f).convert("RGBA")
    if im.size != (w, h):
        raise ValueError(f"{f}: PNG is {im.size[0]}x{im.size[1]}, must stay {w}x{h}")
    if tuple(template[0x17:0x1A]) != (7, 7, 7):
        raise ValueError(f"{f}: template has {tuple(template[0x17:0x1A])}-bit channels; only 7/7/7 is supported")
    # draw rectangle: the new picture's visible pixels (the Japanese one's
    # rectangle would crop longer English text)
    bbox = im.getchannel("A").getbbox() or (0, 0, w, h)
    if hd.kind == 2:
        bbox = (0, 0, w, h)
    template = bytearray(template)
    template[0x0A:0x12] = struct.pack("<hhHH", bbox[0], bbox[1], bbox[2] - bbox[0], bbox[3] - bbox[1])
    return place, (f, bytes(template), im.tobytes(), hd.kind)


def _find_object(f: str, g: int, extent: int, hays: list, present: set, pair) -> tuple[int, int]:
    """(back, tail): the object that references the record at global offset g starts
    `back` bytes before it and ends `tail` bytes after it. hays = the TOC and the
    script plaintexts; present = the candidate pairs that occur in them at all."""
    # the referenced object: starts <= 8 bytes before the record, ends with it
    hits = []
    for back in range(0, 9, 1):
        s = g - back
        if s % 2:
            continue
        pr = pair(s, extent + back)
        n = sum(hay.count(pr) for hay in hays) if pr in present else 0
        if n:
            hits.append((back, n))
    if hits:
        if len(hits) != 1:
            raise ValueError(f"{f}: referenced object not found uniquely ({hits}); "
                             "this image is probably nested inside another object")
        return hits[0][0], 0
    # some images sit inside a wrapper object (seen: 52-byte header with the size in
    # pixels, the record, 28 bytes of padding). Neither part stores the record's
    # length, so the wrapper is kept as it is.
    found = set()
    for back in range(0, 65, 1):
        s = g - back
        if s % 2:
            continue
        eo = pair(s, 0)[:4]
        for hay in hays:
            i = hay.find(eo)
            while i >= 0:
                size = crypto.decode_extent_size(int.from_bytes(hay[i + 4:i + 8], "little"))
                if extent + back <= size <= extent + back + 64:
                    found.add((back, size - extent - back))
                i = hay.find(eo, i + 1)
    if len(found) != 1:
        raise ValueError(f"{f}: referenced object not found uniquely ([]); "
                         "this image is probably nested inside another object")
    return found.pop()


def load_edits(game: Path, plain_dir: str, bases: dict, pair, edit_dir: Path = EDITS) -> list[ImageEdit]:
    """Encode every PNG in edit_dir (and copy every Steam CG record) and find the
    object each one replaces."""
    rows, index = _cg_rows()
    files = sorted(f for f in os.listdir(edit_dir) if f.lower().endswith(".png")) if edit_dir.is_dir() else []
    clash = set(files) & {row["x360"] for row in rows}
    if clash:
        raise ValueError(f"both an edited PNG and a Steam CG for: {sorted(clash)[:5]}")
    files = sorted(set(files) | {row["x360"] for row in rows})
    if not files:
        return []
    plains = [Path(plain_dir, f).read_bytes() for f in sorted(os.listdir(plain_dir))]
    handles, maps = {}, {}
    for vol in XI.VOLUMES.values():
        handles[vol] = open(game / vol, "rb")
        maps[vol] = mmap.mmap(handles[vol].fileno(), 0, access=mmap.ACCESS_READ)
    hays = [maps["muvluv13.rio"][:TOC_SCAN]] + plains     # where references live
    out = []
    try:
        with _SteamArchives() as steam:
            # every record to be replaced or copied: its place and layout, all checked
            # in one parallel run up front
            want, size = _steam_wants(rows, index, steam)
            for f in files:
                mt = NAME.match(f)
                if mt:
                    want.append((game / XI.VOLUMES[mt[1]], int(mt[2], 16)))
                    size[want[-1]] = int(mt[3]) * int(mt[4])
            found = locate_all(want, size)
            raw = _steam_records(rows, index, steam, found)
        prepared, jobs = zip(*(_prepare_edit(f, game, maps, found, raw, edit_dir) for f in files))
        encoded = iter(encode_all([j for j in jobs if j[0] != "raw"]))
        # which candidate reference pairs occur anywhere in the TOC and scripts, found
        # in one pass; the exact counts are then taken only for those (a pair that
        # occurs nowhere has count 0, so the result is the same as counting all)
        cands = set()
        for (f, vol, off, w, h, variant, extent, original) in prepared:
            g = bases[vol] + off
            cands.update(pair(g - back, extent + back) for back in range(0, 9) if (g - back) % 2 == 0)
        present = _occurring(cands, hays)
        for (f, vol, off, w, h, variant, extent, original), job in zip(prepared, jobs):
            if job[0] == "raw":
                # the 360 record is the PC one with its own first 3 bytes
                steam_sprite = job[1][0x12] == 3 and job[1][0x1A] in (3, 4)
                if (variant == "sprite") != steam_sprite:
                    raise ValueError(f"{f}: sprite record on one side only")
                rec = _steam_sprite_to_360(job[1]) if steam_sprite else job[1]
                new_rec, expected = _pc_to_360(rec, original, variant), b""
            else:
                pc, expected = next(encoded)
                new_rec = _pc_to_360(pc, original, variant)
            back, tail = _find_object(f, bases[vol] + off, extent, hays, present, pair)
            m = maps[vol]
            prefix = m[off - back:off]
            suffix = m[off + extent:off + extent + tail]
            out.append(ImageEdit(f, vol, off, off - back, extent + back + tail, prefix + new_rec + suffix,
                                 expected, w, h, variant, job[0] == "raw"))
    finally:
        for mm in maps.values():
            mm.close()
        for fh in handles.values():
            fh.close()
    return out


def _make_step_counter(kind: int):
    import inspect
    fn = D._decode_kind2 if kind == 2 else D._decode_kind3
    src = inspect.getsource(fn).replace(f"def _decode_kind{kind}(", f"def _count_kind{kind}(")
    if kind == 2:
        old = """                    dg = max(-128, min(127, dg + (prediction // 2)))
                    dr = db = dg
                    r = _clamp8(r + dr * 2)
                    g = _clamp8(g + dg * 2)
                    b = _clamp8(b + db * 2)
                    r = _clamp8(r + bits.signed() * 2)
                    b = _clamp8(b + bits.signed() * 2)"""
        new = """                    COUNT[0] += not -128 <= dg + (prediction // 2) <= 127
                    dg = max(-128, min(127, dg + (prediction // 2)))
                    dr = db = dg
                    COUNT[0] += not 0 <= g + dg * 2 <= 254
                    r = _clamp8(r + dr * 2)
                    g = _clamp8(g + dg * 2)
                    b = _clamp8(b + db * 2)
                    _rr = bits.signed(); _bb = bits.signed()
                    COUNT[0] += not 0 <= min(r, 254) + _rr * 2 <= 254
                    COUNT[0] += not 0 <= min(b, 254) + _bb * 2 <= 254
                    r = _clamp8(r + _rr * 2)
                    b = _clamp8(b + _bb * 2)"""
    else:
        old = """                dg = max(-128, min(127, prediction // 2 + bits.signed()))
                r = _clamp8(r + dg * 2)
                g = _clamp8(g + dg * 2)
                b = _clamp8(b + dg * 2)
                r = _clamp8(r + bits.signed() * 2) & 0xFE
                b = _clamp8(b + bits.signed() * 2) & 0xFE"""
        new = """                _s = prediction // 2 + bits.signed()
                COUNT[0] += not -128 <= _s <= 127
                dg = max(-128, min(127, _s))
                COUNT[0] += not 0 <= g + dg * 2 <= 254
                r = _clamp8(r + dg * 2)
                g = _clamp8(g + dg * 2)
                b = _clamp8(b + dg * 2)
                _rr = bits.signed(); _bb = bits.signed()
                COUNT[0] += not 0 <= min(r, 254) + _rr * 2 <= 254
                COUNT[0] += not 0 <= min(b, 254) + _bb * 2 <= 254
                r = _clamp8(r + _rr * 2) & 0xFE
                b = _clamp8(b + _bb * 2) & 0xFE"""
    if old not in src:
        raise RuntimeError("AgeReVerse decoder changed; update _make_step_counter")
    ns = dict(vars(D))
    ns["COUNT"] = [0]
    exec(src.replace(old, new), ns)        # noqa: S102 - our own transformed copy
    return ns[f"_count_kind{kind}"], ns["COUNT"]


_COUNTERS = {k: _make_step_counter(k) for k in (2, 3)}


def count_unsafe_steps(pc_record: bytes) -> int:
    """Colour steps that leave 0..254 or clamp the shared delta (must be 0)."""
    hd = D.parse_standard_cr6ti_record(pc_record)
    fn, count = _COUNTERS[hd.kind]
    count[0] = 0
    fn(pc_record[0x2C:0x2C + hd.payload_length], hd)
    return count[0]


def decode_object(data: bytes, edit: ImageEdit) -> bytes:
    """RGBA of an object written by the patcher (for verification)."""
    back = edit.img_off - edit.obj_off
    rec = data[back:]
    return D.decode_standard_cr6ti_record(XI.to_pc_record(rec, edit.variant)).rgba


if __name__ == "__main__":
    import sys
    import x360_patch as P
    game = Path(sys.argv[1])
    bases = {"muvluv13.rio": 0, "muvluv13.rio.002": (game / "muvluv13.rio").stat().st_size}
    for e in load_edits(game, str(repo.PLAIN), bases, P.pair):
        print(f"{e.file}: object 0x{e.obj_off:X} size {e.old_extent} -> {len(e.new_object)}")
