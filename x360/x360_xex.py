#!/usr/bin/env python3
"""Patch the Muv-Luv 360 executable (default.xex): choice numbering "1、" -> "1. ",
save/load slot text (SLOT_TEXT), the engine word wrap and the English
achievements (x360_spa.py: the SPA resource's string table).

The choice box builds each line as str(index + 1) + SEP + choice text, where SEP
is a standalone cp932 string "、" (81 41 00) in .rdata right after the
"CMsgSelBox" class name (code at 0x823D3788: lis r11,0x8207 / addi r5,r11,0xB508).
It is replaced in place by ". " (2E 20 00), same length.

XEX handling (retail XEX2, AES-encrypted, basic compression):
  * session key = AES-ECB(retail key, security_info + 0x150)
  * payload (file offset = PE data offset) is AES-CBC, IV 0; basic compression
    = (data_size, zero_size) blocks from the file format info header
  * page hash chain (64 KB pages): descriptor[i-1].digest = SHA1(page_i +
    descriptor_i), section digest (security_info + 0x114) = SHA1(page_0 +
    descriptor_0). Recomputing this reproduces the retail hashes exactly.
  * header digest (security_info + 0x164) = SHA1(file[security_info + 0x17C :
    pe_off] + file[0 : security_info + 8]); it covers the page descriptors, so
    it must be redone after them (a real console rejects the xex otherwise).
The RSA signature over the security info cannot be redone; Xenia does not check
it and RGH/JTAG kernels skip it. The output stays encrypted the same way.

    python x360_xex.py default.xex OUT.xex          (needs: pip install pycryptodome)
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import hashlib
import struct
import sys

from Crypto.Cipher import AES

RETAIL_KEY = bytes.fromhex("20B185A59D28FDC340583FBB0896BF91")
PAGE = 0x10000
IMAGE_BASE = 0x82000000
SEP_VA = 0x8206B508
OLD_SEP = "、".encode("cp932") + b"\0"
NEW_SEP = b". \0"
CONTEXT = b"CMsgSelBox"
WORDWRAP = True        # engine word wrap (x360_wordwrap.py)

# Save/load slot text (Extra and Unlimited share it): cp932 strings in .rdata that
# the slot code formats itself (sprintf / strftime). Replaced in place: the new
# text plus zero padding fills exactly the old string's bytes, so no address moves.
# Each original is identified by its size (terminating zero included) and sha256,
# so no game text is kept here; the English is our own.
SLOT_TEXT = [
    (0x82063F50, 27, "2712562f3e0780b8395b94c20f5606a9fe7e774e4841f86a28cd8f455fbec2d9",
     "\n\nThis file is corrupt."),
    (0x82063F6C, 27, "6adf80a21ea65e96fa955821df9b226106ee9241592d9e39d6b6f3a5b3742e2c",
     "\n\nCannot read this file."),
    (0x82063F88, 13, "cb8b8b86346b56c7f5064d2480b944b736ab4605b4180dc74f8d31dc553217a7",
     "\nSave Date\n"),
    (0x82063F98, 30, "3dcc7276207aa04e2e179aa7371d3ca9791b169f6bd45460e4bc95909a979e41",
     "\nPlay Time\n%ldh %ldm %lds"),
    (0x82063FDC, 23, "b02ddf6b348057bbfba470562a8df3352dd76a10f182bda6850308f20163ae48",
     "%Y/%m/%d %H:%M"),
    (0x82063FF8, 114, "bd5ccaf9a5047e78879fd7a8fdad57dbab256131fa8581af8d3c65514f61b62f",
     "This save data is from a different version or a different application.\nIt cannot be used."),
    (0x82064070, 96, "e006f240d539774275d14e8076482d6c94cd7aa628289e3c18149c561eef049a",
     "This save data does not match this game's data.\nIt belongs to a different application."),
]


def patch_slot_text(img: bytearray, base: int) -> None:
    import hashlib
    for va, size, sha, new in SLOT_TEXT:
        off = va - base
        o, n = bytes(img[off:off + size]), new.encode("cp932") + b"\0"
        if hashlib.sha256(o).hexdigest() != sha:
            raise ValueError(f"slot string not found at 0x{va:X} (different build?)")
        if len(n) > size:
            raise ValueError(f"slot string at 0x{va:X}: English is longer than the original")
        img[off:off + size] = n + bytes(size - len(n))


class Xex:
    def __init__(self, data: bytes):
        if data[:4] != b"XEX2":
            raise ValueError("not an XEX2 file")
        self.data = bytearray(data)
        _, _, self.pe_off, _, self.sec, n = struct.unpack_from(">4sIIIII", data, 0)
        self.headers = dict(struct.unpack_from(">II", data, 24 + 8 * i) for i in range(n))
        ffi = self.headers[0x3FF]
        size, self.enc, self.comp = struct.unpack_from(">IHH", data, ffi)
        if self.comp != 1:
            raise ValueError(f"compression type {self.comp} not supported (basic only)")
        self.blocks = [struct.unpack_from(">II", data, ffi + 8 + 8 * i) for i in range((size - 8) // 8)]
        self.image_size = struct.unpack_from(">I", data, self.sec + 4)[0]
        self.n_pages = struct.unpack_from(">I", data, self.sec + 0x180)[0]
        self.key = AES.new(RETAIL_KEY, AES.MODE_ECB).decrypt(bytes(data[self.sec + 0x150:self.sec + 0x160]))

    def _cipher(self):
        return AES.new(self.key, AES.MODE_CBC, iv=bytes(16))

    def payload(self) -> bytes:
        raw = bytes(self.data[self.pe_off:])
        return self._cipher().decrypt(raw) if self.enc == 1 else raw

    def set_payload(self, plain: bytes) -> None:
        self.data[self.pe_off:] = self._cipher().encrypt(plain) if self.enc == 1 else plain

    def image(self, payload: bytes) -> bytearray:
        img, pos = bytearray(), 0
        for data_size, zero_size in self.blocks:
            img += payload[pos:pos + data_size] + bytes(zero_size)
            pos += data_size
        return img + bytes(self.image_size - len(img))

    def image_to_payload(self, img: bytes, payload: bytes) -> bytes:
        out, src, pos = bytearray(), 0, 0
        for data_size, zero_size in self.blocks:
            out += img[src:src + data_size]
            if any(img[src + data_size:src + data_size + zero_size]):
                raise ValueError("edit landed in a compressed-away zero run")
            src += data_size + zero_size
            pos += data_size
        return bytes(out) + payload[pos:]

    def _desc(self, i: int) -> int:
        return self.sec + 0x184 + 24 * i

    def header_digest(self) -> bytes:
        d = self.data
        return hashlib.sha1(bytes(d[self.sec + 0x17C:self.pe_off]) + bytes(d[:self.sec + 8])).digest()

    def check_hashes(self, img: bytes) -> bool:
        d = self.data
        if self.header_digest() != d[self.sec + 0x164:self.sec + 0x178]:
            return False
        for i in range(1, self.n_pages):
            if hashlib.sha1(img[i * PAGE:(i + 1) * PAGE] + d[self._desc(i):self._desc(i) + 24]).digest() \
                    != d[self._desc(i - 1) + 4:self._desc(i - 1) + 24]:
                return False
        return hashlib.sha1(img[:PAGE] + d[self._desc(0):self._desc(0) + 24]).digest() \
            == d[self.sec + 0x114:self.sec + 0x128]

    def rehash(self, img: bytes) -> None:
        d = self.data
        for i in range(self.n_pages - 1, 0, -1):
            d[self._desc(i - 1) + 4:self._desc(i - 1) + 24] = hashlib.sha1(
                img[i * PAGE:(i + 1) * PAGE] + d[self._desc(i):self._desc(i) + 24]).digest()
        d[self.sec + 0x114:self.sec + 0x128] = hashlib.sha1(img[:PAGE] + d[self._desc(0):self._desc(0) + 24]).digest()
        d[self.sec + 0x164:self.sec + 0x178] = self.header_digest()


def patch(src: bytes) -> bytes:
    x = Xex(src)
    payload = x.payload()
    img = x.image(payload)
    if img[:2] != b"MZ":
        raise ValueError("decryption failed (no MZ)")
    if not x.check_hashes(img):
        raise ValueError("page hashes of the input do not verify; refusing to patch")
    off = SEP_VA - IMAGE_BASE
    if img[off:off + 3] != OLD_SEP or CONTEXT not in img[off - 0x40:off]:
        raise ValueError(f"choice separator not found at 0x{SEP_VA:X} (different build?)")
    img[off:off + 3] = NEW_SEP
    patch_slot_text(img, IMAGE_BASE)
    if WORDWRAP:
        import x360_wordwrap
        x360_wordwrap.apply(img, IMAGE_BASE)
    import x360_spa
    _, spa_va, spa_size = x360_spa.resource(x)
    spa_old = x360_spa.Spa(bytes(img[spa_va - IMAGE_BASE:spa_va - IMAGE_BASE + spa_size]))
    x360_spa.apply(img, x, IMAGE_BASE)
    x.set_payload(x.image_to_payload(img, payload))
    x.rehash(img)
    out = bytes(x.data)

    y = Xex(out)                      # independent re-read
    img2 = y.image(y.payload())
    assert img2 == img and y.check_hashes(img2), "re-read check failed"
    _, spa_va, spa_size = x360_spa.resource(y)
    x360_spa.check(spa_old, x360_spa.Spa(bytes(img2[spa_va - IMAGE_BASE:spa_va - IMAGE_BASE + spa_size])))
    assert sum(a != b for a, b in zip(src, out)) and len(src) == len(out)
    return out


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    src = open(sys.argv[1], "rb").read()
    out = patch(src)
    open(sys.argv[2], "wb").write(out)
    print(f"choice separator (cp932 81 41) -> '. ' at 0x{SEP_VA:X}; achievements in English; page and header hashes rebuilt and verified; wrote {sys.argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
