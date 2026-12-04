#!/usr/bin/env python3
"""Draw English menu art for the Muv-Luv 360 in the style of the originals.

Writes edited copies of exported images (output/x360_images, see
x360_images.py) into x360_image_edits/, which x360_patch.py puts back into
the game. Every image keeps its size; styles are measured from the original
image itself, so each colour variant (normal / highlighted / disabled) keeps
its own palette:

  glow  - transparent label (title-menu buttons): per-row fill gradient and the
          halo around the letters (colour and alpha by distance) are sampled from
          the Japanese label, then applied to the English text.
  pill  - pause-menu pill buttons: the Japanese is removed by repeating a
          text-free column of the pill (the pill only varies vertically), then
          white text with the original's darker drop shadow is drawn.
  steam - title-menu cursor images are replaced by the Steam/PC version's
          English buttons of the same size and state (output/steam_images,
          exported like x360_images.py); "Movies" has no Steam button and is drawn
          in the style measured from Steam's "Jukebox" button.
  title - title backgrounds: the menu area is copied from the 360's own
          text-free version of the art, then Steam's pink (selectable) or grey
          (locked) word art is placed at each line's centre. The logo is untouched.

    python x360_menu_art.py            (needs Pillow; Segoe UI Black from Windows)

The images are game art: keep inputs and outputs private.
"""
from __future__ import annotations
import repo  # noqa: F401  (repository paths; rUGP on sys.path)

import os
import statistics
import numpy as np

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from x360_art import DST, SRC, STEAM, over, save_all, to_image

FONT = r"C:\Windows\Fonts\seguibl.ttf"
SS = 4  # supersampling for smooth glyph edges

# title-menu cursor images (312x48): the 360 file -> the Steam image with the same word
# and state (orange = cursor, grey = cursor on a locked item), or a word to draw in
# the style of a Steam image where Steam has no such button
OVERLAY = {
    "a_00784423_312x48.png": "s_157DC696_312x48.png",   # Start
    "a_00785511_312x48.png": "s_157DD364_312x48.png",   # Load
    "a_00785FF3_312x48.png": "s_157DDF3A_312x48.png",   # Options
    "a_0083CE25_312x48.png": "s_157DF1A8_312x48.png",   # Extras (360: Premium)
    "a_00787781_312x48.png": "s_157DA2E4_312x48.png",   # Extras, locked
    "a_008F17B9_312x48.png": "s_157D7A6C_312x48.png",   # Load, locked
    "a_00D0192F_312x48.png": "s_158EA366_312x48.png",   # Gallery (360: Album)
    "a_00D02A7F_312x48.png": "s_158EB464_312x48.png",   # Jukebox (360: Music)
    "a_00D03BF3_312x48.png": ("Movies", "s_158EB464_312x48.png"),   # 360 Movies: no Steam button
    "a_00D0459D_312x48.png": "s_158ED65A_312x48.png",   # Clear List
    "a_00D05B6D_312x48.png": "s_158EC5F6_312x48.png",   # Theater (360: warning theater)
}
# words baked into the title backgrounds: (pink = selectable, grey = locked)
WORD_ART = {
    ("Start", "pink"): "s_157D6D22_312x48.png", ("Load", "pink"): "s_157D83A8_312x48.png",
    ("Load", "grey"): "s_157D7A6C_312x48.png", ("Options", "pink"): "s_157D8FEC_312x48.png",
    ("Extras", "pink"): "s_157DACE4_312x48.png", ("Extras", "grey"): "s_157DA2E4_312x48.png",
    ("Gallery", "pink"): "s_158E30B6_312x48.png", ("Jukebox", "pink"): "s_158E5B4E_312x48.png",
    ("Jukebox", "grey"): "s_158E4244_312x48.png", ("Clear List", "pink"): "s_158E7E6E_312x48.png",
    ("Theater", "pink"): "s_158E6D7E_312x48.png", ("Theater", "grey"): "s_158E4F24_312x48.png",
    ("Movies", "pink"): ("Movies", "s_158E5B4E_312x48.png"), ("Movies", "grey"): ("Movies", "s_158E4244_312x48.png"),
    ("Start Extra", "pink"): "s_157E709A_536x56.png", ("Start Unlimited", "pink"): "s_157EA3A8_536x56.png",
    ("Start Extra", "grey"): "s_157E709A_536x56.png", ("Start Unlimited", "grey"): "s_157EA3A8_536x56.png",
}
TITLE_CLEAN = "a_0061BF95_1280x750.png"   # the same title art without menu words
TITLES = {
    "a_006D0781_1280x750.png": ["Start", "Load", "Options", "Extras"],
    "a_00788425_1280x750.png": ["Start", "Load", "Options", "Extras"],
    "a_0083E0EF_1280x750.png": ["Start", "Load", "Options", "Extras"],
    "a_008F1F95_1280x750.png": ["Start", "Load", "Options", "Extras"],
    "a_009A8599_1280x750.png": ["Start Extra", "Start Unlimited"],
    "a_00A5FA11_1280x750.png": ["Start Extra", "Start Unlimited"],      # blue (after-clear) title
    "a_00C49D31_1280x750.png": ["Gallery", "Jukebox", "Movies", "Clear List", "Theater"],
    "a_00D06F79_1280x750.png": ["Gallery", "Jukebox", "Movies", "Clear List", "Theater"],
}
PILL = {   # pause menu
    "a_0C6B9A27_148x47.png": "Save", "a_0C6BA605_148x47.png": "Save", "a_0C6BB0E7_148x47.png": "Save",
    "a_0C6BB8CB_148x47.png": "Load", "a_0C6BC36D_148x47.png": "Load", "a_0C6BCD3F_148x47.png": "Load",
    "a_0C6BD4A5_178x47.png": "Options", "a_0C6BE6C1_178x47.png": "Options",
    "a_0C6BF695_268x47.png": "Quit Game", "a_0C6C1205_268x47.png": "Quit Game",
    "a_0C6C2A0B_148x47.png": "Close", "a_0C6C38F3_148x47.png": "Close",
}
def text_mask(text: str, size: int, box: tuple[int, int], center: tuple[float, float],
              max_width: int | None = None) -> Image.Image:
    """Anti-aliased 'L' mask of `text`, cap height centred on `center`."""
    while True:
        font = ImageFont.truetype(FONT, size * SS)
        l, t, r, b = font.getbbox(text)
        cap_t, cap_b = font.getbbox("H")[1], font.getbbox("H")[3]
        if max_width is None or (r - l) / SS <= max_width or size <= 8:
            break
        size -= 1
    W, H = box
    big = Image.new("L", (W * SS, H * SS), 0)
    x = center[0] * SS - (l + r) / 2
    y = center[1] * SS - (cap_t + cap_b) / 2
    ImageDraw.Draw(big).text((x, y), text, font=font, fill=255)
    return big.resize((W, H), Image.LANCZOS)


def cap_size(target_cap: float) -> int:
    """Font size whose capital height is about target_cap pixels."""
    f = ImageFont.truetype(FONT, 100)
    t, b = f.getbbox("H")[1], f.getbbox("H")[3]
    return max(8, round(target_cap * 100 / (b - t)))


def rings(mask: Image.Image, n: int) -> list[Image.Image]:
    """Binary rings at distance 1..n outside the (thresholded) mask."""
    cur = mask.point(lambda v: 255 if v >= 128 else 0)
    out = []
    for _ in range(n):
        nxt = cur.filter(ImageFilter.MaxFilter(3))
        out.append(ImageChops.subtract(nxt, cur))
        cur = nxt
    return out


# ---------------------------------------------------------------- glow labels
def sample_glow(im: Image.Image):
    """Per-row fill colours, the core's row span, and halo (colour, alpha) by distance."""
    w, h = im.size
    px = im.load()
    a = im.getchannel("A")
    solid = a.point(lambda v: 255 if v == 255 else 0)
    inner = solid.filter(ImageFilter.MinFilter(5)).load()
    fill = {}
    for y in range(h):
        cols = [px[x, y][:3] for x in range(w) if inner[x, y]]
        if cols:
            fill[y] = tuple(int(statistics.median(c[i] for c in cols)) for i in range(3))
    halo = []
    for ring in rings(solid, 6):
        rp = ring.load()
        pts = [px[x, y] for y in range(h) for x in range(w) if rp[x, y]]
        if not pts:
            break
        rgb = tuple(int(statistics.median(p[i] for p in pts)) for i in range(3))
        alpha = int(statistics.median(p[3] for p in pts))
        if alpha < 4:
            break
        halo.append((rgb, alpha))
    ys = sorted(fill)
    return fill, (ys[0], ys[-1]), halo


def render_glow(src: Image.Image, text: str) -> Image.Image:
    fill, (y0, y1), halo = sample_glow(src)
    w, h = src.size
    a = src.getchannel("A").point(lambda v: 255 if v >= 250 else 0).getbbox()
    if a and a[3] - a[1] > y1 - y0 + 4:      # letters taller than the sampled core rows
        y0, y1 = a[1], a[3] - 1
    cap = (y1 - y0 + 1) * 0.92
    mask = text_mask(text, cap_size(cap), (w, h), (w / 2, (y0 + y1) / 2), max_width=w - 2 * len(halo) - 4)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    op = out.load()
    for (rgb, alpha), ring in zip(halo, rings(mask, len(halo))):
        rp = ring.load()
        for y in range(h):
            for x in range(w):
                if rp[x, y]:
                    op[x, y] = rgb + (alpha,)
    mp = mask.load()
    for y in range(h):
        rgb = fill.get(min(max(y, y0), y1)) or fill[min(fill, key=lambda k: abs(k - y))]
        for x in range(w):
            m = mp[x, y]
            if m:
                below = op[x, y]
                t = m / 255
                op[x, y] = tuple(round(rgb[i] * t + below[i] * (1 - t)) for i in range(3)) + \
                    (round(255 * t + below[3] * (1 - t)),)
    return out


# ---------------------------------------------------------------- pills
def render_pill(src: Image.Image, text: str) -> Image.Image:
    im = src.convert("RGBA")
    w, h = im.size
    px = im.load()
    mid = h // 2
    flat = px[w - 14, mid]                       # the pill's interior colour
    ref_x = w - 14
    ref = [px[ref_x, y] for y in range(h)]
    # straight section: columns whose top rim matches the reference column
    caps = [x for x in range(w) if [px[x, y] for y in range(0, 4)] == ref[0:4] and px[x, 4] == ref[4]]
    x_lo, x_hi = min(caps), max(caps)
    for x in range(x_lo, x_hi + 1):
        for y in range(h):
            px[x, y] = ref[y]
    shadow_rgb = tuple(max(0, round(c * f)) for c, f in zip(flat[:3], (1.0, 0.935, 0.74)))
    cap = (h - 18) * 0.62
    cx = (x_lo + x_hi) / 2
    mask = text_mask(text, cap_size(cap), (w, h), (cx, h / 2), max_width=x_hi - x_lo - 6)
    shadow = ImageChops.offset(mask, 2, 2).filter(ImageFilter.MaxFilter(3))
    sp, mp = shadow.load(), mask.load()
    for y in range(h):
        for x in range(x_lo, x_hi + 1):
            base = px[x, y]
            s = sp[x, y] / 255
            c = tuple(round(shadow_rgb[i] * s + base[i] * (1 - s)) for i in range(3))
            t = mp[x, y] / 255
            c = tuple(round(254 * t + c[i] * (1 - t)) for i in range(3))
            px[x, y] = c + (base[3],)
    return im


# ---------------------------------------------------------------- Steam art
def steam_art(spec) -> Image.Image:
    """A Steam image, or (word, style image): the word drawn in that image's style."""
    if isinstance(spec, tuple):
        word, style = spec
        return render_glow(Image.open(STEAM / style).convert("RGBA"), word)
    return Image.open(STEAM / spec).convert("RGBA")


def render_overlay(src: Image.Image, spec) -> Image.Image:
    art = steam_art(spec)
    if art.size != src.size:
        raise ValueError(f"Steam art is {art.size}, 360 image is {src.size}")
    return art


# the Extra / Unlimited choice: the 360 bakes one entry bright and the other dim into
# each background (pink title: Extra bright; blue after-clear title: Unlimited bright).
# Steam has only the bright art (the PC dims the other entry at runtime), so "dim" is
# that art at DIM opacity, measured on the 360's own words (dim/bright contrast 0.57-0.61)
START_STATES = {
    "a_009A8599_1280x750.png": {"Start Extra": "bright", "Start Unlimited": "dim"},
    "a_00A5FA11_1280x750.png": {"Start Extra": "dim", "Start Unlimited": "bright"},
}
DIM = 0.6
TITLE_PLATES = {"a_00A5FA11_1280x750.png": "s_157EDBC4_1280x750.png"}   # Steam blue title, no words


def render_title(src: Image.Image, words: list[str], name: str = "") -> Image.Image:
    """Replace the menu words baked into a title background with Steam's word art."""
    im = src.convert("RGBA")
    clean = (steam_art(TITLE_PLATES[name]) if name in TITLE_PLATES
             else Image.open(SRC / TITLE_CLEAN)).convert("RGBA")
    W, H = im.size
    X0, Y0, X1, Y1 = 700, 360, 1275, 740
    a, c = im.load(), clean.load()
    diff = [[sum(abs(a[x, y][i] - c[x, y][i]) for i in range(3)) > 24 for x in range(X0, X1)] for y in range(Y0, Y1)]
    rows = [Y0 + j for j, r in enumerate(diff) if sum(r) > 2]
    lines, cur = [], [rows[0]]
    for y in rows[1:]:
        if y - cur[-1] > 3:
            lines.append(cur)
            cur = []
        cur.append(y)
    lines.append(cur)
    if len(lines) != len(words):
        raise ValueError(f"found {len(lines)} menu lines, expected {len(words)}")
    placed = []
    for ln, word in zip(lines, words):
        pts = [(X0 + i, y) for y in ln for i, d in enumerate(diff[y - Y0]) if d]
        xs = [p[0] for p in pts]
        sat = statistics.mean(max(a[x, y][:3]) - min(a[x, y][:3]) for x, y in pts)
        state = "grey" if sat < 40 else "pink"
        placed.append(((min(xs) + max(xs)) / 2, (ln[0] + ln[-1]) / 2, word, state))
    # whole menu area from the clean art (everything else is identical)
    xs0 = min(X0 + i for y in rows for i, d in enumerate(diff[y - Y0]) if d)
    box = (max(0, xs0 - 12), rows[0] - 12, X1, rows[-1] + 13)
    im.paste(clean.crop(box), box[:2])
    for cx, cy, word, state in placed:
        if name in START_STATES:
            look = START_STATES[name][word]
            art = steam_art(WORD_ART[(word, "pink")]).convert("RGBA")
            if look == "dim":
                art.putalpha(art.getchannel("A").point(lambda v: round(v * DIM)))
        else:
            art = steam_art(WORD_ART[(word, state)])
            if state == "grey" and word.startswith("Start "):
                art = art.convert("LA").convert("RGBA")     # locked: no grey version on Steam
        im.alpha_composite(art, (round(cx - art.width / 2), round(cy - art.height / 2)))
    return im



# full-screen menu frames and their highlight overlays (pink theme), relabelled
# in place by x360_menu_frames (see there); boxes are pixel rectangles
PINK_INK = "pink"
PROMPTS_3 = [((806, 688, 930, 740), (846, 920), "OK"), ((936, 688, 1141, 740), (980, 1130), "Delete"),
             ((1149, 688, 1266, 740), (1192, 1256), "Back")]
PILL_CAP = 15
FRAMES = {
    "a_01F9F2D9_1280x750.png": {   # options
        "title": "s_167A8766_352x163",
        "pills": [((245, 146, 463, 197), "Voice Skip"), ((245, 278, 583, 328), "Auto-Read Speed"),
                  ((245, 416, 541, 467), "Auto-Skip Mode"), ((245, 556, 541, 606), "Auto-Skip Speed"),
                  ((717, 146, 956, 197), "Music Volume"), ((717, 276, 936, 327), "Effects Volume"),
                  ((717, 416, 976, 467), "Voice Volume")],
        "rows": [((270, 212, 560, 250), ["On", "Off"]), ((240, 342, 600, 382), ["Fast", "Medium", "Slow"]),
                 ((262, 482, 560, 522), ["Read Text", "All Text"]), ((262, 622, 660, 662), ["Normal", "High Speed"])],
        "prompts": [((697, 688, 898, 740), (737, 886), "Select"), ((906, 688, 1141, 740), (952, 1130), "Defaults"),
                    ((1149, 688, 1266, 740), (1192, 1256), "Back")],
    },
    "a_01DFEEEF_1280x750.png": {"title": "s_165B2D56_352x163", "prompts": PROMPTS_3},   # load
    "a_140D0E69_1280x750.png": {"title": "s_165A3C16_352x163", "prompts": PROMPTS_3},   # save
}
OVERLAY_PILLS = {   # option labels, highlighted
    "a_01FD9A93_360x64.png": "Voice Skip", "a_01FDB223_360x64.png": "Auto-Read Speed",
    "a_01FDD495_360x64.png": "Auto-Skip Mode", "a_01FDF13D_360x64.png": "Auto-Skip Speed",
    "a_01FE0FCB_360x64.png": "Music Volume", "a_01FE2A15_360x64.png": "Effects Volume",
    "a_01FE4149_360x64.png": "Voice Volume",
}
# not yet: the quicksave/quickload popups (a_140C981D, a_140CAE51, a_140CC1C5,
# a_140CD6AF, 1280x720) are frames nested in an animation object, which
# x360_imgpatch cannot re-reference yet
OVERLAY_ROWS = {    # option choices, shown when selected
    "a_01FE5D85_440x84.png": ["On", "Off"], "a_01FE6ECB_440x84.png": ["Fast", "Medium", "Slow"],
    "a_01FE7F5B_440x84.png": ["Read Text", "All Text"], "a_01FE8ECB_440x84.png": ["Normal", "High Speed"],
}


ROW_SIZE: dict = {}   # option-row text size used on the frame, reused by its highlight overlay


TITLE_PAINT = (0, 0, 330, 140)   # the 360 heart + title and its glow (frames/panels start below)
TITLE_FADE = 20                  # px at the box's bottom/right edges blended back into the 360 page


def steam_title(src: Image.Image, art_name: str) -> Image.Image:
    """Steam's top-left title art (hearts + word) in place of the 360 heading.

    The 360 heading is painted out with a Steam background plate (the same page
    without labels), then the Steam art is placed where it lines up with the 360
    heart, as on the Clear List. The plate's heart pattern is a few levels off
    the 360's, so towards the box's bottom/right edges the plate fades back into
    the 360 page; pixels that differ a lot (the old title's glow) stay painted out."""
    import x360_clearlist as CL
    page = np.asarray(src.convert("RGBA")).astype(np.float32)
    plate = CL._load(CL.PLATE[CL.EXTRA_PAGE], CL.STEAM)
    art = CL.steam(art_name + ".png")
    x, y, _ = CL._place(page, art, CL.TITLE_BOX)
    x0, y0, x1, y1 = TITLE_PAINT
    pg, pl = page[y0:y1, x0:x1], plate[y0:y1, x0:x1]
    yy, xx = np.mgrid[y0:y1, x0:x1]
    wt = np.clip(np.minimum(y1 - 0.5 - yy, x1 - 0.5 - xx) / TITLE_FADE, 0, 1)
    wt = np.where(np.abs(pg - pl).max(axis=2) > 20, 1.0, wt)[..., None]
    out = page.copy()
    out[y0:y1, x0:x1] = pl * wt + pg * (1 - wt)
    over(out, art, x, y)
    return to_image(out)


def render_frame(src: Image.Image, spec: dict) -> Image.Image:
    import x360_menu_frames as MF
    im = steam_title(src, spec["title"]) if "title" in spec else src.convert("RGBA")
    for box, text in spec.get("pills", ()):
        MF.relabel_pill(im, box, text, cap=PILL_CAP)
    for box, texts in spec.get("rows", ()):
        ROW_SIZE[tuple(texts)] = MF.relabel_rows(im, box, texts, transparent=False)
    for box, tb, text in spec.get("prompts", ()):
        MF.relabel_pill(im, box, text, text_box=tb, cap=PILL_CAP + 2)
    return im


def render_overlay_pill(src: Image.Image, text: str) -> Image.Image:
    import x360_menu_frames as MF
    im = src.convert("RGBA")
    box = im.getchannel("A").point(lambda v: 255 if v > 200 else 0).getbbox()
    MF.relabel_pill(im, box, text, cap=PILL_CAP)
    return im


def render_overlay_rows(src: Image.Image, texts: list[str]) -> Image.Image:
    import x360_menu_frames as MF
    im = src.convert("RGBA")
    # same size as the frame's text, so the highlight fully covers it
    MF.relabel_rows(im, (0, 0) + im.size, texts, transparent=True, cap=ROW_SIZE[tuple(texts)])
    return im


def _tables():
    return {"OVERLAY": (OVERLAY, render_overlay), "PILL": (PILL, render_pill), "TITLES": (TITLES, render_title),
            "FRAMES": (FRAMES, render_frame), "OVERLAY_PILLS": (OVERLAY_PILLS, render_overlay_pill),
            "OVERLAY_ROWS": (OVERLAY_ROWS, render_overlay_rows)}


def _render_one(job) -> dict:
    """One image of the tables above (worker process safe); returns the ROW_SIZE
    entries it set (render_frame measures a row's text size, its highlight overlay
    in OVERLAY_ROWS reuses it, so the overlays run after the frames)."""
    table, name, row_size = job
    ROW_SIZE.update(row_size)
    before = dict(ROW_SIZE)
    specs, fn = _tables()[table]
    src = Image.open(SRC / name).convert("RGBA")
    out = fn(src, specs[name], name) if fn is render_title else fn(src, specs[name])
    assert out.size == src.size
    out.save(DST / name)
    return {k: v for k, v in ROW_SIZE.items() if before.get(k) != v}


# the page generators; each reads only the source exports and the images the tables
# above wrote (the save page for "Back" / "OK" and the pill style), never each other's
GENERATORS = ["x360_clearlist", "x360_gallery", "x360_calendar", "x360_options_blue", "x360_backlog", "x360_music", "x360_cg_steam"]


def _render_module(name: str) -> int:
    import importlib
    return save_all(importlib.import_module(name).render_all(log=lambda *_: None))


def main() -> int:
    """Every image is drawn by exactly one job and only from its inputs, so running the
    jobs in parallel writes the same files as running them one by one."""
    from concurrent.futures import ProcessPoolExecutor
    DST.mkdir(exist_ok=True)
    tables = _tables()
    names = [name for specs, _ in tables.values() for name in specs]
    assert len(names) == len(set(names)), "an image is in two tables"
    first = [(t, name, {}) for t, (specs, _) in tables.items() if t != "OVERLAY_ROWS" for name in specs]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        row_size = {}
        for got in ex.map(_render_one, first):
            for k, v in got.items():
                assert row_size.setdefault(k, v) == v, f"two sizes for the row {k}"
        rows = [("OVERLAY_ROWS", name, row_size) for name in tables["OVERLAY_ROWS"][0]]
        list(ex.map(_render_one, rows))
        n = len(first) + len(rows)
        # the generators start only once every table image is written (they read some)
        n += sum(ex.map(_render_module, GENERATORS))
    print(f"wrote {n} images to {DST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
