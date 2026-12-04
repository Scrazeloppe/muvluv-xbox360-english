#!/usr/bin/env python3
"""The player's Xbox 360 Muv-Luv: read a disc image (.iso) and check the game files.

    python x360/x360_disc.py extract <game.iso> --out <folder>
    python x360/x360_disc.py check <folder>
    python x360/x360_disc.py list <game.iso>
    python x360/x360_disc.py hashes <folder>      (maintainers: writes data/x360_disc.json)

Disc images use the Xbox file system (XDVDFS). An image is either the game
partition alone or a whole disc, where the partition starts at a fixed offset
(0x18300000 on original Xbox discs, 0xFD90000 on XGD2, 0x2080000 on XGD3). The
partition's volume descriptor sits at +0x10000: the magic "MICROSOFT*XBOX*MEDIA",
then the root directory's sector and size (little-endian u32s, 2048-byte sectors
counted from the partition start).

A directory is a binary tree of entries, each 4-byte aligned:
    u16 left, u16 right   (offsets of the subtrees, in 4-byte units; 0 = none)
    u32 sector, u32 size, u8 attributes (0x10 = directory), u8 name length, name
Bytes 0xFF fill the rest of a sector that has no room for the next entry.

`extract` writes every file to <folder> and, once all are written, a marker
(.source.json: the image's path, size and time) so an unchanged image is not
extracted again. `check` confirms the title ID (465607E5) in default.xex and the
size and sha256 of the files the build reads, against data/x360_disc.json (only
sizes and hashes, no game content); a pass is remembered in
output/x360_disc_check.json until those files change.
"""
from __future__ import annotations
import repo  # noqa: F401

import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
from pathlib import Path

SECTOR = 2048
MAGIC = b"MICROSOFT*XBOX*MEDIA"
PARTITIONS = (0, 0xFD90000, 0x2080000, 0x18300000)   # game partition offsets: xiso, XGD2, XGD3, XGD1
TITLE_ID = 0x465607E5
EXPECTED = repo.DATA / "x360_disc.json"
CHECKED = repo.OUTPUT / "x360_disc_check.json"
DISC = repo.OUTPUT / "x360_disc"   # where the build unpacks a disc image (always ours to replace)
MARKER, BUSY = ".source.json", ".extracting"
# the files the build reads (the rest is copied unchanged)
CHECKED_FILES = ("default.xex", "game/muvluv13.rio", "game/muvluv13.rio.002", "game/muvluv13.rio.ici",
                 "game/DFG_HEISEIGOTHICW7%#27%$-A.rfr")


class DiscError(Exception):
    """Not a usable disc image, or game files that don't match the release."""


# ---- the disc image

class Iso:
    """An XDVDFS image: .files lists (path, offset in the image, size), directories
    walked depth first."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.f = open(self.path, "rb")
        try:
            self.base = self._find_partition()
            self.files = self._walk()
        except Exception:
            self.f.close()
            raise

    def close(self) -> None:
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _read(self, offset: int, size: int) -> bytes:
        self.f.seek(offset)
        data = self.f.read(size)
        if len(data) != size:
            raise DiscError(f"{self.path.name}: the image ends early (cut short?)")
        return data

    def _find_partition(self) -> int:
        length = self.path.stat().st_size
        for base in PARTITIONS:
            at = base + 32 * SECTOR
            if at + 28 > length:
                continue
            self.f.seek(at)
            head = self.f.read(28)
            if head[:20] == MAGIC:
                self.root = struct.unpack_from("<II", head, 20)
                return base
        raise DiscError(f"{self.path.name} is not an Xbox 360 disc image")

    def _walk(self) -> list:
        files, seen = [], set()
        todo = [("", *self.root)]
        while todo:
            prefix, sector, size = todo.pop()
            if size == 0:
                continue
            if sector in seen:
                raise DiscError(f"{self.path.name}: its directory tree loops (damaged image?)")
            seen.add(sector)
            table = self._read(self.base + sector * SECTOR, size)
            nodes, entries = [0], []
            while nodes:
                at = nodes.pop() * 4
                if at + 14 > len(table) or table[at:at + 2] == b"\xff\xff":
                    continue
                left, right, sec, n, attr, nlen = struct.unpack_from("<HHIIBB", table, at)
                raw = table[at + 14:at + 14 + nlen]
                name = raw.decode("ascii", errors="strict") if raw.isascii() else None
                if not name or name in (".", "..") or any(c in name for c in '/\\:\0') or len(raw) != nlen:
                    raise DiscError(f"{self.path.name}: a file name on the disc is unreadable (damaged image?)")
                entries.append((prefix + name, sec, n, attr))
                nodes += [x for x in (right, left) if x]
                if len(entries) > 100000:
                    raise DiscError(f"{self.path.name}: its directory tree loops (damaged image?)")
            for path, sec, n, attr in sorted(entries, reverse=True):
                if attr & 0x10:
                    todo.append((path + "/", sec, n))
                else:
                    files.append((path, self.base + sec * SECTOR, n))
        files.sort()
        length = self.path.stat().st_size
        for path, offset, n in files:
            if offset + n > length:
                raise DiscError(f"{self.path.name}: {path} lies past the end of the image (cut short?)")
        return files

    def find(self, name: str):
        """(path, offset, size) of a file, matched without regard to case (as the Xbox does)."""
        for entry in self.files:
            if entry[0].lower() == name.lower():
                return entry
        return None

    def read_file(self, name: str, limit: int | None = None) -> bytes:
        entry = self.find(name)
        if entry is None:
            raise DiscError(f"{self.path.name} has no {name}")
        _, offset, size = entry
        return self._read(offset, size if limit is None else min(size, limit))


def title_id(xex: bytes) -> int | None:
    """The title ID in an XEX2 header (optional header 0x00040006, execution info), or None."""
    if len(xex) < 0x18 or xex[:4] != b"XEX2":
        return None
    count = struct.unpack_from(">I", xex, 0x14)[0]
    for i in range(min(count, 64)):
        at = 0x18 + i * 8
        if at + 8 > len(xex):
            return None
        key, value = struct.unpack_from(">II", xex, at)
        if key == 0x00040006 and value + 16 <= len(xex):
            return struct.unpack_from(">I", xex, value + 12)[0]
    return None


def is_iso(p: Path) -> bool:
    """A quick look (for checking a picked file while the player types): an Xbox
    disc image with default.xex in its root."""
    try:
        if not p.is_file():
            return False
        with Iso(p) as iso:
            return iso.find("default.xex") is not None
    except (OSError, DiscError):
        return False


def iso_problem(p: Path) -> str | None:
    """What is wrong with a picked disc image (a short message), or None."""
    try:
        with Iso(p) as iso:
            if iso.find("default.xex") is None:
                return "this disc image has no default.xex"
            if iso.find("game/muvluv13.rio") is None:
                return "this disc image is not Muv-Luv (no game\\muvluv13.rio)"
            tid = title_id(iso.read_file("default.xex", 0x4000))
            if tid != TITLE_ID:
                return "this disc image is not the Japanese Xbox 360 Muv-Luv" + (f" (title {tid:08X})" if tid else "")
    except DiscError as e:
        return str(e)
    except OSError as e:
        return f"can't read it: {e.strerror or e}"
    return None


def _source(iso: Path) -> dict:
    st = iso.stat()
    return {"iso": str(iso.resolve()), "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def extracted(iso: Path, dest: Path) -> bool:
    """dest already holds all of this (unchanged) image."""
    try:
        return json.loads((dest / MARKER).read_text(encoding="utf-8")) == _source(iso)
    except (OSError, ValueError):
        return False


def extract(iso_path: Path, dest: Path, log=sys.stdout) -> None:
    """Write every file of the image to dest. A finished extraction of the same
    image is kept; anything else in dest must be an extraction of ours, and goes."""
    iso_path, dest = Path(iso_path), Path(dest)
    if extracted(iso_path, dest):
        print(f"{dest} already holds {iso_path.name}; not extracting again", file=log, flush=True)
        return
    if dest.exists() and any(dest.iterdir()):
        ours = dest.resolve() == DISC.resolve() or (dest / MARKER).exists() or (dest / BUSY).exists()
        if not ours:
            raise DiscError(f"{dest} holds other files; refusing to empty it")
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / BUSY).write_text("", encoding="utf-8")
    with Iso(iso_path) as iso:
        total = sum(n for _, _, n in iso.files)
        free = shutil.disk_usage(dest).free
        if free < total + (64 << 20):
            raise DiscError(f"not enough disk space to unpack the disc image: it needs {total / 2**30:.1f} GB "
                            f"on {dest.anchor or dest}, {free / 2**30:.1f} GB is free")
        print(f"extracting {len(iso.files)} files ({total / 2**30:.2f} GB) from {iso_path} "
              f"(game partition at 0x{iso.base:X})", file=log, flush=True)
        done = 0
        for path, offset, size in iso.files:
            out = dest / path
            out.parent.mkdir(parents=True, exist_ok=True)
            iso.f.seek(offset)
            left = size
            with open(out, "wb") as w:
                while left:
                    chunk = iso.f.read(min(left, 8 << 20))
                    if not chunk:
                        raise DiscError(f"{iso_path.name}: the image ends early (cut short?)")
                    w.write(chunk)
                    left -= len(chunk)
            done += size
            print(f"  {path} ({size} bytes)", file=log, flush=True)
    (dest / MARKER).write_text(json.dumps(_source(iso_path), indent=1), encoding="utf-8")
    (dest / BUSY).unlink()
    print(f"extracted {done} bytes to {dest}", file=log, flush=True)


# ---- the game files

def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    return h.hexdigest()


def _stamp(folder: Path) -> dict:
    out = {}
    for rel in CHECKED_FILES:
        st = (folder / rel).stat()
        out[rel] = [st.st_size, st.st_mtime_ns]
    return out


def check(folder: Path, log=sys.stdout) -> None:
    """Raise DiscError unless folder holds the Japanese 360 release's files."""
    folder = Path(folder)
    for rel in CHECKED_FILES:
        if not (folder / rel).is_file():
            raise DiscError(f"{folder}: {rel.replace('/', os.sep)} is missing")
    tid = title_id((folder / "default.xex").read_bytes()[:0x4000])
    if tid != TITLE_ID:
        raise DiscError(f"{folder / 'default.xex'} is not the Japanese Xbox 360 Muv-Luv "
                        f"(title {tid:08X}, expected {TITLE_ID:08X})" if tid else
                        f"{folder / 'default.xex'} is not an Xbox 360 executable")
    key = str(folder.resolve())
    try:
        cache = json.loads(CHECKED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    stamp = _stamp(folder)
    if cache.get(key) == stamp:
        print(f"title {TITLE_ID:08X}; the game files were checked before and haven't changed", file=log, flush=True)
        return
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))["files"]
    for rel in CHECKED_FILES:
        size, sha = expected[rel]
        p = folder / rel
        if p.stat().st_size != size or _sha256(p) != sha:
            raise DiscError(f"{rel.replace('/', os.sep)} doesn't match the Japanese Xbox 360 release "
                            f"(a damaged or modified copy?)")
        print(f"  {rel}: ok", file=log, flush=True)
    cache[key] = stamp
    CHECKED.parent.mkdir(exist_ok=True)
    CHECKED.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    print(f"title {TITLE_ID:08X}; all {len(CHECKED_FILES)} game files match", file=log, flush=True)


def write_hashes(folder: Path) -> None:
    files = {rel: [(folder / rel).stat().st_size, _sha256(folder / rel)] for rel in CHECKED_FILES}
    EXPECTED.write_text(json.dumps({"title_id": f"{TITLE_ID:08X}", "files": files}, indent=1) + "\n",
                        encoding="utf-8")
    print(f"wrote {EXPECTED}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract", help="unpack a disc image")
    e.add_argument("iso", type=Path)
    e.add_argument("--out", type=Path, required=True)
    sub.add_parser("check", help="check a game folder").add_argument("folder", type=Path)
    sub.add_parser("list", help="list a disc image's files").add_argument("iso", type=Path)
    sub.add_parser("hashes", help="write data/x360_disc.json from a good folder").add_argument("folder", type=Path)
    a = ap.parse_args()
    try:
        if a.cmd == "extract":
            problem = iso_problem(a.iso)
            if problem:
                raise DiscError(f"{a.iso}: {problem}")
            extract(a.iso, a.out)
        elif a.cmd == "check":
            check(a.folder)
        elif a.cmd == "list":
            with Iso(a.iso) as iso:
                print(f"game partition at 0x{iso.base:X}")
                for path, offset, size in iso.files:
                    print(f"{size:>12}  {path}")
        else:
            write_hashes(a.folder)
    except DiscError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
