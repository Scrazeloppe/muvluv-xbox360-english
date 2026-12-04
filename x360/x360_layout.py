#!/usr/bin/env python3
"""The layout lock: every script record and edited object keeps the same place and
reference pair from one patch release to the next, so players' saves keep working.

Why: a save (muvluv Savedata\\vmr*.uuc) stores the running script and its call
stack as rio references, the encoded (offset, extent size) pair of each CRsa record.
If an update moves a record or changes its size, the pair in an old save no
longer names any object and the save breaks. So:

  * each record and edited object gets a RESERVED extent. Its reference pair always
    uses that reserved size, while the encrypted data inside may be shorter (the
    rest of the reservation is zero bytes);
  * an object stays where the original game had it when its data plus headroom
    fits there (the pair then equals the original game's); otherwise it is
    appended to .rio.002 with headroom for later edits;
  * data/x360_layout.lock.json records every placement. A build with the lock puts
    everything exactly there, so an update that only edits text keeps every pair.
    An edit that outgrows its reservation stops the build instead of quietly
    breaking saves; `x360_patch.py --update-lock` accepts it and rewrites the lock
    (saves standing inside the changed objects will then not load).

The lock holds names (record file names, image file names), offsets and sizes only.

    python x360_layout.py            print a summary of the lock
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths)

import json
from pathlib import Path

LOCK = repo.DATA / "x360_layout.lock.json"
VERSION = 1
MIN_HEADROOM = 4096      # bytes kept free for later edits in every appended object...
HEADROOM_SHARE = 10      # ...or a tenth of its size, whichever is larger


class LockError(SystemExit):
    pass


def reserve(n: int) -> int:
    """Reserved extent for an object whose data is n bytes now (even, so the next
    appended object stays 2-aligned like the patcher's other placements)."""
    r = n + max(MIN_HEADROOM, n // HEADROOM_SHARE)
    return r + (r & 1)


def load(path: Path = LOCK) -> dict | None:
    if not path.exists():
        return None
    lock = json.loads(path.read_text(encoding="utf-8"))
    if lock.get("version") != VERSION:
        raise LockError(f"{path}: layout lock version {lock.get('version')}, this patcher reads {VERSION}")
    return lock


def save(lock: dict, path: Path = LOCK) -> None:
    lock = dict(lock, version=VERSION)
    lock["items"] = dict(sorted(lock["items"].items()))
    path.write_text(json.dumps(lock, indent=1) + "\n", encoding="utf-8")


class Placer:
    """Places objects one by one, following the lock where it has an entry.

    place(name, vol, off, old_extent, n, fixed) -> (new_vol, new_off, reserved)
      vol, off     where the original game has the object
      old_extent   its original extent there (the room available in place)
      n            the size of the data to write now
      fixed        the object must stay in place (the game reads it through a
                   reference the patcher cannot rewrite)
    """

    def __init__(self, lock: dict | None, vol2: str, vol2_end: int, update: bool = False):
        self.lock, self.vol2, self.update = lock, vol2, update
        self.items: dict = {}           # this build's placements (the new lock)
        self.changed: list = []         # names whose place or reservation differs from the lock
        start = vol2_end + (vol2_end & 1)
        self.end = start
        if lock is not None:
            if lock["vol2_start"] != start:
                raise LockError("the layout lock was made for a different .rio.002 (size differs): "
                                "is this the original Japanese Xbox 360 game?")
            self.end = lock["vol2_end"]
        self.start = start

    def _append(self, n: int) -> tuple[str, int, int]:
        res = reserve(n)
        at = self.end
        self.end += res
        return self.vol2, at, res

    def place(self, name: str, vol: str, off: int, old_extent: int, n: int, fixed: bool = False):
        locked = None if self.lock is None else self.lock["items"].get(name)
        if locked is not None:
            lvol, loff, lres = locked
            if n <= lres:
                got = (lvol, loff, lres)
            elif not self.update:
                raise LockError(
                    f"{name}: {n} bytes no longer fit the {lres} reserved for it by the layout lock.\n"
                    "Moving it would break saves made inside it. If that is intended, rebuild with "
                    "x360_patch.py --update-lock and commit data/x360_layout.lock.json.")
            elif fixed:
                raise LockError(f"{name}: {n} bytes do not fit its fixed place ({old_extent})")
            else:
                got = self._append(n)
                self.changed.append(name)
        elif fixed:
            if n > old_extent:
                raise LockError(f"{name}: {n} bytes do not fit its fixed place ({old_extent})")
            got = (vol, off, old_extent)
        elif reserve(n) <= old_extent:
            got = (vol, off, old_extent)
        else:
            got = self._append(n)
        if locked is None and self.lock is not None and (got[0], got[1]) != (vol, off):
            if not self.update:
                raise LockError(
                    f"{name}: newly edited and too large for its original place, so it must move, "
                    "which the layout lock does not allow.\nRebuild with x360_patch.py --update-lock "
                    "and commit data/x360_layout.lock.json.")
            self.changed.append(name)
        self.items[name] = list(got)
        return got

    def result(self) -> dict:
        """The lock describing this build (the old lock's entries for objects this
        build did not place are kept, so the lock never forgets a reservation)."""
        items = dict(self.lock["items"]) if self.lock else {}
        items.update(self.items)
        return {"version": VERSION, "vol2_start": self.start, "vol2_end": self.end, "items": items}


def main() -> int:
    lock = load()
    if lock is None:
        print(f"no layout lock ({LOCK})")
        return 1
    items = lock["items"].values()
    moved = [i for i in items if i[0].endswith(".002") and i[1] >= lock["vol2_start"]]
    print(f"{len(lock['items'])} objects; {len(moved)} appended to .rio.002 "
          f"({lock['vol2_end'] - lock['vol2_start']} bytes reserved there)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
