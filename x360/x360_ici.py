#!/usr/bin/env python3
"""Read / rewrite the Xbox 360 muvluv13.rio.ici with field positions.

Same grammar as rUGP.tools.catalog.rio_inventory.parse_ici, but records where
each volume's size fields, per-block table and block bitmap live in the
decrypted payload so a grown volume can be declared.

    python x360_ici.py "...\\muvluv13.rio.ici"      (prints the layout)
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import rUGP.tools.catalog.rio_inventory as ri
from rUGP.formats.rio import crypto

BLOCK = 0x10000


@dataclass
class ArcLayout:
    name: str
    offset_units: int
    size: int
    size_pos: int          # i64 rio_size
    table_count: int
    table_pos: int         # count * 4 bytes
    bitmap_pos: int
    bitmap_len: int


def decode(raw: bytes) -> tuple[bytes, bytes]:
    blk = crypto.decode_encrypted_block(raw, crypto.ICI_KEY)
    if blk.consumed != len(raw):
        raise ValueError("unexpected data after the ICI block")
    return crypto.decrypt_ici_payload(blk.plaintext), blk.header


def encode(plain: bytes, header: bytes | None = None) -> bytes:
    return crypto.encode_encrypted_block(crypto.encrypt_ici_payload(plain), crypto.ICI_KEY, header)


def layout(dec: bytes) -> list[ArcLayout]:
    r = ri.Reader(dec)
    if r.u32() != ri.ICI_SIGNATURE:
        raise ValueError("bad ICI signature")
    version = r.u16()
    if 0x10 <= version <= 0x3FFF and version >= 0x11:
        r.u16()
    elif not (0x10 <= version <= 0x3FFF):
        r.seek(r.pos - 2)
    if r.u16() != 0xFFFF:
        raise ValueError("bad root tag")
    r.u16()
    r.bytes(r.u16())
    if r.count() != 0:
        raise ValueError("unexpected class list")
    ov = r.i32()
    r.i32(); r.u8(); r.u8()
    if ov >= 10:
        r.i32(); r.i32()
    r.i32(); r.i32(); r.i32()
    if ov >= 6:
        r.i32(); r.i32(); r.i32()
    if ov >= 8:
        r.i32()
    r.string(); r.i32(); r.string(); r.i32()
    r.string(); r.string(); r.string(); r.i32(); r.string()
    for _ in range(r.count()):
        r.string()
    r.i32()
    if ov >= 9:
        r.string()
    if ov >= 7:
        r.string()
    if ov >= 5:
        r.i32()
    arcs = []
    for _ in range(r.count()):
        if not r.u8():
            continue
        v = r.u16()
        if v >= 7:
            r.i32(); r.i32(); r.u8(); r.string()
        for _ in range(5):
            r.string()
        r.i64(); r.i64()
        if v < 6:
            r.i32(); r.i32()
        else:
            r.i32()
        name = r.string()
        off = r.i64()
        size_pos = r.pos
        size = r.i64()
        if v < 6:
            r.i64()
        r.i32(); r.string()
        for _ in range(5):
            r.i32()
        r.string()
        count = r.count()
        table_pos = r.pos
        r.bytes(count * 4)
        blen = (((size + BLOCK - 1) >> 16) + 7) >> 3
        bpos = r.pos
        r.bytes(blen)
        arcs.append(ArcLayout(name, off, size, size_pos, count, table_pos, bpos, blen))
    return arcs


def grow_volume(dec: bytes, arc_index: int, new_size: int) -> tuple[bytes, list[int]]:
    """Declare a larger size for one volume.

    Rewrites every i64 copy of the old size (the retail file has two per
    volume) and extends the volume's block bitmap with zero bits (all retail
    bitmaps are entirely zero). The payload ends with random-looking padding
    up to a fixed 6,144 bytes; any bitmap growth is taken out of that padding
    so the payload length, and the .ici file size, stay unchanged.
    """
    arcs = layout(dec)
    a = arcs[arc_index]
    if new_size < a.size:
        raise ValueError("volumes can only grow")
    out = bytearray(dec)
    old = struct.pack("<q", a.size)
    new = struct.pack("<q", new_size)
    hits = [i for i in range(len(out) - 7) if out[i:i + 8] == old]
    for i in hits:
        out[i:i + 8] = new
    new_len = (((new_size + BLOCK - 1) >> 16) + 7) >> 3
    grow = new_len - a.bitmap_len
    end = arcs[-1].bitmap_pos + arcs[-1].bitmap_len
    if grow > len(out) - end:
        raise ValueError("not enough ICI padding for the larger bitmap")
    bitmap = bytes(out[a.bitmap_pos:a.bitmap_pos + a.bitmap_len]) + bytes(grow)
    out[a.bitmap_pos:a.bitmap_pos + a.bitmap_len] = bitmap
    if grow:
        del out[len(out) - grow:]
    if len(out) != len(dec):
        raise AssertionError("ICI payload length changed")
    check = layout(bytes(out))[arc_index]
    if check.size != new_size or check.bitmap_len != new_len:
        raise AssertionError("ICI rewrite did not parse back")
    return bytes(out), hits


def main() -> int:
    dec, _ = decode(Path(sys.argv[1]).read_bytes())
    for a in layout(dec):
        bm = dec[a.bitmap_pos:a.bitmap_pos + a.bitmap_len]
        print(f"{a.name}: offset_units={a.offset_units} size={a.size} size@{a.size_pos} "
              f"table count={a.table_count} @{a.table_pos} bitmap {a.bitmap_len} bytes @{a.bitmap_pos} "
              f"(all set: {all(x == 0xFF for x in bm[:-1])}, last byte {bm[-1]:08b})")
        blocks = (a.size + BLOCK - 1) >> 16
        print(f"   blocks={blocks}; table entries == blocks: {a.table_count == blocks}; "
              f"first table u32s {[hex(x) for x in struct.unpack_from('<4I', dec, a.table_pos)] if a.table_count >= 4 else ''}")
    print("payload length", len(dec))
    return 0


if __name__ == "__main__":
    sys.exit(main())
