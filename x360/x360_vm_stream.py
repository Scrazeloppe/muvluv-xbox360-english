#!/usr/bin/env python3
"""Command-level parser for Xbox 360 (rUGP rev 13) CRsa script records.

Record layout (decrypted plaintext, little endian):

    u16 archive_version (20) | u16 archive_flags (1)
    u32 sentinel 0xFFFF0000 | u32 vm_version (17)
    u32 allocation          -- total size of the in-memory program
    u32 command_count       -- exact, including unplaced commands (target 0xFFFFFFFF)
    u32 metadata
    command * command_count
    ... pool / suffix

    command = u16 class tag (0xFFFF = declare new class, else 0x8000|cache index)
              [declaration: u16 schema (18) | u8 len | encoded class name]
              u32 target     -- this command's offset in the in-memory program,
                                or 0xFFFFFFFF for an unplaced (dead) command
              u32 flags      -- low 16 bits: sequence number; byte 2 is one of
                                0x00 0x01 0x10 0x20 0x40; top byte: flag bits
              class-specific body (native fields; not fully decoded here)

Placed targets increase strictly and the last placed command ends at
`allocation`, so a placed command's in-memory size is the next placed
command's target minus its own. Unplaced commands (214 in total, e.g. the
CVmRet that ends most records) take no memory.

Text and targets (57,022 / 57,098 message commands, 99.87% exact):
a cp932 message string of L bytes occupies ceil4(L + 1) bytes of the
in-memory program (NUL-terminated, 4-aligned) and shows up in the target gap
BEFORE the message's own tag; the fixed overhead is 20 bytes. Changing a
string from L to L' therefore shifts every later target, and `allocation`,
by text_mem_size(L') - text_mem_size(L). Same-length edits (and any edit that
keeps ceil4(L + 1)) move nothing.

In-memory offsets stored inside commands: ONLY CVmFlagOp (conditional jump).
Its body ends with u16 operation | u8 mode | u32 destination, and the
destination is another command's target (4,374 found over all 207 records). A full sweep of every other u32 in every command found no
excess over chance (804 distinct target-valued values vs 783 for a control),
so CVmJump / CVmLabel / CVmCall use object references, not offsets. When
targets shift, every FlagOp destination must be remapped old -> new target.

Commands are located by structure, not by a full native-field parse: a
candidate is a tag word followed by a 4-aligned target below `allocation` and
a flags word whose byte 2 is valid. The longest chain of strictly increasing
targets gives the placed commands; candidates with target 0xFFFFFFFF that do
not overlap them (and use a command tag, declare a CVm class, or follow the
last placed command) fill the remaining slots. The total must equal
`command_count` exactly or the record is reported as unparsed. All 207
records parse (172,868 commands).

    python x360_vm_stream.py [--plain x360_plain] [record.bin ...]

Prints counts and sizes only (no game text). Read-only.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import argparse
import bisect
import os
import struct
import sys
from dataclasses import dataclass, field

from rUGP.tools.catalog.rio_inventory import decode_class_name

PREAMBLE = bytes.fromhex("14 00 01 00 00 00 ff ff 11 00 00 00")
HEADER_SIZE = 24
UNPLACED = 0xFFFFFFFF  # target of commands that are not laid out (dead code)


def text_mem_size(length: int) -> int:
    """In-memory bytes taken by a cp932 message string of `length` bytes."""
    return (length + 4) // 4 * 4


class X360VmError(ValueError):
    pass


@dataclass
class Command:
    index: int
    pos: int            # start of the tag word in the plaintext
    body: int           # first byte after the target field
    target: int
    tag: int            # raw tag word
    name: str | None    # class name when declared here
    end: int = 0        # start of the next command (or pool)
    mem_size: int = 0   # next target - target (allocation for the last)

    @property
    def flags(self) -> int:
        return 0


@dataclass
class VmRecord:
    allocation: int
    count: int
    metadata: int
    commands: list[Command] = field(default_factory=list)
    class_of_tag: dict[int, str] = field(default_factory=dict)


def _decl_at(p: bytes, j: int):
    """If p[j:] is a CVm class declaration return (name, end_of_decl)."""
    if p[j:j + 2] != b"\xff\xff" or j + 5 > len(p):
        return None
    schema = p[j + 2] | p[j + 3] << 8
    n = p[j + 4]
    if schema != 18 or not 0 < n < 64:
        return None
    try:
        name = decode_class_name(p[j + 5:j + 5 + n])
    except Exception:  # noqa: BLE001
        return None
    if not name.startswith("CVm"):
        return None
    return name, j + 5 + n


# Byte 2 of a command's flags word only ever takes these values in real
# commands (171k checked); data that merely looks like tag+target does not.
FLAGS_BYTE2 = {0x00, 0x01, 0x10, 0x20, 0x40}


def _flags_ok(p: bytes, body: int) -> bool:
    return body + 4 <= len(p) and p[body + 2] in FLAGS_BYTE2


def parse_header(p: bytes) -> tuple[int, int, int]:
    if not p.startswith(PREAMBLE):
        raise X360VmError(f"unexpected preamble {p[:12].hex(' ')}")
    allocation, count, metadata = struct.unpack_from("<III", p, 12)
    return allocation, count, metadata


def parse_record(p: bytes) -> VmRecord:
    allocation, count, metadata = parse_header(p)
    rec = VmRecord(allocation, count, metadata)

    # candidates: (pos, target, body, tag, name); unplaced = target 0xFFFFFFFF
    cands = []
    unplaced = []
    n = len(p)
    for j in range(HEADER_SIZE, n - 6):
        w = p[j] | p[j + 1] << 8
        if w == 0xFFFF:
            d = _decl_at(p, j)
            if d is None:
                continue
            name, k = d
            if k + 4 > n:
                continue
            t = struct.unpack_from("<I", p, k)[0]
            if t == UNPLACED:
                unplaced.append((j, t, k + 4, w, name))
            elif t % 4 == 0 and t < allocation and _flags_ok(p, k + 4):
                cands.append((j, t, k + 4, w, name))
        elif w & 0x8000 and (w & 0x7FFF) < 0x4000:
            t = p[j + 2] | p[j + 3] << 8 | p[j + 4] << 16 | p[j + 5] << 24
            if t == UNPLACED:
                unplaced.append((j, t, j + 6, w, None))
            elif t % 4 == 0 and 0 < t < allocation and _flags_ok(p, j + 6):
                cands.append((j, t, j + 6, w, None))

    return _finish(p, rec, _longest_chain(cands), unplaced, count, allocation)


def _longest_chain(cands):
    """Longest run with increasing position and strictly increasing target."""
    tails, tails_idx, prev = [], [], [-1] * len(cands)
    for i, c in enumerate(cands):
        t = c[1]
        k = bisect.bisect_left(tails, t)
        if k > 0:
            prev[i] = tails_idx[k - 1]
        if k == len(tails):
            tails.append(t)
            tails_idx.append(i)
        else:
            tails[k] = t
            tails_idx[k] = i
    chain = []
    i = tails_idx[-1] if tails_idx else -1
    while i >= 0:
        chain.append(cands[i])
        i = prev[i]
    chain.reverse()
    return chain


def _finish(p, rec, chain, unplaced, count, allocation):

    # Unplaced commands (dead code, target 0xFFFFFFFF) fill the rest of the
    # count. Keep those that do not overlap a placed command's tag+target.
    needed = count - len(chain)
    taken = set()
    for c in chain:
        taken.update(range(c[0], c[2]))
    command_words = {c[3] for c in chain if c[3] != 0xFFFF}
    unplaced = [u for u in unplaced if not taken.intersection(range(u[0], u[2]))
                and (u[4] is not None or u[3] in command_words or u[0] > chain[-1][0])]
    if needed < 0 or len(unplaced) < needed:
        raise X360VmError(f"placed {len(chain)} + unplaced {len(unplaced)} commands, header says {count}")
    if len(unplaced) > needed:
        raise X360VmError(f"ambiguous: {len(unplaced)} unplaced candidates for {needed} slots")
    allc = sorted(chain + unplaced)

    for idx, (pos, t, body, tag, name) in enumerate(allc):
        rec.commands.append(Command(idx, pos, body, t, tag, name))
    for a, b in zip(rec.commands, rec.commands[1:]):
        a.end = b.pos
    placed = [c for c in rec.commands if c.target != UNPLACED]
    for a, b in zip(placed, placed[1:]):
        a.mem_size = b.target - a.target
    placed[-1].mem_size = allocation - placed[-1].target
    rec.commands[-1].end = -1  # end of the last command is not located (pool follows)

    # map tag words to class names: declared classes get cache slots in order
    # of appearance; resolve each non-declaring tag to the class whose
    # declaration used the same slot when we can, else leave unknown.
    for c in rec.commands:
        if c.name:
            rec.class_of_tag.setdefault(c.tag, c.name)
    return rec


def flagop_destinations(p: bytes, rec: VmRecord) -> list[tuple[Command, int, int]]:
    """Return (command, plaintext position, destination) for every CVmFlagOp.

    FlagOps are the declaring CVmFlagOp command plus every later command whose
    tag word ends in a valid target in >= 90% of its uses (the FlagOp cache
    word). Only destinations that equal a known target are returned.
    """
    targets = {c.target for c in rec.commands} | {rec.allocation}
    hit, n = {}, {}
    for c in rec.commands[:-1]:
        k = c.name or c.tag
        n[k] = n.get(k, 0) + 1
        hit[k] = hit.get(k, 0) + (struct.unpack_from("<I", p, c.end - 4)[0] in targets)
    flag = {k for k in n if k == "CVmFlagOp" or (not isinstance(k, str) and hit[k] >= 0.9 * n[k])}
    out = []
    for c in rec.commands[:-1]:
        if (c.name or c.tag) in flag:
            v = struct.unpack_from("<I", p, c.end - 4)[0]
            if v in targets:
                out.append((c, c.end - 4, v))
    return out


@dataclass
class MessageText:
    command: Command
    count_pos: int      # first byte of the CString length field
    text_pos: int       # first text byte
    length: int         # text bytes (cp932, may contain 01 / 03 / 0A controls)

    @property
    def text_end(self) -> int:
        return self.text_pos + self.length


def encode_count(length: int) -> bytes:
    """MFC CString length prefix used by the 360 scripts."""
    if length < 0xFF:
        return bytes([length])
    if length < 0xFFFF:
        return b"\xff" + struct.pack("<H", length)
    return b"\xff\xff\xff" + struct.pack("<I", length)


def skip_objref(p: bytes, j: int, depth: int = 0) -> int:
    """Return the position after one serialized object reference at p[j].

    Grammar (as in AgeReVerse's Steam stream parser, verified on the 360):
      u16 tag: 0xFFFF -> class declaration (u16 schema, u8 len, encoded name),
               0x8000|i -> cached class, 0x7FFF -> u32 tag follows,
               anything else -> cached object (ends here);
      for a class: u16 flags; flags & 0x108 == 0x108 -> u32 key, u32 size,
      else a CString resource name; then the parent reference; then an
      ordinal (u8 when flags & 3 == 0, u32 when 1).
    """
    if depth > 8:
        raise X360VmError("object reference nesting too deep")
    w = p[j] | p[j + 1] << 8
    j += 2
    if w == 0xFFFF:
        j += 2
        n = p[j]
        j += 1
        if n == 0xFF:
            n = p[j] | p[j + 1] << 8
            j += 2
        j += n
    elif w == 0x7FFF:
        tag = struct.unpack_from("<I", p, j)[0]
        j += 4
        if not tag & 0x80000000:
            return j
    elif not w & 0x8000:
        return j
    flags = p[j] | p[j + 1] << 8
    j += 2
    if flags & 0x40:
        raise X360VmError("inline object reference not supported")
    if flags & 0x108 == 0x108:
        j += 8
    else:
        n = p[j]
        j += 1
        if n == 0xFF:
            n = p[j] | p[j + 1] << 8
            j += 2
        j += n
    j = skip_objref(p, j, depth + 1)
    mode = flags & 3
    if mode == 0:
        j += 1
    elif mode == 1:
        j += 4
    else:
        raise X360VmError(f"object reference mode {mode}")
    return j


# 0x40: the four lecture paragraphs in muvluv13.rio_1793C3A8 (same memory rule:
# their text memory is sized ceil4(L+1) like every message; resizing them as
# plain strings without the remap corrupted that scene).
MSG_FLAGS_BYTE2 = {0x00, 0x10, 0x20, 0x40}


def message_texts(p: bytes, rec: VmRecord) -> list[MessageText]:
    """Text of every placed message command: a u32 whose low 16 bits are the
    message number, byte 2 in MSG_FLAGS_BYTE2 and a non-zero top nibble (0x6 for
    most lines; 0x2/0x4/0x8/0xA/0xC/0xE on ~260 others, e.g. lines shown with
    a different display mode; nibble 0 is other command kinds), then the text box object reference (cached,
    or declared inline the first time a record uses that box), then the
    CString. Other command kinds are left alone.

    Second pass: a command with top nibble 0 is still a message when it has the
    same class tag as the record's messages, the same layout and non-empty text
    (167 lines, e.g. a speaker line that is only an ellipsis, and the ball-game lines; their memory follows
    the same 20 + ceil4(L+1) rule as every other message)."""
    out = _message_pass(p, rec, None)
    tags = {m.command.tag for m in out if m.command.tag != 0xFFFF}
    seen = {m.command.index for m in out}
    extra = [m for m in _message_pass(p, rec, tags) if m.command.index not in seen and m.length]
    return sorted(out + extra, key=lambda m: m.command.index)


def _message_pass(p: bytes, rec: VmRecord, tags) -> list[MessageText]:
    """tags None: commands with a non-zero top nibble; else: any command with one of these tags."""
    out = []
    for c in rec.commands:
        if c.target == UNPLACED or c.end < 0:
            continue
        b = c.body
        if p[b + 2] not in MSG_FLAGS_BYTE2:
            continue
        if tags is None and not p[b + 3] & 0xF0:
            continue
        if tags is not None and c.tag not in tags:
            continue
        if c.index == 0 and p[b + 4] < 16 and p[b + 5:b + 7] == b"\xff\xff":
            b += 1        # the record's first reference is preceded by its ancestor count
        try:
            j = skip_objref(p, b + 4)        # the text box object
        except (X360VmError, IndexError):
            continue
        if j >= c.end:
            continue
        n = p[j]
        if n < 0xFF:
            length, text = n, j + 1
        else:
            length = p[j + 1] | p[j + 2] << 8
            text = j + 3
            if length >= 0xFFFE:
                continue
        if text + length > c.end:
            continue
        try:
            p[text:text + length].decode("cp932")
        except UnicodeDecodeError:
            continue
        out.append(MessageText(c, j, text, length))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--plain", default=str(repo.PLAIN))
    args = ap.parse_args()
    files = args.files or [os.path.join(args.plain, f) for f in sorted(os.listdir(args.plain))]
    ok = bad = cmds = 0
    for path in files:
        p = open(path, "rb").read()
        try:
            rec = parse_record(p)
        except X360VmError as e:
            bad += 1
            print(f"FAIL {os.path.basename(path)}: {e}")
            continue
        ok += 1
        cmds += len(rec.commands)
    print(f"parsed {ok} / {ok + bad} records, {cmds} commands")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
