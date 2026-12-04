#!/usr/bin/env python3
"""Engine word wrap for the Muv-Luv 360 executable (default.xex).

The message layout loop (0x823C8468) asks a fit check (0x823C6C80) before
placing each character; that check only looks at the current pen position, so
English is broken wherever the box runs out, even inside a word. This patch
adds a new fit check in the zero padding after the last function of .text:

    on a space (0x20), when the pen is not at the start of a line:
        width = advance(space) + advance of every following character up to
                the next space / control token / full-width space
        if pen + width > line limit  -> report "break here"
    otherwise                         -> the original check (unchanged rules:
                                         hanging punctuation, over-long words)

Advances come from the engine's own routine (0x8231DE38, as the layout loop
calls it) scaled by the same constant (0.862069 at 0x8205C7F0). The layout
loop then starts a new line and re-places the space, which it already skips at
a line start. Both calls to the old check in the layout loop are redirected.

Layout-state fields (r4): +0x08 message entry (its +0x28 -> u16 [count, ?,
codes...]), +0x0C next token index, +0x24 font attributes, +0x34 line limit.
Box (r3): +0x2BBC pen x, +0x16C line-start x.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import struct

import keystone as K

CAVE = 0x82599100                       # zero padding after the last .text function
OLD_CHECK = 0x823C6C80
CALL_SITES = (0x823C87F0, 0x823C8968)   # "bl 0x823C6C80" in the layout loop
ADVANCE = 0x8231DE38
SCALE_HI, SCALE_LO = 0x8206, -0x3810    # lfs f0, -0x3810(0x82060000) = 0.862069

SOURCE = f"""
    mflr 12
    stw 12, -8(1)
    std 27, -0x30(1)
    std 28, -0x28(1)
    std 29, -0x20(1)
    std 30, -0x18(1)
    std 31, -0x10(1)
    stwu 1, -0x90(1)
    mr 28, 3                    # box
    mr 29, 4                    # layout state
    mr 27, 5                    # character
    clrlwi 11, 5, 16
    cmplwi 6, 11, 0x20
    bne 6, orig
    lha 10, 0x2bbc(28)          # pen x
    lha 9, 0x16c(28)            # line start x
    cmpw 6, 10, 9
    ble 6, orig
    li 4, 0x20
    bl adv
    mr 30, 3                    # width so far: the space
    lwz 31, 0xc(29)             # index of the next token
loop:
    lwz 8, 8(29)
    lwz 8, 0x28(8)
    cmplwi 6, 8, 0
    beq 6, done
    lhz 7, 0(8)
    cmpw 6, 31, 7
    bge 6, done
    addi 9, 31, 2
    slwi 9, 9, 1
    lhzx 4, 9, 8
    cmplwi 6, 4, 0x21
    blt 6, done                 # space or control token ends the word
    cmplwi 6, 4, 0x8140
    beq 6, done
    bl adv
    add 30, 30, 3
    addi 31, 31, 1
    b loop
done:
    lha 10, 0x2bbc(28)
    add 10, 10, 30
    lwz 9, 0x34(29)
    extsh 9, 9
    cmpw 6, 10, 9
    ble 6, orig
    li 3, 1
    b out
orig:
    mr 3, 28
    mr 4, 29
    mr 5, 27
    .long 0x7c0002a6   # placeholder: bl OLD_CHECK
out:
    addi 1, 1, 0x90
    lwz 12, -8(1)
    mtlr 12
    ld 27, -0x30(1)
    ld 28, -0x28(1)
    ld 29, -0x20(1)
    ld 30, -0x18(1)
    ld 31, -0x10(1)
    blr

# r4 = character -> r3 = int(engine advance * 0.862069)
adv:
    mflr 12
    stw 12, -8(1)
    stwu 1, -0x70(1)
    addi 3, 1, 0x50
    lwz 5, 0x24(29)
    .long 0x7c0004a6   # placeholder: bl ADVANCE
    lwa 11, 0(3)
    std 11, 0x58(1)
    lfd 0, 0x58(1)
    fcfid 0, 0
    frsp 0, 0
    lis 11, {SCALE_HI:#x}
    lfs 13, {SCALE_LO}(11)
    fmuls 0, 0, 13
    fctiwz 0, 0
    stfd 0, 0x60(1)
    lwz 3, 0x64(1)
    extsh 3, 3
    addi 1, 1, 0x70
    lwz 12, -8(1)
    mtlr 12
    blr
"""


def assemble() -> bytes:
    ks = K.Ks(K.KS_ARCH_PPC, K.KS_MODE_PPC32 | K.KS_MODE_BIG_ENDIAN)
    src = "\n".join(line.split("#")[0] for line in SOURCE.splitlines())
    code, _ = ks.asm(src, CAVE)
    code = bytearray(code)
    for marker, target in ((0x7C0002A6, OLD_CHECK), (0x7C0004A6, ADVANCE)):
        m = struct.pack(">I", marker)
        assert code.count(m) == 1
        i = code.index(m)
        code[i:i + 4] = branch_link(CAVE + i, target)
    return bytes(code)


def branch_link(src: int, dst: int) -> bytes:
    off = dst - src
    assert -0x2000000 <= off < 0x2000000 and off % 4 == 0
    return struct.pack(">I", 0x48000001 | (off & 0x3FFFFFC))


def apply(img: bytearray, base: int = 0x82000000) -> None:
    """Patch the decrypted image in place (checks every byte it replaces)."""
    code = assemble()
    o = CAVE - base
    if any(img[o:o + len(code) + 16]):
        raise ValueError("code cave is not empty")
    img[o:o + len(code)] = code
    for site in CALL_SITES:
        s = site - base
        if bytes(img[s:s + 4]) != branch_link(site, OLD_CHECK):
            raise ValueError(f"unexpected instruction at 0x{site:X}")
        img[s:s + 4] = branch_link(site, CAVE)


if __name__ == "__main__":
    import capstone
    code = assemble()
    md = capstone.Cs(capstone.CS_ARCH_PPC, capstone.CS_MODE_32 | capstone.CS_MODE_BIG_ENDIAN)
    for i in md.disasm(code, CAVE):
        print(f"{i.address:08x}  {i.mnemonic:8s} {i.op_str}")
    print(len(code), "bytes")
