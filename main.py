#!/usr/bin/env python3
"""Sofa Fluff Denial — a proud golden retriever amid exploded cushion fluff.

Pure Python standard library. Draws a flat editorial-cartoon scene on a
supersampled raster canvas (scanline polygon fills), downscales 2x for
anti-aliasing, and writes a 1024x1024 PNG with a hand-rolled encoder.
"""
import math
import os
import struct
import sys
import zlib

S = 2                 # supersampling factor
W = H = 1024          # final size
CW = CH = W * S       # canvas size


def hexcol(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.px = bytearray(CW * CH * 3)

    def _span(self, y, x0, x1, col):
        if y < 0 or y >= CH:
            return
        x0 = max(0, x0)
        x1 = min(CW - 1, x1)
        if x1 < x0:
            return
        i = (y * CW + x0) * 3
        n = x1 - x0 + 1
        self.px[i:i + n * 3] = bytes(col) * n

    def poly(self, pts, col):
        """Scanline polygon fill. pts in final-image coordinates."""
        p = [(x * S, y * S) for x, y in pts]
        ys = [q[1] for q in p]
        y0 = max(0, int(math.floor(min(ys))))
        y1 = min(CH - 1, int(math.ceil(max(ys))))
        n = len(p)
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            xs = []
            for i in range(n):
                x1, yy1 = p[i]
                x2, yy2 = p[(i + 1) % n]
                if (yy1 <= yc < yy2) or (yy2 <= yc < yy1):
                    xs.append(x1 + (yc - yy1) * (x2 - x1) / (yy2 - yy1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, int(math.ceil(xs[i] - 0.5)),
                           int(math.floor(xs[i + 1] - 0.5)), col)

    def ellipse(self, cx, cy, rx, ry, col, rot=0.0):
        steps = 72
        cr, sr = math.cos(rot), math.sin(rot)
        pts = []
        for i in range(steps):
            a = 2 * math.pi * i / steps
            ex, ey = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.poly(pts, col)

    def circle(self, cx, cy, r, col):
        self.ellipse(cx, cy, r, r, col)

    def rect(self, x, y, w, h, col):
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], col)

    def rrect(self, x, y, w, h, r, col):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                           (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(13):
                a = math.radians(a0 + 90 * i / 12)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.poly(pts, col)

    def line(self, x1, y1, x2, y2, w, col):
        """Thick line segment with round caps."""
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln * w / 2, dx / ln * w / 2
        self.poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                    (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], col)
        self.circle(x1, y1, w / 2, col)
        self.circle(x2, y2, w / 2, col)

    def stroke(self, pts, w, col, closed=False):
        seq = list(pts) + ([pts[0]] if closed else [])
        for i in range(len(seq) - 1):
            self.line(seq[i][0], seq[i][1], seq[i + 1][0], seq[i + 1][1], w, col)

    def bezier(self, p0, p1, p2, p3, w, col, steps=36):
        pts = []
        for i in range(steps + 1):
            t = i / steps
            u = 1 - t
            x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
            y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
            pts.append((x, y))
        self.stroke(pts, w, col)

    def ellipse_outline(self, cx, cy, rx, ry, w, col, rot=0.0,
                        a_start=0.0, a_end=2 * math.pi):
        steps = 72
        cr, sr = math.cos(rot), math.sin(rot)
        pts = []
        for i in range(steps + 1):
            a = a_start + (a_end - a_start) * i / steps
            ex, ey = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.stroke(pts, w, col)

    def vgrad(self, x, y, w, h, top, bottom):
        rows = int(h * S)
        for i in range(rows):
            col = mix(top, bottom, i / max(1, rows - 1))
            self._span(int(y * S) + i, int(x * S), int((x + w) * S) - 1, col)

    def downscale(self):
        """2x2 box downscale to final RGB bytes."""
        src, out = self.px, bytearray(W * H * 3)
        stride = CW * 3
        for y in range(H):
            r0 = (2 * y) * stride
            r1 = r0 + stride
            o = y * W * 3
            for x in range(W):
                i = x * 6
                j = o + x * 3
                out[j] = (src[r0 + i] + src[r0 + i + 3] + src[r1 + i] + src[r1 + i + 3] + 2) >> 2
                out[j + 1] = (src[r0 + i + 1] + src[r0 + i + 4] + src[r1 + i + 1] + src[r1 + i + 4] + 2) >> 2
                out[j + 2] = (src[r0 + i + 2] + src[r0 + i + 5] + src[r1 + i + 2] + src[r1 + i + 5] + 2) >> 2
        return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


# ---------------------------------------------------------------- palette
INK = hexcol("#3d2b1f")        # warm brown outline
WALL_T = hexcol("#f7e3c2")
WALL_B = hexcol("#eecfa4")
FLOOR = hexcol("#b97e52")
FLOOR_D = hexcol("#a06a42")
RUG = hexcol("#c65d4e")
RUG_D = hexcol("#a84a3e")
TEAL = hexcol("#1f7a72")
TEAL_L = hexcol("#2b9184")
TEAL_D = hexcol("#175e58")
CORAL = hexcol("#e2704d")
CORAL_D = hexcol("#c25436")
MUSTARD = hexcol("#e9b44c")
MUSTARD_D = hexcol("#cf9834")
GOLD = hexcol("#e8a94e")       # retriever coat
GOLD_L = hexcol("#f4c06a")
GOLD_D = hexcol("#c9822e")
CREAM = hexcol("#fdf0d5")
FLUFF = hexcol("#ffffff")
FLUFF_SH = hexcol("#d9e4ea")
FLUFF_LN = hexcol("#c9dae4")
PINK = hexcol("#f2a18e")
RED = hexcol("#c73e3a")


def oellipse(c, cx, cy, rx, ry, col, rot=0.0, ow=6):
    """Ellipse with a bold cartoon outline."""
    c.ellipse(cx, cy, rx + ow / 2, ry + ow / 2, INK, rot)
    c.ellipse(cx, cy, rx, ry, col, rot)


def orrect(c, x, y, w, h, r, col, ow=6):
    c.rrect(x - ow / 2, y - ow / 2, w + ow, h + ow, r + ow / 2, INK)
    c.rrect(x, y, w, h, r, col)


def fluff(c, cx, cy, scale=1.0, seed=0):
    """A cloud of cushion stuffing: shaded base puffs, white tops, curls."""
    puffs = [(-46, 10, 34), (-18, -12, 42), (16, -16, 46), (48, 6, 36),
             (0, 14, 44), (-34, 22, 30), (36, 24, 30)]
    for dx, dy, r in puffs:
        c.circle(cx + dx * scale, cy + (dy + 9) * scale, r * scale, FLUFF_SH)
    for dx, dy, r in puffs:
        c.circle(cx + dx * scale, cy + dy * scale, r * scale, FLUFF)
    # little curl strokes so it reads as stuffing, not snow
    for dx, dy, r in ((-18, -4, 12), (24, 8, 13)):
        c.ellipse_outline(cx + dx * scale, cy + dy * scale, r * scale,
                          r * 0.72 * scale, max(2.5, 4 * scale), FLUFF_LN,
                          a_start=math.radians(200 + seed * 40),
                          a_end=math.radians(480 + seed * 40))


def rot_rect_pts(cx, cy, w, h, rot):
    cr, sr = math.cos(rot), math.sin(rot)
    pts = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        pts.append((cx + dx * cr - dy * sr, cy + dx * sr + dy * cr))
    return pts


def room(c):
    c.vgrad(0, 0, W, 745, WALL_T, WALL_B)
    # faint wallpaper dots
    for row, y in enumerate(range(46, 720, 74)):
        for x in range(40 + (row % 2) * 37, 1024, 74):
            c.circle(x, y, 4, hexcol("#ecd2a8"))
    # floor + planks
    c.rect(0, 745, W, H - 745, FLOOR)
    for i, y in enumerate(range(745, 1024, 46)):
        c.line(0, y, W, y, 4, FLOOR_D)
        for x in range((i * 173) % 340, 1024, 340):
            c.line(x, y, x, y + 46, 4, FLOOR_D)
    c.rect(0, 728, W, 20, hexcol("#d9b47e"))          # skirting board
    c.line(0, 728, W, 728, 4, hexcol("#c49e63"))

    # tilted picture frame, knocked crooked by the "accident"
    pts = rot_rect_pts(168, 168, 196, 152, -0.13)
    c.poly(pts, INK)
    c.poly(rot_rect_pts(168, 168, 178, 134, -0.13), hexcol("#a8d3d8"))
    c.circle(128, 138, 24, MUSTARD)                    # painted sun
    c.poly([(92, 228), (168, 168), (228, 218), (248, 232), (88, 232)],
           hexcol("#5d9c6e"))                          # painted hills
    c.stroke(pts, 7, hexcol("#8a5a33"), closed=True)
    # small crooked frame on the right: a painted bone
    pts2 = rot_rect_pts(858, 158, 150, 150, 0.17)
    c.poly(pts2, hexcol("#f3e2c7"))
    c.stroke(pts2, 8, hexcol("#8a5a33"), closed=True)
    c.line(818, 192, 898, 124, 26, hexcol("#d8c8a8"))
    for bx, by in ((806, 182), (830, 204), (886, 112), (910, 134)):
        c.circle(bx, by, 17, hexcol("#d8c8a8"))

    # rug with ring pattern
    c.ellipse(512, 912, 448, 108, INK)
    c.ellipse(512, 908, 444, 104, RUG)
    c.ellipse(512, 908, 372, 80, RUG_D)
    c.ellipse(512, 908, 300, 58, RUG)
    for x in range(150, 900, 62):
        c.poly([(x, 952), (x + 16, 968), (x, 984), (x - 16, 968)], MUSTARD)


def sofa(c):
    c.ellipse(512, 762, 430, 34, hexcol("#9c6538"))    # floor shadow
    # legs
    for x in (168, 830):
        c.poly([(x, 690), (x + 26, 690), (x + 20, 752), (x + 4, 752)], INK)
    # backrest
    orrect(c, 118, 308, 788, 330, 58, TEAL)
    orrect(c, 148, 336, 330, 262, 42, TEAL_L, ow=5)    # left back cushion
    orrect(c, 546, 336, 330, 262, 42, TEAL_L, ow=5)    # right back cushion
    for cx in (313, 711):                              # cushion buttons
        for dx, dy in ((-80, -55), (80, -55), (-80, 55), (80, 55), (0, 0)):
            c.circle(cx + dx, 467 + dy, 7, TEAL_D)
    # seat base + seat cushions
    orrect(c, 118, 578, 788, 132, 40, TEAL_D)
    orrect(c, 168, 566, 322, 74, 30, TEAL_L, ow=5)
    orrect(c, 534, 566, 322, 74, 30, TEAL_L, ow=5)
    # arms
    orrect(c, 74, 448, 132, 262, 52, TEAL)
    orrect(c, 818, 448, 132, 262, 52, TEAL)
    c.ellipse(140, 486, 44, 30, TEAL_L)
    c.ellipse(884, 486, 44, 30, TEAL_L)

    # intact mustard pillow, left
    pts = rot_rect_pts(262, 492, 168, 168, -0.16)
    c.poly([(x, y + 6) for x, y in pts], INK)
    c.poly(pts, MUSTARD)
    c.stroke(pts, 6, INK, closed=True)
    c.circle(262, 492, 11, MUSTARD_D)
    c.stroke(rot_rect_pts(262, 492, 128, 128, -0.16), 4, MUSTARD_D, closed=True)

    # THE exploded coral cushion, right: ripped hole, stuffing bursting out.
    # Shifted right/up so the tear stays visible beside the dog's ear.
    pts = rot_rect_pts(786, 462, 188, 188, 0.14)
    c.poly([(x, y + 6) for x, y in pts], INK)
    c.poly(pts, CORAL)
    c.stroke(pts, 6, INK, closed=True)
    hole = [(786, 386), (824, 414), (866, 406), (848, 452), (882, 482),
            (838, 502), (848, 540), (800, 518), (766, 548), (758, 500),
            (714, 496), (744, 460), (708, 428), (750, 424), (758, 388)]
    c.poly(hole, hexcol("#5e2c1c"))                    # dark torn interior
    fluff(c, 796, 462, 1.12, seed=1)                   # stuffing erupting
    fluff(c, 848, 402, 0.6, seed=2)
    fluff(c, 736, 524, 0.55, seed=3)
    # fabric flaps peeling back from the tear
    c.poly([(758, 388), (714, 356), (744, 424)], CORAL_D)
    c.poly([(866, 406), (914, 378), (848, 452)], CORAL_D)
    c.poly([(848, 540), (896, 562), (800, 518)], CORAL_D)
    c.stroke([(758, 388), (714, 356), (744, 424)], 5, INK)
    c.stroke([(866, 406), (914, 378), (848, 452)], 5, INK)


def dog(c):
    # tail curled out to the right, cream tip, thumping happily
    c.bezier((668, 838), (806, 852), (858, 768), (812, 700), 58, INK)
    c.bezier((668, 838), (806, 852), (858, 768), (812, 700), 46, GOLD)
    c.bezier((812, 700), (798, 668), (766, 656), (742, 670), 38, INK)
    c.bezier((812, 700), (798, 668), (766, 656), (742, 670), 27, GOLD_L)
    for t in (0.25, 0.5, 0.75):                        # tail fur strokes
        x = 668 + 150 * t
        c.bezier((x, 828 - 60 * t), (x + 26, 806 - 60 * t),
                 (x + 30, 782 - 60 * t), (x + 12, 764 - 60 * t), 5, GOLD_D)

    # haunches (sitting) + hind paws splayed
    oellipse(c, 332, 822, 108, 96, GOLD, rot=0.35)
    oellipse(c, 668, 822, 108, 96, GOLD, rot=-0.35)
    oellipse(c, 272, 916, 74, 36, GOLD_L, rot=0.12)    # hind paw L
    oellipse(c, 728, 916, 74, 36, GOLD_L, rot=-0.12)   # hind paw R
    for px, sgn in ((272, 1), (728, -1)):              # toe lines
        for d in (-34, 0, 34):
            c.line(px + d, 896, px + d + 4 * sgn, 922, 5, GOLD_D)

    # torso: chest out, very proud of himself
    oellipse(c, 500, 706, 208, 224, GOLD)
    c.ellipse(500, 722, 128, 176, CREAM)               # cream chest
    c.ellipse(500, 660, 96, 104, hexcol("#fff7e2"))    # chest highlight
    # one soft chest fur tuft under the collar
    c.stroke([(458, 646), (480, 670), (500, 650), (520, 670), (542, 646)],
             5, hexcol("#ecd9ae"))
    # side shading crescents
    c.ellipse_outline(500, 706, 196, 212, 16, GOLD_D,
                      a_start=math.radians(18), a_end=math.radians(96))
    c.ellipse_outline(500, 706, 196, 212, 16, GOLD_D,
                      a_start=math.radians(84), a_end=math.radians(162))

    # LEFT front leg raised in an innocent shrug: "who, me?"
    # Paw held clear of the ear so the gesture reads at a glance.
    c.bezier((392, 648), (300, 604), (238, 532), (222, 452), 76, INK)
    c.bezier((392, 648), (300, 604), (238, 532), (222, 452), 62, GOLD)
    oellipse(c, 216, 416, 54, 62, GOLD_L, rot=-0.25)   # raised paw, pad out
    c.ellipse(216, 430, 27, 31, PINK)                  # main pad
    for dx, dy in ((-32, -36), (0, -46), (32, -36)):   # toe beans
        c.ellipse(216 + dx, 416 + dy, 12, 15, PINK)
    fluff(c, 176, 508, 0.42, seed=4)                   # fluff stuck to wrist

    # RIGHT front leg planted possessively on the torn cushion remnant
    c.bezier((606, 652), (652, 732), (676, 796), (688, 848), 78, INK)
    c.bezier((606, 652), (652, 732), (676, 796), (688, 848), 64, GOLD)

    # collar + tag (head drawn over the top of it)
    c.bezier((386, 540), (452, 584), (548, 584), (614, 540), 40, INK)
    c.bezier((386, 540), (452, 584), (548, 584), (614, 540), 29, RED)
    oellipse(c, 500, 586, 24, 24, MUSTARD, ow=5)
    c.poly([(500, 572), (506, 582), (517, 583), (508, 590), (511, 601),
            (500, 595), (489, 601), (492, 590), (483, 583), (494, 582)],
           MUSTARD_D)                                  # star on the tag


def head(c):
    # floppy ears behind the skull
    oellipse(c, 332, 408, 64, 142, GOLD_D, rot=0.30)
    oellipse(c, 668, 408, 64, 142, GOLD_D, rot=-0.30)
    c.ellipse(340, 424, 36, 104, hexcol("#b06f24"), rot=0.30)
    c.ellipse(660, 424, 36, 104, hexcol("#b06f24"), rot=-0.30)
    for sgn, ex in ((1, 330), (-1, 670)):              # ear fur strokes
        for i in range(3):
            c.bezier((ex + sgn * i * 16, 330 + i * 8),
                     (ex - sgn * 22, 410), (ex - sgn * 14, 478),
                     (ex + sgn * 10, 524), 5, hexcol("#a5661f"))

    # skull: big, round, readable at thumbnail size
    oellipse(c, 500, 372, 188, 172, GOLD)
    c.ellipse(500, 322, 150, 112, GOLD_L)              # forehead light
    c.ellipse(372, 452, 62, 74, GOLD_L, rot=0.3)       # cheek fluff L
    c.ellipse(628, 452, 62, 74, GOLD_L, rot=-0.3)      # cheek fluff R
    # cheek fur spikes
    for sgn in (1, -1):
        base = 500 + sgn * 168
        for i, yy in enumerate((420, 466, 508)):
            c.poly([(base, yy - 22), (base + sgn * 40, yy + 6),
                    (base - sgn * 6, yy + 30)], GOLD)

    # muzzle
    oellipse(c, 500, 462, 108, 76, CREAM, ow=5)
    c.ellipse(500, 436, 74, 44, hexcol("#fff7e2"))
    # nose
    oellipse(c, 500, 428, 44, 30, hexcol("#33302e"), ow=4)
    c.ellipse(484, 418, 15, 9, hexcol("#7a7672"), rot=-0.4)
    c.line(500, 456, 500, 478, 6, INK)
    # the smug, innocent, absolutely-not-guilty smile (asymmetric)
    c.bezier((438, 474), (478, 508), (548, 506), (578, 462), 8, INK)
    c.bezier((578, 462), (588, 448), (588, 436), (580, 428), 7, INK)
    c.ellipse(424, 492, 26, 15, PINK)                  # blush
    c.ellipse(584, 492, 26, 15, PINK)

    # eyes: half-lidded, smug, looking pointedly AWAY (side-eye denial)
    for ex, brow_lift in ((420, 0), (580, -14)):
        oellipse(c, ex, 348, 36, 42, FLUFF, ow=5)
        c.circle(ex - 19, 356, 16, hexcol("#2b2119"))  # pupil shoved left
        c.circle(ex - 25, 348, 6, FLUFF)               # catchlight
        c.circle(ex - 11, 366, 3.5, FLUFF)
        # heavy upper eyelid = unbothered smugness
        c.poly([(ex - 38, 336), (ex - 24, 308), (ex + 24, 308),
                (ex + 38, 336), (ex + 20, 326), (ex - 20, 326)], GOLD)
        c.bezier((ex - 37, 334), (ex - 12, 322), (ex + 16, 322),
                 (ex + 37, 334), 7, INK)
        # one brow raised higher than the other: "…and?"
        c.bezier((ex - 40, 292 + brow_lift), (ex - 14, 272 + brow_lift),
                 (ex + 22, 272 + brow_lift), (ex + 42, 290 + brow_lift),
                 10, GOLD_D)

    # fluff wig perched on his head like a powdered judge's wig
    fluff(c, 448, 196, 1.05, seed=5)
    fluff(c, 556, 188, 0.9, seed=6)
    fluff(c, 500, 160, 0.8, seed=7)
    # one incriminating puff balanced on the nose
    fluff(c, 540, 402, 0.34, seed=8)
    # and a tuft stuck to the right cheek
    fluff(c, 648, 512, 0.4, seed=9)


def foreground(c):
    # torn cushion remnant on the floor, under his possessive paw
    pts = [(598, 830), (664, 794), (752, 806), (812, 850), (796, 924),
           (704, 952), (618, 934), (584, 878)]
    c.poly([(x, y + 7) for x, y in pts], INK)
    c.poly(pts, CORAL)
    c.stroke(pts, 6, INK, closed=True)
    c.poly([(668, 806), (700, 770), (724, 822)], CORAL_D)   # peeled flap
    c.stroke([(668, 806), (700, 770), (724, 822)], 5, INK)
    fluff(c, 742, 884, 0.72, seed=10)
    fluff(c, 640, 902, 0.55, seed=11)
    # the paw itself, planted right on the evidence
    oellipse(c, 688, 852, 58, 44, GOLD_L, rot=-0.15)
    for d in (-32, 0, 32):
        c.line(688 + d, 858, 692 + d, 888, 5, GOLD_D)
    fluff(c, 640, 830, 0.36, seed=12)                  # fluff between toes

    # fluff drifts across the floor (the crime scene)
    fluff(c, 150, 852, 1.25, seed=13)
    fluff(c, 300, 936, 1.05, seed=14)
    fluff(c, 884, 806, 1.1, seed=15)
    fluff(c, 918, 944, 1.3, seed=16)
    fluff(c, 96, 968, 1.15, seed=17)
    fluff(c, 512, 972, 0.9, seed=18)
    fluff(c, 196, 668, 0.7, seed=19)                   # drift on the sofa arm
    fluff(c, 838, 640, 0.66, seed=20)                  # drift on the seat

    # paw prints pressed into the big left drift
    for px, py, rot in ((128, 838, 0.4), (196, 884, -0.3), (262, 846, 0.2)):
        c.ellipse(px, py, 17, 13, FLUFF_SH, rot=rot)
        for dx, dy in ((-20, -14), (-7, -20), (7, -20), (20, -14)):
            c.ellipse(px + dx, py + dy, 6, 8, FLUFF_SH, rot=rot)

    # floating puffs still settling, with little drift swooshes beside them
    for px, py, sc, sd in ((196, 300, 0.55, 21), (812, 268, 0.62, 22),
                           (892, 392, 0.45, 23), (116, 470, 0.42, 24),
                           (716, 128, 0.5, 25), (300, 116, 0.44, 26)):
        c.bezier((px - 78 * sc, py + 26 * sc), (px - 46 * sc, py + 40 * sc),
                 (px - 20 * sc, py + 40 * sc), (px + 4 * sc, py + 30 * sc),
                 5, hexcol("#c9a877"))
        fluff(c, px, py, sc, seed=sd)
    # stray single wisps
    for px, py in ((380, 96), (640, 84), (948, 540), (64, 600), (452, 612)):
        fluff(c, px, py, 0.26, seed=px % 7)


def draw():
    c = Canvas()
    room(c)
    sofa(c)
    # drifts behind the dog, spilling off the sofa seat
    fluff(c, 250, 742, 0.95, seed=27)
    fluff(c, 782, 736, 0.9, seed=28)
    dog(c)
    head(c)
    foreground(c)
    return c.downscale()


def main(argv):
    if len(argv) > 1:
        out = argv[1]
    elif os.path.isdir("/output"):
        out = "/output/entry.png"
    else:
        out = "entry.png"
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    size = write_png(out, draw())
    print(f"wrote {out} ({W}x{H}, {size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
