#!/usr/bin/env python3
"""DEBUG BUILD ONLY: a Clear List state switcher (x360_patch.py --debug-menu).

Every time the Clear List is opened from the title menu it shows the next
test state of the ending flags, in this order, then wraps around:

  0 None        nothing cleared: every pill on both pages is "???"
  1 Normal      Extra: all 7 cleared; Unlimited: each girl's Normal Ending only
  2 Own         Extra: all 7 cleared; Unlimited: each girl's own ending only
  3 Both        Extra: all 7 cleared; Unlimited: both endings for every girl
  4 Everything  as Both, plus Yuuko
  5 Mixed       Extra: every other ending; Unlimited: Meiya none, Chizuru Normal
                only, Kei own only, Miki both, Mikoto both; Yuuko cleared
  6 All flags   as Everything, plus the "cleared once" flags (ONCE_FLAGS) that
                the title menu checks, e.g. to show Music

How: the title script jumps straight to the Clear List record (E28A7A). The
debug build adds one new record and points that single jump at it instead.
The new record reads the named value DEBUG_CLEARLIST_STATE, writes the ending
flags for that state with OM_AccessWrite (exactly as the game does when a
route is finished), stores the next state, and jumps on to the real Clear List.

The flags live in the system data, so they persist: use the debug build with
a save you do not mind changing (in Xenia, back up the content folder first).

Removal: a normal build never calls this module. To drop the feature, delete
this file and the --debug-menu lines in x360_patch.py.

Record format (see x360_vm_stream.py): commands are MFC-serialized; classes and
objects enter a shared cache in order, and later uses point at cache indexes.
The record is entered from the title with the title's folder as parent, so it
has the same 4 ancestors (cache 3..6); references to global objects use the
same parents the title uses.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import struct

STATE_KEY = "DEBUG_CLEARLIST_STATE"
EXTRA = ["SUMIKA", "MEIYA", "SAKAKI", "AYAMINE", "TAMA", "NORMAL_001", "NORMAL_002"]   # END_APART_*
GIRLS = ["MEIYA", "SAKAKI", "AYAMINE", "TAMA", "MIKOTO"]                               # Unlimited
# Unlimited: END_BPART_BAD_<girl> = her "Normal Ending", END_BPART_<girl> = her own ending
MIXED_UNL = {"MEIYA": (0, 0), "SAKAKI": (1, 0), "AYAMINE": (0, 1), "TAMA": (1, 1), "MIKOTO": (1, 1)}


def state_flags(state: int) -> dict[str, str]:
    """name -> "1"/"0" for every Clear List flag in this test state."""
    f = {}
    for i, e in enumerate(EXTRA):
        on = state != 0 and (state != 5 or i % 2 == 0)
        f[f"END_APART_{e}"] = "1" if on else "0"
    for g in GIRLS:
        normal, own = {0: (0, 0), 1: (1, 0), 2: (0, 1), 3: (1, 1), 4: (1, 1), 5: MIXED_UNL[g],
                       6: (1, 1)}[state]
        f[f"END_BPART_BAD_{g}"] = str(normal)
        f[f"END_BPART_{g}"] = str(own)
    f["END_BPART_BAD_YUKO"] = "1" if state in (4, 5, 6) else "0"
    if state == 6:
        # the "cleared once" flags the game writes at the end of a route; the title
        # menu reads END_BPART_ONCE / END_BPART_ONCE_LIVE when it builds its entries
        f.update({k: "1" for k in ONCE_FLAGS})
    return f


# written by the game when an ending is reached (values as the game writes them)
ONCE_FLAGS = ["END_APART_MIKOTO", "END_APART_ONCE", "END_APART_STAFFROLL_ONCE",
              "END_BPART_ONCE", "END_BPART_ONCE_LIVE", "END_BPART_ROLL_ONCE",
              "PROG_TITLE_CHANGE_ONCE"]
STATES = 7

# encoded class names, as the game declares them
CLASS = {
    "CVmGenericMsg": (18, "6a7a031620223ba6ff"), "CVmFlagOp": (18, "6ada70a193f2"),
    "CVmJump": (18, "6aba85b4fc"), "CVmRet": (18, "6aea81f9"),
    "CInt": (0, "7a6bfe"), "CRsa": (5, "3c13"), "CObjectOcean": (1, "92fc05a4492410f6"),
    "CStdb": (1, "b071f9"),
}
# global objects (key, size) as the title script references them
STDB = (0xA2FD0FAE, 0xE7B659FC)        # the engine's named-value store (receiver)
OCEAN = (0xA2FD11BF, 0xE7B639FB)       # folder holding the shared integer register
REG = (0xA2FD1562, 0xE7B6B9FF)         # shared integer register (choice results, values read)
# variant words in front of object arguments (copied from the same positions in game scripts)
V_RECEIVER, V_INT_OBJ = 0x01710DCC, 0x0171134C
ANCESTORS = 4                          # same folder chain as the title record
ROOT_ANCESTOR = 3 + ANCESTORS - 1      # cache index of the root-most ancestor
FOLDER_ANCESTOR = 3                    # the title's own folder (parent of the Clear List record)
OP_NE, OP_EQ, OP_SET = 0x42, 0x43, 0x00
# in-memory size of each command; the engine lays commands out back to back and a
# command's target is where it ENDS (= where the next one starts); measured on the game's records
MEM_SIZE = {"CVmGenericMsg": 28, "CVmFlagOp": 32, "CVmJump": 16, "CVmRet": 12}
PREAMBLE = bytes.fromhex("14 00 01 00 00 00 ff ff 11 00 00 00")


class Writer:
    def __init__(self):
        self.b = bytearray()
        self.cache = ["null", "root"]          # mirrors the parser's cache
        self.preloaded = False

    def u8(self, v): self.b += bytes([v])
    def u16(self, v): self.b += struct.pack("<H", v)
    def u32(self, v): self.b += struct.pack("<I", v & 0xFFFFFFFF)

    def cstring(self, s: str):
        raw = s.encode("cp932")
        assert len(raw) < 255
        self.u8(len(raw))
        self.b += raw

    def class_tag(self, name: str):
        key = ("class", name)
        if key in self.cache:
            self.u16(0x8000 | self.cache.index(key))
            return
        schema, enc = CLASS[name]
        enc = bytes.fromhex(enc)
        self.u16(0xFFFF); self.u16(schema); self.u8(len(enc)); self.b += enc
        self.cache.append(key)

    def type_tag(self, name: str) -> bool:
        key = ("type", name)
        if key in self.cache:
            self.u16(0x8000 | self.cache.index(key))
            return False
        enc = ("&-" + name).encode("ascii")
        self.u16(0xFFFF); self.u8(0); self.u8(len(enc)); self.b += enc
        self.cache.append(key)
        return True

    def objref(self, cls: str, key_size: tuple[int, int], parent):
        """parent: an int (cache index of an object) or a nested (cls, key_size, parent)."""
        if not self.preloaded:
            self.preloaded = True
            self.u8(ANCESTORS)
            self.cache += [("ancestor", i) for i in range(ANCESTORS)]
        ident = ("obj", cls, key_size)
        if ident in self.cache:
            self.u16(self.cache.index(ident))
            return
        self.class_tag(cls)
        self.u16(0xC108)
        self.u32(key_size[0]); self.u32(key_size[1])
        if isinstance(parent, int):
            self.u16(parent)
        else:
            self.objref(*parent)
        self.u8(0)                                # ordinal (mode 0)
        self.cache.append(ident)

    def null(self):
        self.u16(0)


def reg_ref(w: Writer):
    w.objref("CInt", REG, ("CObjectOcean", OCEAN, ROOT_ANCESTOR))


def build_record(clearlist_pair: bytes) -> bytes:
    """Plaintext of the debug record; clearlist_pair = the Clear List's 8-byte reference."""
    ck, cs = struct.unpack("<II", clearlist_pair)
    w = Writer()
    cmds = []                                     # (start, placed, class)

    def begin(cls: str, placed=True):
        cmds.append([len(w.b), placed, cls])
        w.class_tag(cls)
        w.u32(0)                                  # target (patched below)
        w.u32(len(cmds) if placed else 0)         # flags: sequence number

    def generic(op: str, fields):
        begin("CVmGenericMsg")
        w.u32(V_RECEIVER)
        w.objref("CStdb", STDB, ROOT_ANCESTOR)
        w.type_tag(op)
        w.cache.append(("native", op, len(cmds)))   # the operation object itself
        fields()
        w.u16(0); w.u16(0)                        # no bindings

    def write(key, value):
        generic("OM_AccessWrite", lambda: (w.cstring(key), w.cstring(value)))

    # REG = value of DEBUG_CLEARLIST_STATE ("0" when never set)
    generic("OM_AccessGetValue", lambda: (w.cstring(STATE_KEY), w.cstring("0"), reg_ref(w)))
    flag_ops = []                                 # (position of dest field, index of last command)
    for state in range(STATES):
        begin("CVmFlagOp")                        # if REG != state: skip this state's block
        w.u32((state << 2) | 2)
        w.u32(V_INT_OBJ); reg_ref(w)
        w.null()
        w.u16(OP_NE); w.u8(1)
        dest_at = len(w.b); w.u32(0)
        for name, value in state_flags(state).items():
            write(name, value)
        write(STATE_KEY, str((state + 1) % STATES))
        flag_ops.append((dest_at, len(cmds) - 1))
    begin("CVmJump")                              # on to the real Clear List
    w.objref("CRsa", (ck, cs), FOLDER_ANCESTOR)
    begin("CVmRet", placed=False)
    w.b[-8:] = struct.pack("<II", 0xFFFFFFFF, 0)

    # in-memory layout: back to back; target = end of the command
    targets, t = [], 0
    for start, placed, cls in cmds:
        t += MEM_SIZE[cls]
        if placed:
            struct.pack_into("<I", w.b, start + 2 + _tag_len(w.b, start), t)
            targets.append(t)
        else:
            targets.append(0xFFFFFFFF)          # the closing Ret still takes its 12 bytes
    for dest_at, last in flag_ops:
        struct.pack_into("<I", w.b, dest_at, targets[last])
    allocation = t
    head = PREAMBLE + struct.pack("<III", allocation, len(cmds), 0)
    return head + bytes(w.b)


CLEARLIST = "muvluv13.rio_E28A7A.bin"
TITLE = "muvluv13.rio_2E562E.bin"


def install(P: dict, game) -> str:
    """Add the debug record to a patch plan (x360_patch.plan) and point the title's
    Clear List jump at it. Returns a one-line summary."""
    import types
    import x360_patch as XP
    from rUGP.formats.rio import crsa
    recs = {r["fn"]: r for r in P["recs"]}
    cl, title = recs[CLEARLIST], recs[TITLE]
    plain = build_record(cl["new_pair"])
    with open(game / cl["vol"], "rb") as f:          # archive header of the Clear List record
        f.seek(cl["off"])
        head = f.read(XP.HEADER + 8)
    data = head[:XP.HEADER] + crsa.encode_crsa_encrypted(plain, template_header=head[XP.HEADER:])
    end = P["new_vol2_size"]
    end += end & 1
    debug_pair = XP.pair(P["bases"][XP.VOL2] + end, len(data))
    t = title["new_plain"]
    if t.count(cl["new_pair"]) != 1:
        raise AssertionError("title script: expected exactly one Clear List reference")
    title["new_plain"] = t.replace(cl["new_pair"], debug_pair)
    P["images"].append(types.SimpleNamespace(
        file="debug menu record", vol=XP.VOL2, img_off=end, obj_off=-1, new_vol=XP.VOL2, new_off=end,
        old_extent=len(data), new_object=data, raw=True))
    P["new_vol2_size"] = end + len(data)
    if P["vol2_size"] & 1 and not P["moved"]:
        P["moved"] = 1                               # makes build() write the alignment byte
    return f"debug menu: record of {len(plain)} bytes at {XP.VOL2}+{end:#x}; title Clear List jump redirected"


def _tag_len(b: bytes, start: int) -> int:
    """Bytes after the first tag word up to the target field (class declaration body)."""
    if b[start:start + 2] != b"\xff\xff":
        return 0
    n = b[start + 4]
    return 2 + 1 + n

