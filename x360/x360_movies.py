#!/usr/bin/env python3
"""The English cockpit movies: Steam's translated clips in the 360's movie format.

Three short 360 clips (the instructions shown while boarding the TSF) have
Japanese text burnt in. Steam has the same clips in English, as CRsi records in
muvluv16.rio. This step decodes them (a Python port of AgeReVerse's codec-1
decoder, below), puts their frames in the 360 clips' order (each 360 clip ends
on its first frame again), adds the silent stereo track the 360 clips have, and
encodes them as the 360 needs them:
WMV9 (WMV3) and WMA, 1024x600 at 4 fps, with Windows' own encoder
(x360_wmv_encode.ps1; ffmpeg can't write WMV9). The encoder's random file ID
and creation time are replaced by fixed values, so every build writes the same
bytes.

The clips go to output/x360_movies/game/movie/a/; the copying step puts them in
the game folder in place of the Japanese ones. If Windows can't encode WMV (a
Windows "N" edition without the Media Feature Pack), the build keeps the
Japanese clips and says so in the log.

    python x360/x360_movies.py <Steam muvluv16.rio> <360 game folder> [--out <folder>]
"""
from __future__ import annotations

import repo

import argparse
import hashlib
import math
import shutil
import struct
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

OUT = repo.OUTPUT / "x360_movies"
ENCODER = Path(__file__).with_name("x360_wmv_encode.ps1")
KBPS = 6000     # the 360 clips' video bitrate

# 360 clip (under game/), Steam record (offset, size, sha256 in muvluv16.rio),
# and which Steam frame each of the 360 clip's frames shows
CLIPS = (
    ("movie/a/201_gr_card_insert.wmv", 0x2D7ED8E, 83424,
     "a47a021d9483061081f3aef08f52701d2500915759c18d06657793373b49120b", (0, 1, 0)),
    ("movie/a/202_sheet_belt.wmv", 0x2D93372, 139801,
     "188e5eab24e1ee22e3f0ce7fafd8db2614d72d1a9d5de4b1d7002abb99e42a3d", (0, 1, 2, 0)),
    ("movie/a/203_sheet_move.wmv", 0x2DB558C, 113857,
     "4143fffc1fd8d5fb96edac0eaab8e3a70274cc845429ac99bdd2aabe6abc8fd7", (0, 1, 2, 0)),
)

ASF_HEADER = uuid.UUID("75B22630-668E-11CF-A6D9-00AA0062CE6C").bytes_le
ASF_FILE_PROPERTIES = uuid.UUID("8CABDCA1-A947-11CF-8EE4-00C00C205365").bytes_le
ASF_DATA = uuid.UUID("75B22636-668E-11CF-A6D9-00AA0062CE6C").bytes_le
ASF_SIMPLE_INDEX = uuid.UUID("33000890-E5B1-11CF-89F4-00A0C90349CB").bytes_le


class EncoderMissing(RuntimeError):
    """Windows' WMV encoder isn't available here."""


# ---- Steam's movie records (CRsi)
#
# A 26-byte header (00 01 01 00 x6, width, height, 4 zero bytes, rate in 1/100
# frames per second, 4 zero bytes, frame count), one row per frame (flags, payload
# offset, reserved, mode, a 2-byte parameter for codec 1, payload size), then the
# payloads back to back. Bit 0 of the flags marks a frame that stands alone; the
# others add to the frame before them. The decoder is a Python port of the codec-1
# decoder in AgeReVerse's C CRsi codec (MIT, see LICENSE), checked against it bit
# for bit on every frame used here.

HEAD = bytes.fromhex("00010100000000000000")


class CrsiError(ValueError):
    """A Steam movie record this decoder can't read."""


@dataclass(frozen=True)
class Frame:
    independent: int
    mode: int
    parameter: int | None
    payload: bytes


@dataclass(frozen=True)
class Movie:
    width: int
    height: int
    rate: int          # frames per second x 100
    frames: tuple[Frame, ...]


def parse(data: bytes) -> Movie:
    """The record's frames; the whole of data must be one record."""
    if len(data) < 26 or data[:10] != HEAD:
        raise CrsiError("not a CRsi record")
    width, height = struct.unpack_from("<HH", data, 10)
    rate, count = struct.unpack_from("<H", data, 18)[0], struct.unpack_from("<H", data, 24)[0]
    if data[14:18] != bytes(4) or data[20:24] != bytes(4) or not rate or not 0 < count < 0xFFFF:
        raise CrsiError("unsupported CRsi header")
    pos, rows = 26, []
    for _ in range(count):
        if pos + 9 > len(data):
            raise CrsiError("truncated frame table")
        flags, offset, reserved, mode = struct.unpack_from("<BIHH", data, pos)
        pos += 9
        parameter = None
        if (mode >> 10) & 7 == 1:
            parameter = struct.unpack_from("<H", data, pos)[0]
            pos += 2
        size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if flags not in (0, 1) or reserved or not size:
            raise CrsiError("unsupported frame row")
        rows.append((flags, offset, mode, parameter, size))
    frames, end = [], 0
    for flags, offset, mode, parameter, size in rows:
        if offset != end or pos + offset + size > len(data):
            raise CrsiError("frame payloads are not back to back")
        frames.append(Frame(flags, mode, parameter, data[pos + offset:pos + offset + size]))
        end = offset + size
    if pos + end != len(data) or not frames[0].independent:
        raise CrsiError("bad record end or first frame")
    return Movie(width, height, rate, tuple(frames))


# ---- codec-1 frames (a port of crsi_decode_codec1)

SMALL_DELTA = (
    (-32, 16, -8, -2, 0, 2, 6, 40), (-32, 16, -8, -2, 1, 3, 7, 40),
    (-32, 16, -7, -1, 1, 3, 8, 40), (-32, 16, -7, -1, 2, 4, 8, 40),
    (-32, -8, -2, 0, 2, 4, 8, 40), (-32, -8, -2, 0, 3, 5, 9, 40),
    (-32, -8, -2, 0, 3, 5, 10, 40), (-32, -8, -2, 0, 4, 6, 12, 40),
    (-32, -8, -3, 1, 4, 8, 16, 40), (-32, -8, -3, 1, 5, 9, 17, 40),
    (-32, -9, -3, 1, 5, 9, 18, 40), (-32, -9, -3, 1, 6, 10, 18, 40),
    (-32, -10, -3, 1, 6, 12, 20, 40), (-32, -10, -3, 2, 7, 12, 20, 40),
    (-32, -11, -4, 2, 7, 14, 23, 40), (-32, -11, -4, 2, 7, 14, 23, 40),
    (-30, -11, -4, 3, 8, 15, 24, 40), (-30, -11, -4, 3, 8, 16, 25, 40),
    (-29, -12, -4, 3, 8, 17, 27, 40), (-29, -12, -4, 3, 8, 17, 27, 40),
    (-28, -12, -4, 4, 9, 18, 28, 40), (-28, -12, -4, 4, 9, 18, 29, 40),
    (-28, -12, -4, 4, 9, 19, 30, 40), (-28, -12, -4, 4, 9, 19, 30, 40),
)


def _clip(x: int, lo: int, hi: int) -> int:
    return lo if x < lo else hi if x > hi else x


def _clip16(x: int) -> int:
    return _clip(x, -32768, 32767)


def _wrap16(x: int) -> int:
    """The low 16 bits as a signed number (a C int16_t cast)."""
    return ((x & 0xFFFF) ^ 0x8000) - 0x8000


def _delta_value(d: int, code: int) -> int:
    if abs(d) < 24:
        return -SMALL_DELTA[-d][code] if d < 0 else SMALL_DELTA[d][code]
    # the C code's evaluation order (it rounds differently at d = +-225 otherwise)
    scale = (10.0 / (abs(d) + 25) + 0.16) * d
    return int(math.floor((code - 4.0) * scale + d * 0.5 + 0.5))


def _rgb(y: int, u: int, v: int) -> tuple:
    """A (Y, U, V) colour as the engine's BGRX bytes. >> on Python ints is an
    arithmetic shift, as the C code's asr()."""
    b, g = (u * 29032) >> 16, (u * -5630) >> 16
    r, q = (v * 22970) >> 16, (v * -11702) >> 16
    return _clip(y + b, 0, 255), _clip(y + g + q, 0, 255), _clip(y + r, 0, 255), _clip(y + q, 0, 255)


def _mean(a: tuple, b: tuple) -> list:
    return [(a[0] + b[0]) >> 1, (a[1] + b[1]) >> 1, (a[2] + b[2]) >> 1]


class _Bits:
    """The payload's bits, least significant bit of each byte first."""

    def __init__(self, data: bytes):
        self.buf, self.n, self.pos = data + bytes(8), len(data) * 8, 0

    def get(self, n: int) -> int:
        pos = self.pos
        if pos + n > self.n:
            raise CrsiError("truncated frame")
        self.pos = pos + n
        return (int.from_bytes(self.buf[pos >> 3:(pos >> 3) + 5], "little") >> (pos & 7)) & ((1 << n) - 1)

    def run(self) -> int:
        if not self.get(1):
            return 1
        v = 1
        for _ in range(13):
            v = v * 2 + self.get(1)
            if not self.get(1):
                return v
        raise CrsiError("bad run length")

    def signed(self) -> int:
        sign, more, v, used = self.get(1), self.get(1), 1, 2
        while more and used < 13:
            v = v * 2 + self.get(1)
            used += 1
            if used < 13:
                more = self.get(1)
                used += 1
        return -v if sign else v

    def residual(self, d: int, top_left: bool) -> int:
        if self.get(1):
            code = 4
        elif self.get(1):
            code = 3 if self.get(1) else 5
        elif self.get(1):
            code = 2 if self.get(1) else 6
        else:
            c = self.get(2)
            if not c:
                return self.get(7) * 4 - 256
            code = (2, 1, 0, 7)[c]
        if top_left and d == -258 and code == 2:   # the engine's lookup quirk at the edge
            return 1
        if not -256 <= d <= 255:
            raise CrsiError("residual out of range")
        return _delta_value(d, code)


def decode_frame(frame: Frame, width: int, height: int, out: bytearray) -> None:
    """Decode one codec-1 frame into out (top-down BGRX, width * height * 4 bytes).
    A frame that doesn't stand alone changes out, which holds the frame before it."""
    mode, parameter, independent = frame.mode, frame.parameter, frame.independent
    if not ((mode == 0x575 and parameter == 8) or (mode in (0x56D, 0x52C, 0x524) and parameter == 32767)):
        raise CrsiError(f"unsupported codec profile {mode:#x}/{parameter}")
    if not width or not height or (width | height) & 1 or len(out) != width * height * 4:
        raise CrsiError("bad frame size")
    bits = _Bits(frame.payload)
    get, signed, residual = bits.get, bits.signed, bits.residual
    rbits = ((mode >> 6) & 7) + 1
    ystep = 1 << (8 - (((mode >> 3) & 7) + 1))
    ustep, vstep = 1 << (10 - rbits), 1 << (10 - ((mode & 7) + 1))
    row = width * 4

    def put(p: int, v: tuple) -> None:
        if independent:
            out[p:p + 4] = bytes(v)
        else:
            for k in range(4):
                out[p + k] = _clip(out[p + k] + 2 * (v[k] - 128), 0, 255)

    def put_block(p: int, tl: tuple, tr: tuple, bl: tuple, br: tuple) -> None:
        put(p, tl)
        put(p + 4, tr)
        put(p + row, bl)
        put(p + row + 4, br)

    above = [(0, 0, 0)] * (width // 2)
    for y in range(0, height, 2):
        sy, su, sv = 128, 0, 0
        prev_top = (0, 0, 0)
        x = 0
        while x < width:
            # a run of coded 2x2 blocks
            n = bits.run()
            if n > (width - x) // 2:
                raise CrsiError("run past the row end")
            last = (0, 0, 0, 0)
            for _ in range(n):
                left, up = (sy, su, sv), above[x // 2]
                copy = get(1)
                if copy:
                    sy, su, sv = up
                else:
                    sy = _clip16(sy + up[0]) >> 1
                    su = _clip16(su + up[1] + independent) >> 1
                    sv = _clip16(sv + up[2] + independent) >> 1
                    if get(1):
                        s = signed()
                        if independent:     # two signed-byte saturating additions
                            t = (s * (ystep // 2)) & 0xFF
                            sy = _clip(sy + (t - 256 if t >= 128 else t) * 2, 0, 255)
                        else:
                            sy += s * ystep
                    if independent:
                        sy &= 255
                    else:
                        sy = _wrap16(sy & (65536 - ystep))
                        su = _wrap16(su & (65536 - ustep))
                        sv = _wrap16(sv & (65536 - vstep))
                    if get(1):
                        sv = _clip16(sv + signed() * vstep)
                    if get(1):
                        before = bits.pos
                        su = _clip16(su + signed() * ustep)
                        # the engine's MMX packing also adds the code's length to V
                        sv = _clip16(sv + ((bits.pos - before) >> (rbits - 2)))
                flat = get(1)
                broadcast = 0
                if not independent:
                    broadcast = flat
                    if not flat:
                        flat = get(1)
                state = (sy, su, sv)
                br = _rgb(sy, su, sv)
                p = (y * width + x) * 4
                if broadcast:   # start from the previous frame's bottom-right pixel
                    base = bytes(out[p + row + 4:p + row + 8])
                    out[p:p + 8] = base + base
                    out[p + row:p + row + 8] = base + base
                if flat:
                    tr = state
                    put_block(p, br, br, br, br)
                else:
                    if copy:
                        tr = state
                    else:
                        t = _mean(up, state)
                        t[0] = _clip(up[0] + residual(sy - up[0], False), 0, 255)
                        tr = tuple(t)
                    bl = _mean(left, state)
                    bl[0] = left[0] + residual(sy - left[0], False)
                    tl = _mean(prev_top, tr)
                    tl[0] = prev_top[0] + residual(tr[0] - prev_top[0], True)
                    put_block(p, _rgb(*tl), _rgb(*tr), _rgb(*bl), br)
                last = br
                above[x // 2] = state
                prev_top = tr
                x += 2
            if x >= width:
                break
            # a run of blocks that repeat the last colour
            n = bits.run()
            if n > (width - x) // 2:
                raise CrsiError("run past the row end")
            if independent and n >= parameter:
                code = get(6)
                sy = _clip(sy + (0, 1, 2, 4)[code & 3], 0, 255)
                su = _clip16(su + (-12, -4, 0, 4)[(code >> 4) & 3])
                sv = _clip16(sv + (-12, -4, 0, 4)[(code >> 2) & 3])
                last = _rgb(sy, su, sv)
            state = (sy, su, sv)
            for _ in range(n):
                put_block((y * width + x) * 4, last, last, last, last)
                above[x // 2] = state
                x += 2
            prev_top = state


def decode_all(movie: Movie) -> list[bytes]:
    """Every frame of the movie as top-down RGB bytes."""
    surface = bytearray(movie.width * movie.height * 4)
    frames = []
    for frame in movie.frames:
        decode_frame(frame, movie.width, movie.height, surface)
        rgb = bytearray(len(surface) // 4 * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = surface[2::4], surface[1::4], surface[0::4]
        frames.append(bytes(rgb))
    return frames


# ---- uncompressed AVI (the encoder's input)

def _chunk(cid: bytes, data: bytes) -> bytes:
    return cid + struct.pack("<I", len(data)) + data + (b"\0" if len(data) & 1 else b"")


def _list(kind: bytes, data: bytes) -> bytes:
    return _chunk(b"LIST", kind + data)


def write_avi(path: Path, frames: list[bytes], width: int, height: int, fps: int,
              rate: int = 48000, channels: int = 2) -> None:
    """frames (top-down RGB) as 24-bit bottom-up DIB frames, with silent 16-bit PCM."""
    stride = width * 3
    if stride % 4:
        raise ValueError("width must make 4-byte DIB rows")
    fsize = stride * height
    per = rate // fps * channels * 2            # audio bytes per video frame
    dibs = []
    for rgb in frames:
        bgr = bytearray(len(rgb))
        bgr[0::3], bgr[1::3], bgr[2::3] = rgb[2::3], rgb[1::3], rgb[0::3]
        dibs.append(b"".join(bgr[y * stride:(y + 1) * stride] for y in range(height - 1, -1, -1)))
    n = len(frames)
    avih = struct.pack("<14I", 1000000 // fps, fsize * fps, 0, 0x10, n, 0, 2, fsize, width, height, 0, 0, 0, 0)
    vstrh = b"vidsDIB " + struct.pack("<IHHIIIIIIIIhhhh", 0, 0, 0, 0, 1, fps, 0, n, fsize, 0xFFFFFFFF, 0,
                                      0, 0, width, height)
    vstrf = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, fsize, 0, 0, 0, 0)
    astrh = b"auds" + bytes(4) + struct.pack("<IHHIIIIIIIIhhhh", 0, 0, 0, 0, 1, rate, 0, rate * n // fps, per,
                                             0xFFFFFFFF, channels * 2, 0, 0, 0, 0)
    astrf = struct.pack("<HHIIHH", 1, channels, rate, rate * channels * 2, channels * 2, 16)
    hdrl = _list(b"hdrl", _chunk(b"avih", avih)
                 + _list(b"strl", _chunk(b"strh", vstrh) + _chunk(b"strf", vstrf))
                 + _list(b"strl", _chunk(b"strh", astrh) + _chunk(b"strf", astrf)))
    movi, idx, off = [], [], 4
    for dib in dibs:
        for cid, data in ((b"00db", dib), (b"01wb", bytes(per))):
            c = _chunk(cid, data)
            idx.append(cid + struct.pack("<III", 0x10, off, len(data)))
            movi.append(c)
            off += len(c)
    body = b"AVI " + hdrl + _list(b"movi", b"".join(movi)) + _chunk(b"idx1", b"".join(idx))
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


# ---- ASF (WMV) header

def _file_properties(b: bytes | bytearray) -> int:
    """Offset of the ASF File Properties object."""
    if b[:16] != ASF_HEADER:
        raise ValueError("not an ASF file")
    pos = 30
    for _ in range(struct.unpack_from("<I", b, 24)[0]):
        if b[pos:pos + 16] == ASF_FILE_PROPERTIES:
            return pos
        pos += struct.unpack_from("<Q", b, pos + 16)[0]
    raise ValueError("no ASF File Properties object")


def creation_date(wmv: bytes) -> bytes:
    """A WMV's 8-byte creation date."""
    p = _file_properties(wmv)
    return bytes(wmv[p + 48:p + 56])


def fix_ids(wmv: bytes, name: str, created: bytes) -> bytes:
    """The encoder's random file ID (in the File Properties, Data and index
    objects) and its creation date replaced by fixed values."""
    b = bytearray(wmv)
    p = _file_properties(b)
    old, new = bytes(b[p + 24:p + 40]), hashlib.md5(name.encode()).digest()
    b[p + 24:p + 40] = new
    b[p + 48:p + 56] = created
    pos = struct.unpack_from("<Q", b, 16)[0]       # the objects after the header
    while pos + 24 <= len(b):
        guid, size = bytes(b[pos:pos + 16]), struct.unpack_from("<Q", b, pos + 16)[0]
        if guid in (ASF_DATA, ASF_SIMPLE_INDEX) and b[pos + 24:pos + 40] == old:
            b[pos + 24:pos + 40] = new
        elif guid == ASF_DATA:
            raise ValueError("the Data object's file ID differs from the header's")
        if not size:
            break
        pos += size
    return bytes(b)


# ---- the step

def encode(avi: Path, wmv: Path, width: int, height: int, fps: int, log=sys.stdout) -> None:
    """avi -> wmv (WMV3 + WMA) with Windows' encoder (x360_wmv_encode.ps1)."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-File", ENCODER, avi, wmv, str(width), str(height), str(fps), str(KBPS)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        raise EncoderMissing(f"PowerShell could not be started: {e}") from e
    print(r.stdout.strip(), file=log, flush=True)
    if r.returncode or not wmv.exists() or not wmv.stat().st_size:
        print(r.stderr.strip(), file=log, flush=True)
        raise EncoderMissing("Windows' WMV encoder failed (see above)")


def build(steam_rio: Path, game: Path, out: Path = OUT, log=sys.stdout) -> int:
    """Write the English clips under out/game/; returns how many."""
    if out.exists():
        shutil.rmtree(out)          # nothing from an earlier build stays
    work = out / "work"
    work.mkdir(parents=True)
    with open(steam_rio, "rb") as f:
        records = []
        for target, off, size, sha, picks in CLIPS:
            f.seek(off)
            data = f.read(size)
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError(f"{steam_rio} at {off:#x}: not the expected Steam clip for {target}")
            records.append(data)
    for (target, off, size, sha, picks), data in zip(CLIPS, records):
        movie = parse(data)
        frames = decode_all(movie)
        fps = movie.rate // 100
        name = Path(target).name
        avi, wmv = work / (Path(target).stem + ".avi"), work / name
        write_avi(avi, [frames[i] for i in picks], movie.width, movie.height, fps)
        encode(avi, wmv, movie.width, movie.height, fps, log)
        dst = out / "game" / target
        dst.parent.mkdir(parents=True, exist_ok=True)
        created = creation_date((game / target).read_bytes())
        dst.write_bytes(fix_ids(wmv.read_bytes(), target, created))
        print(f"{target}: {len(picks)} frames from Steam's {len(movie.frames)}, {dst.stat().st_size} bytes",
              file=log, flush=True)
    shutil.rmtree(work)
    return len(CLIPS)


def install(out_game_folder: Path, src: Path = OUT, log=sys.stdout) -> int:
    """Copy the English clips (if this build made them) into the game folder being
    built, before the untouched files are copied around them."""
    n = 0
    for f in sorted((src / "game").rglob("*.wmv")) if (src / "game").is_dir() else []:
        dst = out_game_folder / "game" / f.relative_to(src / "game")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
        n += 1
    print(f"English movies installed: {n}", file=log, flush=True)
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("steam_rio", type=Path, help="Steam's muvluv16.rio")
    ap.add_argument("game", type=Path, help="the 360 game folder (the one holding movie/)")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    try:
        n = build(a.steam_rio, a.game, a.out)
    except EncoderMissing as e:
        if a.out.exists():
            shutil.rmtree(a.out)
        print(f"{e}\nThe Japanese cockpit movies are kept; everything else is in English.", flush=True)
        return 0
    print(f"{n} English movies in {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
