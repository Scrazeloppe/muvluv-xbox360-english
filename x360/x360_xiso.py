#!/usr/bin/env python3
"""Write a game folder as an Xbox 360 disc image (.iso), for iso2god and the like.

    python x360/x360_xiso.py create <game folder> <image.iso>

The image is the game partition alone (as `extract-xiso -c` makes them), in the
Xbox file system (XDVDFS) that x360_disc.py reads; its docstring has the format.
Layout written here:
    sectors 0-31     zeros
    sector 32        volume descriptor: "MICROSOFT*XBOX*MEDIA", root directory's
                     sector and size, a timestamp (0, so a build is repeatable),
                     zeros, and the magic again in the last 20 bytes
    then             every directory table (breadth first), then every file, each
                     starting on a 2048-byte sector, in path order
    the end          zeros up to a multiple of 64 KiB
A directory table is a binary search tree over its entries, ordered by name
without regard to case (names compared upper-cased, as the Xbox looks them up),
balanced, root entry first. An entry never crosses a sector boundary; 0xFF fills
the gaps and the end of the table. Files get attribute 0x20, directories 0x10.

The image is written to <image>.partial and renamed when complete. Every file is
read back from the finished image (x360_disc.Iso) and compared with the folder.
"""
from __future__ import annotations
import repo  # noqa: F401

import argparse
import os
import shutil
import struct
import sys
from pathlib import Path

import x360_disc

SECTOR = x360_disc.SECTOR
MAGIC = x360_disc.MAGIC
END_ALIGN = 0x10000
ATTR_DIR, ATTR_FILE = 0x10, 0x20


class XisoError(Exception):
    pass


def _key(name: str) -> str:
    return name.upper()


class Dir:
    def __init__(self, path: Path):
        self.path = path
        self.children: list = []   # (name, Dir | Path)
        self.sector = 0
        self.table = b""


def _scan(folder: Path) -> Dir:
    def walk(p: Path) -> Dir:
        d = Dir(p)
        for c in sorted(p.iterdir(), key=lambda c: _key(c.name)):
            try:
                c.name.encode("ascii")
            except UnicodeEncodeError:
                raise XisoError(f"{c}: the Xbox file system only takes plain ASCII names")
            if len(c.name) > 255:
                raise XisoError(f"{c}: the name is too long for a disc image")
            if c.is_dir():
                d.children.append((c.name, walk(c)))
            elif c.is_file():
                if c.stat().st_size >= 1 << 32:
                    raise XisoError(f"{c}: a file on a disc image must be under 4 GB")
                d.children.append((c.name, c))
        keys = [_key(n) for n, _ in d.children]
        if len(set(keys)) != len(keys):
            raise XisoError(f"{p}: two names differ only in case, which the Xbox can't tell apart")
        return d
    return walk(folder)


def _entry_size(name: str) -> int:
    return (14 + len(name) + 3) & ~3


def _table_layout(children: list) -> tuple[list, int]:
    """Place a balanced tree of the (sorted) children: returns, in the order they are
    written, (child index, byte offset, left index or None, right index or None),
    and the table's size in bytes (whole sectors)."""
    order = []

    def place(lo: int, hi: int):
        if lo >= hi:
            return None
        mid = (lo + hi) // 2
        node = [mid, 0, None, None]
        order.append(node)
        node[2] = place(lo, mid)
        node[3] = place(mid + 1, hi)
        return mid
    place(0, len(children))
    at = 0
    for node in order:
        size = _entry_size(children[node[0]][0])
        if at // SECTOR != (at + size - 1) // SECTOR:   # never across a sector boundary
            at = (at // SECTOR + 1) * SECTOR
        node[1] = at
        at += size
    return order, max(SECTOR, -(-at // SECTOR) * SECTOR)


def create(folder: Path, image: Path, log=sys.stdout) -> None:
    folder, image = Path(folder), Path(image)
    if not (folder / "default.xex").is_file():
        raise XisoError(f"{folder} has no default.xex")
    root = _scan(folder)

    # directory tables first (breadth first), each on its own sectors
    dirs, queue = [], [root]
    while queue:
        d = queue.pop(0)
        dirs.append(d)
        queue += [c for _, c in d.children if isinstance(c, Dir)]
    sector = 33
    layouts = {}
    for d in dirs:
        layouts[id(d)] = _table_layout(d.children)
        d.sector = sector
        sector += layouts[id(d)][1] // SECTOR
    # then the files, in path order
    files = []
    for d in dirs:
        files += [(c, c.stat().st_size) for _, c in d.children if isinstance(c, Path)]
    files.sort(key=lambda f: str(f[0].relative_to(folder)).upper())
    where = {}
    for p, size in files:
        where[p] = sector
        sector += -(-size // SECTOR)
    total = -(-sector * SECTOR // END_ALIGN) * END_ALIGN

    free = shutil.disk_usage(image.parent if image.parent.exists() else Path.cwd()).free
    if free < total + (64 << 20):
        raise XisoError(f"not enough disk space for the disc image: it needs {total / 2**30:.1f} GB "
                        f"on {image.anchor or image}, {free / 2**30:.1f} GB is free")

    # the tables' bytes
    for d in dirs:
        order, size = layouts[id(d)]
        table = bytearray(b"\xff" * size)
        offset = {node[0]: node[1] for node in order}
        for idx, at, left, right in order:
            name, c = d.children[idx]
            if isinstance(c, Dir):
                sec, n, attr = c.sector, layouts[id(c)][1], ATTR_DIR
            else:
                sec, n, attr = where[c], c.stat().st_size, ATTR_FILE
            raw = name.encode("ascii")
            struct.pack_into("<HHIIBB", table, at,
                             offset[left] // 4 if left is not None else 0,
                             offset[right] // 4 if right is not None else 0,
                             sec, n, attr, len(raw))
            table[at + 14:at + 14 + len(raw)] = raw
        d.table = bytes(table)

    image.parent.mkdir(parents=True, exist_ok=True)
    part = image.with_name(image.name + ".partial")
    print(f"writing {image} ({total / 2**30:.2f} GB, {len(files)} files, {len(dirs)} folders)", file=log, flush=True)
    try:
        _write(folder, part, total, root, dirs, files, where, log)
        verify(folder, part, log)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, image)
    print(f"wrote {image}", file=log, flush=True)


def _write(folder, part, total, root, dirs, files, where, log=sys.stdout) -> None:
    with open(part, "wb") as w:
        w.truncate(total)
        vd = bytearray(SECTOR)
        vd[0:20] = MAGIC
        struct.pack_into("<IIQ", vd, 20, root.sector, len(root.table), 0)
        vd[SECTOR - 20:] = MAGIC
        w.seek(32 * SECTOR)
        w.write(vd)
        for d in dirs:
            w.seek(d.sector * SECTOR)
            w.write(d.table)
        for p, size in files:
            w.seek(where[p] * SECTOR)
            with open(p, "rb") as r:
                copied = 0
                while chunk := r.read(8 << 20):
                    w.write(chunk)
                    copied += len(chunk)
            if copied != size:
                raise XisoError(f"{p} changed while it was being written")
            print(f"  {p.relative_to(folder).as_posix()} ({size} bytes)", file=log, flush=True)


def verify(folder: Path, image: Path, log=sys.stdout) -> None:
    """Read every file back from the image and compare it with the folder."""
    want = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    with x360_disc.Iso(image) as iso:
        got = [path for path, _, _ in iso.files]
        if sorted(got) != want:
            raise XisoError("the disc image's file list doesn't match the folder")
        for path, offset, size in iso.files:
            src = folder / path
            if src.stat().st_size != size:
                raise XisoError(f"{path}: wrong size in the disc image")
            iso.f.seek(offset)
            with open(src, "rb") as r:
                left = size
                while left:
                    a = r.read(min(left, 8 << 20))
                    if iso.f.read(len(a)) != a:
                        raise XisoError(f"{path}: the disc image's copy differs from the folder")
                    left -= len(a)
    print(f"read back all {len(want)} files from the disc image: identical", file=log, flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="write a game folder as a disc image")
    c.add_argument("folder", type=Path)
    c.add_argument("image", type=Path)
    a = ap.parse_args()
    try:
        create(a.folder, a.image)
    except (XisoError, x360_disc.DiscError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
