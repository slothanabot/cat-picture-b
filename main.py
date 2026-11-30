#!/usr/bin/env python3
"""Peek-a-Boo Kitten — make.fun Cutest Cat Picture Showdown (Account B).

Draws a grey-and-white kitten peeking out of a cardboard box over a soft
pink blanket, on a pastel pink background: big green eyes, tiny pink nose,
whiskers, blush, a pink bow and a little floating heart.

Pure standard library only (no Pillow, no network): a small 2x-supersampled
rasterizer plus a hand-rolled PNG encoder. Deterministic output.

Writes /output/entry.png (1024x1024, well under the 1 MiB gate) and, on a
best-effort basis, a copy next to this script for the README preview.
"""

import math
import os
import struct
import sys
import zlib

W = 1024
H = 1024
S = 2  # supersample factor; raster works at W*S x H*S, then downsamples


# ---------------------------------------------------------------- palette
PINK_BG_TOP = (255, 233, 240)
PINK_BG_BOT = (255, 208, 222)
DOT = (255, 244, 248)
HEART_BG = (255, 182, 203)
KRAFT = (201, 155, 106)
KRAFT_LIGHT = (217, 177, 131)
KRAFT_DARK = (178, 132, 86)
BOX_DARK = (107, 74, 47)
BOX_INNER = (84, 56, 35)
TAPE = (185, 138, 90)
CORRUG = (190, 143, 95)  # faint vertical rib on the cardboard front face
BLANKET = (255, 183, 201)
BLANKET_DARK = (244, 158, 182)
BLANKET_LIGHT = (255, 205, 219)
GREY = (154, 163, 173)
GREY_DARK = (122, 131, 141)
GREY_LIGHT = (178, 186, 194)
WHITE = (255, 255, 255)
CREAM = (250, 248, 245)
PINK_EAR = (255, 170, 196)
NOSE = (242, 125, 155)
BOW = (247, 109, 155)
BOW_DARK = (228, 84, 132)
GREEN = (62, 155, 79)
GREEN_DARK = (38, 120, 58)
BLACK = (30, 30, 34)
BLUSH = (255, 179, 194)
WHISKER = (120, 120, 125)
HEART = (247, 109, 155)
SHADOW = (232, 178, 196)


def blend(a, b, t):
    """Blend color a toward b by t (0..1)."""
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.rows = [bytearray(w * 3) for _ in range(h)]

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w, x1)
        if x1 <= x0:
            return
        row = self.rows[y]
        row[x0 * 3:x1 * 3] = bytes(color) * (x1 - x0)

    def rect(self, x0, y0, x1, y1, color):
        for y in range(max(0, y0), min(self.h, y1)):
            self._span(y, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color):
        for y in range(max(0, cy - ry), min(self.h, cy + ry + 1)):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            self._span(y, int(cx - dx), int(cx + dx) + 1, color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def poly(self, pts, color):
        """Scanline fill of a polygon [(x, y), ...]."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        for y in range(max(0, min(ys)), min(self.h, max(ys) + 1)):
            xs = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if y0 == y1:
                    continue
                if (y0 <= y < y1) or (y1 <= y < y0):
                    xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, int(xs[i]), int(xs[i + 1]) + 1, color)

    def thick_line(self, x0, y0, x1, y1, width, color):
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        r = max(1, width // 2)
        for i in range(steps + 1):
            t = i / steps
            x = int(x0 + (x1 - x0) * t)
            y = int(y0 + (y1 - y0) * t)
            self.circle(x, y, r, color)

    def arc(self, cx, cy, r, a0, a1, width, color):
        """Arc stroke from angle a0 to a1 (radians)."""
        steps = max(8, int(r * abs(a1 - a0)))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            x = int(cx + r * math.cos(a))
            y = int(cy + r * math.sin(a))
            self.circle(x, y, max(1, width // 2), color)

    def heart(self, cx, cy, s, color):
        """A heart centred at (cx, cy), size s (half-width)."""
        # Two lobes + bottom triangle, all smooth at supersample scale.
        self.circle(cx - int(s * 0.45), cy - int(s * 0.25), int(s * 0.55), color)
        self.circle(cx + int(s * 0.45), cy - int(s * 0.25), int(s * 0.55), color)
        self.poly([(cx - int(s * 0.95), cy - int(s * 0.1)),
                   (cx + int(s * 0.95), cy - int(s * 0.1)),
                   (cx, cy + int(s * 1.05))], color)

    def downsample(self):
        """Average S x S blocks into a W/S x H/S canvas (plain RGB bytes)."""
        ow, oh = self.w // S, self.h // S
        out = bytearray(ow * oh * 3)
        rows = self.rows
        for oy in range(oh):
            r0 = rows[oy * S]
            r1 = rows[oy * S + 1]
            base = oy * ow * 3
            for ox in range(ow):
                i = ox * S * 3
                for c in range(3):
                    out[base + ox * 3 + c] = (
                        r0[i + c] + r0[i + 3 + c] + r1[i + c] + r1[i + 3 + c]
                    ) // 4
        return bytes(out), ow, oh


def draw():
    c = Canvas(W * S, H * S)
    sc = S  # scale helper: coordinates below are in 1024-space

    def X(v):
        return v * sc

    def Y(v):
        return v * sc

    # ---- background: soft vertical pastel-pink gradient -------------------
    for y in range(H * S):
        t = y / (H * S - 1)
        col = blend(PINK_BG_TOP, PINK_BG_BOT, t)
        c.rows[y][:] = bytes(col) * (W * S)

    # faint polka dots
    for gy in range(0, H, 128):
        for gx in range(0, W, 128):
            ox = 64 if (gy // 128) % 2 else 0
            c.circle(X(gx + ox), Y(gy + 64), X(13), DOT)
    # faint background hearts
    for (hx, hy, hs) in [(140, 170, 26), (880, 140, 22), (90, 420, 18),
                         (940, 470, 20), (180, 640, 16), (850, 640, 16)]:
        c.heart(X(hx), Y(hy), X(hs), HEART_BG)

    # soft floor shadow under the box
    c.ellipse(X(512), Y(985), X(400), X(26), SHADOW)

    # ---- cardboard box ----------------------------------------------------
    # open top (dark interior) so the kitten reads as "inside the box"
    c.rect(X(110), Y(640), X(914), Y(720), BOX_INNER)
    # flaps swung outward
    c.poly([(X(110), Y(640)), (X(30), Y(560)), (X(170), Y(560)),
            (X(210), Y(640))], KRAFT_LIGHT)
    c.poly([(X(914), Y(640)), (X(994), Y(560)), (X(854), Y(560)),
            (X(814), Y(640))], KRAFT_LIGHT)
    # front face
    c.rect(X(110), Y(700), X(914), Y(1000), KRAFT)
    # cardboard corrugation: faint vertical ribs below the blanket rim.
    # (Drawn before the tape so the tape strip stays clean on top.)
    for cx in (190, 268, 346, 424, 580, 658, 736, 814):
        c.rect(X(cx), Y(748), X(cx + 5), Y(994), CORRUG)
    # subtle side shading on the front face
    c.rect(X(110), Y(700), X(150), Y(1000), KRAFT_DARK)
    c.rect(X(874), Y(700), X(914), Y(1000), blend(KRAFT, WHITE, 0.25))
    # tape strip down the middle
    c.rect(X(482), Y(700), X(542), Y(1000), TAPE)
    # little heart sticker on the box
    c.heart(X(512), Y(880), X(34), HEART)
    c.heart(X(512), Y(876), X(24), (255, 150, 180))

    # ---- pink blanket draped over the box rim -----------------------------
    # wavy top edge: a row of overlapping circles + a band beneath
    c.rect(X(100), Y(692), X(924), Y(742), BLANKET)
    for bx in range(100, 925, 55):
        c.circle(X(bx), Y(692), X(30), BLANKET)
    c.rect(X(100), Y(726), X(924), Y(742), BLANKET_DARK)
    # blanket fold stripes
    for bx in (250, 512, 774):
        c.rect(X(bx - 8), Y(700), X(bx + 8), Y(726), BLANKET_LIGHT)
    # stitched dashed hem along the blanket's lower edge
    for sx in range(124, 905, 28):
        c.circle(X(sx), Y(734), X(3), BLANKET_LIGHT)

    # ---- kitten ------------------------------------------------------------
    # ears (behind head) — a slightly larger dark-grey silhouette first,
    # so each ear reads with a soft outline against the pink background
    c.poly([(X(294), Y(368)), (X(315), Y(186)), (X(460), Y(304))], GREY_DARK)
    c.poly([(X(730), Y(368)), (X(709), Y(186)), (X(564), Y(304))], GREY_DARK)
    c.poly([(X(300), Y(360)), (X(318), Y(196)), (X(452), Y(300))], GREY)
    c.poly([(X(724), Y(360)), (X(706), Y(196)), (X(572), Y(300))], GREY)
    # inner ears
    c.poly([(X(330), Y(330)), (X(336), Y(232)), (X(420), Y(300))], PINK_EAR)
    c.poly([(X(694), Y(330)), (X(688), Y(232)), (X(604), Y(300))], PINK_EAR)

    # head: grey top, big and round
    c.ellipse(X(512), Y(480), X(250), Y(215), GREY)
    # lighter grey cap highlight
    c.ellipse(X(512), Y(430), X(190), Y(130), GREY_LIGHT)
    # white muzzle + chest tuft peeking above the blanket
    c.ellipse(X(512), Y(565), X(150), Y(95), WHITE)
    c.ellipse(X(512), Y(690), X(120), Y(60), WHITE)
    # grey forehead stripes (soft, kitten-like)
    for (sx, sy, ex, ey) in [(470, 300, 460, 350), (512, 292, 512, 348),
                             (554, 300, 564, 350)]:
        c.thick_line(X(sx), Y(sy), X(ex), Y(ey), X(10), GREY_DARK)

    # ---- eyes: big and green, with highlights ------------------------------
    for ex in (420, 604):
        # eye outline + white of eye
        c.ellipse(X(ex), Y(460), X(56), Y(66), GREY_DARK)
        c.ellipse(X(ex), Y(460), X(50), Y(60), WHITE)
        # green iris
        c.ellipse(X(ex), Y(462), X(40), Y(50), GREEN)
        c.ellipse(X(ex), Y(462), X(34), Y(44), GREEN_DARK)
        # black pupil
        c.ellipse(X(ex), Y(462), X(17), Y(28), BLACK)
        # sparkle highlights
        c.circle(X(ex - 16), Y(438), X(12), WHITE)
        c.circle(X(ex + 16), Y(486), X(6), WHITE)

    # blush cheeks
    c.ellipse(X(348), Y(545), X(30), Y(20), BLUSH)
    c.ellipse(X(676), Y(545), X(30), Y(20), BLUSH)

    # tiny pink nose + little mouth
    c.poly([(X(494), Y(548)), (X(530), Y(548)), (X(512), Y(572))], NOSE)
    # glossy highlight dot on the nose
    c.circle(X(505), Y(553), X(4), WHITE)
    c.arc(X(496), Y(576), X(16), 0.15 * math.pi, 0.85 * math.pi, X(6), GREY_DARK)
    c.arc(X(528), Y(576), X(16), 0.15 * math.pi, 0.85 * math.pi, X(6), GREY_DARK)

    # whiskers
    for (wx0, wy0, wx1, wy1) in [
            (392, 540, 268, 505), (392, 560, 262, 560), (392, 580, 272, 615),
            (632, 540, 756, 505), (632, 560, 762, 560), (632, 580, 752, 615)]:
        c.thick_line(X(wx0), Y(wy0), X(wx1), Y(wy1), X(4), WHISKER)

    # pink bow on the right ear
    bx, by = 668, 268
    c.poly([(X(bx), Y(by)), (X(bx - 52), Y(by - 30)), (X(bx - 52), Y(by + 30))], BOW)
    c.poly([(X(bx), Y(by)), (X(bx + 52), Y(by - 30)), (X(bx + 52), Y(by + 30))], BOW)
    c.circle(X(bx), Y(by), X(16), BOW_DARK)
    c.circle(X(bx), Y(by), X(9), (255, 170, 200))

    # paws draped over the blanket rim
    for px in (382, 642):
        c.ellipse(X(px), Y(724), X(72), Y(44), GREY_DARK)
        c.ellipse(X(px), Y(720), X(66), Y(40), WHITE)
        for tx in (-24, 0, 24):
            c.thick_line(X(px + tx), Y(724), X(px + tx), Y(748), X(4), GREY_DARK)

    # tiny floating heart beside the kitten
    c.heart(X(812), Y(268), X(30), HEART)
    c.heart(X(812), Y(264), X(20), (255, 150, 180))
    c.heart(X(196), Y(250), X(18), HEART)

    return c.downsample()


# ---------------------------------------------------------------- PNG encode
def png_bytes(rgb, w, h):
    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        out += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)  # filter: none
        raw += rgb[y * stride:(y + 1) * stride]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def verify(path):
    """Self-check: valid PNG, dimensions and size inside the gate."""
    with open(path, "rb") as f:
        data = f.read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "bad PNG signature"
    w, h = struct.unpack(">II", data[16:24])
    assert (w, h) == (W, H), f"unexpected dimensions {w}x{h}"
    assert len(data) <= 1_048_576, f"over 1 MiB gate: {len(data)} bytes"
    assert len(data) > 20_000, f"suspiciously small file: {len(data)} bytes"
    return w, h, len(data)


def main():
    out = os.environ.get("ENTRY_PNG", "/output/entry.png")
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
    except OSError:
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "entry.png")
    rgb, w, h = draw()
    data = png_bytes(rgb, w, h)
    with open(out, "wb") as f:
        f.write(data)
    vw, vh, size = verify(out)
    print(f"wrote {out}: {vw}x{vh}, {size} bytes "
          f"({'OK' if size <= 1_048_576 else 'OVER GATE'})")
    # Best-effort copy next to this script for the README preview.
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "entry.png")
    if os.path.abspath(out) != os.path.abspath(here):
        try:
            with open(here, "wb") as f:
                f.write(data)
            print(f"preview copy: {here}")
        except OSError as e:
            print(f"preview copy skipped: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
