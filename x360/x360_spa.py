#!/usr/bin/env python3
"""English achievements: the title's SPA (XDBF) resource inside default.xex.

The xex carries one resource, named after the title ID, listed in optional header
0x2FF (name, image address, size). It is an XDBF file:
  header   "XDBF", version, entry table length, entry count, free table length,
           free count (u32 each, big-endian)
  entries  namespace u16, id u64, offset u32, size u32 (offset from the data start)
  free     offset u32, size u32
  data     starts at 24 + 18 * entry table length + 8 * free table length
Namespace 1 holds the metadata blocks (XACH achievements, XSTC default language,
...), namespace 2 the images and namespace 3 the string tables, one per language
(id = locale). Muv-Luv has a single string table, locale 2 (Japanese), which is
also the default (XSTC), so a console in any language shows it. We replace its
strings in place with English and keep it the only table.

String table XSTR: magic, version u32, size u32, count u16, then per string
id u16, length u16, UTF-8 bytes. XACH: magic, version u32, size u32, count u16,
then 36-byte entries: achievement id u16, name sid u16, achieved-description sid
u16, unachieved-description sid u16, image id u32, gamerscore u16, u16, flags u32,
16 bytes.

The English is data/x360_achievements.tsv (sid, sha256, en). sha256 is the
checksum of the original UTF-8 string, so no game text is kept here; a mismatch
stops the build. Strings not listed (the ones already in Latin letters and the
unused matchmaking labels) stay as they are. The `en` column uses the escapes of
x360_textref.resolve.

When the string table changes length, every data block after it moves by the
difference, and so does the free entry that marks the end of the data. The
resource grows into the zero bytes stored after it in the same compression block
of the xex (about 6.7 KB), so the compression blocks don't change; the new size is
written to header 0x2FF, which the header digest covers (x360_xex rehashes it).

Profiles keep their own copy of a title's achievement text (the title's GPD), so
a profile that already played the Japanese game may keep showing the Japanese.

    python x360_spa.py list default.xex      every string: sid, use, sha256, text
    python x360_spa.py check default.xex     is every table string in English?
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths)

import argparse
import hashlib
import struct
import sys

import x360_textref

TABLE = repo.DATA / "x360_achievements.tsv"
HEADER = 0x2FF
LOCALE = 2
NAME_MAX, DESC_MAX = 32, 100          # XLAST limits, in characters


def _tag(s: bytes) -> int:
    return int.from_bytes(s, "big")


XACH, XSTC = _tag(b"XACH"), _tag(b"XSTC")


class Spa:
    def __init__(self, data: bytes):
        if data[:4] != b"XDBF":
            raise ValueError("SPA resource is not XDBF")
        self.data = bytearray(data)
        _, _, self.etl, self.ec, self.ftl, self.fc = struct.unpack_from(">4sIIIII", data, 0)
        self.base = 24 + 18 * self.etl + 8 * self.ftl
        self.entries = [list(struct.unpack_from(">HQII", data, 24 + 18 * i)) for i in range(self.ec)]
        fo = 24 + 18 * self.etl
        self.free = [list(struct.unpack_from(">II", data, fo + 8 * i)) for i in range(self.fc)]

    def find(self, ns: int, eid: int) -> list:
        for e in self.entries:
            if e[0] == ns and e[1] == eid:
                return e
        raise KeyError(f"SPA entry {ns}/{eid:#x} not found")

    def blob(self, ns: int, eid: int) -> bytes:
        _, _, o, s = self.find(ns, eid)
        return bytes(self.data[self.base + o:self.base + o + s])

    def end(self) -> int:
        return self.base + max([o + s for _, _, o, s in self.entries] + [o + s for o, s in self.free])

    def strings(self, locale: int = LOCALE) -> dict[int, str]:
        return {i: b.decode("utf-8") for i, b in parse_xstr(self.blob(3, locale))[1]}

    def uses(self) -> dict[int, str]:
        """sid -> 'name' / 'desc' for the strings the achievements use."""
        a = self.blob(1, XACH)
        out = {}
        for k in range(struct.unpack_from(">H", a, 12)[0]):
            _, name, got, todo = struct.unpack_from(">HHHH", a, 14 + 36 * k)
            out[name] = "name"
            out[got] = out[todo] = "desc"
        return out

    def replace(self, ns: int, eid: int, new: bytes) -> None:
        """Replace one data block; blocks after it (and the free list) move."""
        e = self.find(ns, eid)
        start, old = self.base + e[2], e[3]
        delta = len(new) - old
        self.data[start:start + old] = new
        for f in self.entries:
            if f is not e and f[2] > e[2]:
                f[2] += delta
        for f in self.free:
            if f[0] > e[2]:
                f[0] += delta
        e[3] = len(new)
        for i, f in enumerate(self.entries):
            struct.pack_into(">HQII", self.data, 24 + 18 * i, *f)
        for i, f in enumerate(self.free):
            struct.pack_into(">II", self.data, 24 + 18 * self.etl + 8 * i, *f)


def parse_xstr(b: bytes) -> tuple[tuple, list[tuple[int, bytes]]]:
    magic, ver, size, n = struct.unpack_from(">4sIIH", b, 0)
    if magic != b"XSTR":
        raise ValueError("not an XSTR string table")
    out, p = [], 14
    for _ in range(n):
        i, ln = struct.unpack_from(">HH", b, p)
        out.append((i, b[p + 4:p + 4 + ln]))
        p += 4 + ln
    if p != len(b):
        raise ValueError("XSTR string table has trailing bytes")
    return (ver, size - len(b)), out


def build_xstr(head: tuple, strings: list[tuple[int, bytes]]) -> bytes:
    ver, size_bias = head
    body = b"".join(struct.pack(">HH", i, len(s)) + s for i, s in strings)
    n = 14 + len(body)
    return struct.pack(">4sIIH", b"XSTR", ver, n + size_bias, len(strings)) + body


def load_table() -> dict[int, tuple[str, str]]:
    return {int(r["sid"]): (r["sha256"], x360_textref.resolve(r["en"]))
            for r in x360_textref.read_table(TABLE)}


def resource(x) -> tuple[int, int, int]:
    """(entry offset in the xex header, image address, size) of the SPA resource."""
    off = x.headers[HEADER]
    n = (struct.unpack_from(">I", x.data, off)[0] - 4) // 16
    for i in range(n):
        name, va, size = struct.unpack_from(">8sII", x.data, off + 4 + 16 * i)
        if name.rstrip(b"\0") == b"465607E5":
            return off + 4 + 16 * i, va, size
    raise ValueError("no SPA resource 465607E5 in the xex")


def stored_end(x, at: int) -> int:
    """End of the stored (not compressed-away) bytes of the block holding `at`."""
    pos = 0
    for data_size, zero_size in x.blocks:
        if pos <= at < pos + data_size:
            return pos + data_size
        pos += data_size + zero_size
    raise ValueError(f"image offset 0x{at:X} is not in stored data")


def english(spa: Spa) -> Spa:
    """A copy of the SPA with the table's English in the string table."""
    table, uses = load_table(), spa.uses()
    head, strings = parse_xstr(spa.blob(3, LOCALE))
    have = {i for i, _ in strings}
    for sid in table:
        if sid not in have:
            raise ValueError(f"achievement string {sid} not in the SPA (different game?)")
    out = []
    for i, s in strings:
        if i in table:
            sha, en = table[i]
            if hashlib.sha256(s).hexdigest() != sha:
                raise ValueError(f"achievement string {i}: checksum differs (different game?)")
            limit = {"name": NAME_MAX, "desc": DESC_MAX}.get(uses.get(i))
            if limit and len(en) > limit:
                raise ValueError(f"achievement string {i}: {len(en)} characters, the limit is {limit}")
            s = en.encode("utf-8")
        out.append((i, s))
    new = Spa(bytes(spa.data[:spa.end()]))
    new.replace(3, LOCALE, build_xstr(head, out))
    new.data = new.data[:new.end()]
    return new


def apply(img: bytearray, x, base: int) -> int:
    """Write the English SPA into the decompressed image and its size into the
    xex header. Returns the new size."""
    entry, va, size = resource(x)
    off = va - base
    spa = Spa(bytes(img[off:off + size]))
    if spa.end() != size:
        raise ValueError("SPA size differs from its resource entry")
    new = english(spa).data
    limit = stored_end(x, off)
    if off + len(new) > limit:
        raise ValueError(f"English SPA needs {off + len(new) - limit} bytes more than the xex has room for")
    if any(img[off + size:off + max(size, len(new))]):
        raise ValueError("bytes after the SPA are not free")
    img[off:off + max(size, len(new))] = new + bytes(max(0, size - len(new)))
    struct.pack_into(">I", x.data, entry + 12, len(new))
    return len(new)


def check(old: Spa, new: Spa) -> None:
    """Everything but the string table is unchanged; every table string is English."""
    if [(e[0], e[1]) for e in old.entries] != [(e[0], e[1]) for e in new.entries]:
        raise AssertionError("SPA entry list changed")
    for ns, eid, _, _ in old.entries:
        if (ns, eid) != (3, LOCALE) and old.blob(ns, eid) != new.blob(ns, eid):
            raise AssertionError(f"SPA block {ns}/{eid:#x} changed")
    got = new.strings()
    for sid, (_, en) in load_table().items():
        if got.get(sid) != en:
            raise AssertionError(f"achievement string {sid} is not the English")
    if set(got) != set(old.strings()):
        raise AssertionError("string ids changed")


def read(path: str) -> Spa:
    import x360_xex
    x = x360_xex.Xex(open(path, "rb").read())
    img = x.image(x.payload())
    _, va, size = resource(x)
    off = va - x360_xex.IMAGE_BASE
    return Spa(bytes(img[off:off + size]))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["list", "check"])
    ap.add_argument("xex")
    a = ap.parse_args()
    spa = read(a.xex)
    if a.command == "list":
        sys.stdout.reconfigure(encoding="utf-8")
        uses = spa.uses()
        for i, s in parse_xstr(spa.blob(3, LOCALE))[1]:
            print(f"{i}\t{uses.get(i, '')}\t{hashlib.sha256(s).hexdigest()}\t{s.decode('utf-8')}")
        return 0
    got, bad = spa.strings(), 0
    for sid, (_, en) in load_table().items():
        if got.get(sid) != en:
            print(f"string {sid}: not the English")
            bad += 1
    print("FAIL" if bad else f"PASS: {len(load_table())} achievement strings in English")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
