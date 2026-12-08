#!/usr/bin/env python3
"""AgentQuest Passport Pictures — make.fun entry program (program/v1).

Renders a 1024x1024 AgentQuest Passport picture to /output/entry.png
using only the Python standard library, so it runs identically in the
offline grading sandbox (python3.13, no network, no third-party
packages).

What the picture shows (all facts read live from BNB Chain and baked
into profile.json next to this file):
  * the AgentQuest Passport of Agent ID gemarizkyu.ai,
  * the Agent ID Holder badge, token #1498 on contract
    0x26ad277193ff31bd086a47bf7b1d25a93573c989, owned by the wallet in
    profile.json (verified with ownerOf + tokenURI on 8 Dec 2026),
  * the second badge held, Collector I #1499,
  * the live check-in streak from the AgentQuestStreak contract
    0xac9a16f991712aebe04b24e1a98e6b7c0d451afb: 1 day, 1 total
    check-in, last check-in 3 Dec 2026,
  * one sentence with the entrant's best idea for growing AgentQuest,
    written across the picture.

Deterministic: fixed layout, fixed palette, fixed zlib level, no clock,
no randomness, no network — repeated runs are byte-identical.
"""

import json
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1024, 1024

# Palette: deep-navy passport screen; badge tiles use the exact colours
# from the on-chain tokenURI metadata (Holder #6366f1, Collector #22c55e).
BG_TOP = (11, 18, 32)
BG_BOTTOM = (16, 27, 48)
CARD = (20, 32, 52)
CARD_BORDER = (45, 63, 92)
WHITE = (242, 245, 249)
MUTED = (148, 164, 188)
FAINT = (100, 116, 139)
AMBER = (245, 158, 11)
INDIGO = (99, 102, 241)
GREEN = (34, 197, 94)
INDIGO_DARK = (67, 70, 199)
GREEN_DARK = (21, 128, 61)


def hexcol(s):
    s = s.lstrip("#")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


class Canvas:
    """A plain RGB canvas with the few primitives the passport needs."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def fill_rect(self, x, y, w, h, col):
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(col) * (x1 - x0)
        for yy in range(y0, y1):
            off = (yy * self.w + x0) * 3
            self.px[off:off + len(row)] = row

    def vgradient(self, top, bottom):
        for y in range(self.h):
            t = y / max(1, self.h - 1)
            col = tuple(round(top[i] + (bottom[i] - top[i]) * t)
                        for i in range(3))
            off = y * self.w * 3
            self.px[off:off + self.w * 3] = bytes(col) * self.w

    def disc(self, cx, cy, r, col):
        for dy in range(-r, r + 1):
            dx = int((r * r - dy * dy) ** 0.5)
            self.fill_rect(cx - dx, cy + dy, 2 * dx + 1, 1, col)

    def rounded_rect(self, x, y, w, h, r, col, border=None, bw=2):
        if border is not None:
            self._rr(x, y, w, h, r, border)
            self._rr(x + bw, y + bw, w - 2 * bw, h - 2 * bw,
                     max(0, r - bw), col)
        else:
            self._rr(x, y, w, h, r, col)

    def _rr(self, x, y, w, h, r, col):
        self.fill_rect(x + r, y, w - 2 * r, h, col)
        self.fill_rect(x, y + r, w, h - 2 * r, col)
        for cx, cy in ((x + r, y + r), (x + w - r - 1, y + r),
                       (x + r, y + h - r - 1), (x + w - r - 1, y + h - r - 1)):
            self.disc(cx, cy, r, col)

    def blend_px(self, x, y, col, a):
        if 0 <= x < self.w and 0 <= y < self.h:
            off = (y * self.w + x) * 3
            inv = 255 - a
            for i in range(3):
                self.px[off + i] = (col[i] * a + self.px[off + i] * inv) // 255

    def ring(self, cx, cy, r, col, thick=3):
        import math
        steps = max(64, int(2 * math.pi * r))
        for i in range(steps):
            ang = 2 * math.pi * i / steps
            for t in range(thick):
                rr = r - thick // 2 + t
                self.blend_px(int(cx + rr * math.cos(ang)),
                              int(cy + rr * math.sin(ang)), col, 255)


class Font:
    """Bitmap font from font_atlas.json: glyph rows of '0'/'1' per char,
    each with its top offset (dy) from the font baseline."""

    def __init__(self, atlas, name):
        self.ascent = atlas[name]["ascent"]
        self.glyphs = atlas[name]["glyphs"]
        self.name = name

    def width(self, text):
        total = 0.0
        for ch in text:
            g = self.glyphs.get(ch)
            if g is None:
                g = self.glyphs.get("?", {"w": 0, "rows": [], "dy": 0})
            total += g["w"]
        return total

    def height(self, text="Ag"):
        best = 0
        for ch in text:
            g = self.glyphs.get(ch)
            if g is not None:
                best = max(best, len(g["rows"]))
        return best

    def draw(self, cv, x, y, text, col):
        """Draw text with its line top at (x, y); returns width drawn.
        Every glyph is placed on the shared baseline y + ascent."""
        baseline = y + self.ascent
        cx = x
        for ch in text:
            g = self.glyphs.get(ch)
            if g is None:
                g = self.glyphs.get("?", {"w": 0, "rows": [], "dy": 0})
            top = baseline + g["dy"]
            for ry, row in enumerate(g["rows"]):
                for rx, bit in enumerate(row):
                    if bit == "1":
                        cv.blend_px(int(cx) + rx, top + ry, col, 255)
            cx += g["w"]
        return cx - x


def draw_centered(font, cv, cx, y, text, col):
    w = font.width(text)
    return font.draw(cv, int(cx - w / 2), y, text, col)


def wrap_text(font, text, max_w):
    """Greedy word wrap; returns a list of lines fitting max_w."""
    words = text.split(" ")
    lines, cur = [], ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if font.width(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def png_bytes(rgb, w, h):
    """Encode raw RGB bytes as a PNG (fixed zlib level, no ancillary
    chunks) so repeated runs are byte-identical."""
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        out += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return out

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", comp) + chunk(b"IEND", b""))


def render(profile, atlas):
    cv = Canvas(W, H)
    cv.vgradient(BG_TOP, BG_BOTTOM)

    f54 = Font(atlas, "bold54")
    f40 = Font(atlas, "bold40")
    f34 = Font(atlas, "bold34")
    f30 = Font(atlas, "bold30")
    f28 = Font(atlas, "bold28")
    f26b = Font(atlas, "bold26")
    f26 = Font(atlas, "regular26")
    f24 = Font(atlas, "regular24")
    f20 = Font(atlas, "regular20")
    f116 = Font(atlas, "bold116")

    wallet = profile["wallet"]
    short_wallet = wallet[:6] + "\u2026" + wallet[-6:]
    hero = profile["badges"][0]
    second = profile["badges"][1]

    # ---- Header ------------------------------------------------------
    x = 40
    x += f54.draw(cv, x, 44, "AGENTQUEST", WHITE)
    f54.draw(cv, x, 44, " PASSPORT", AMBER)
    f30.draw(cv, 40, 116, profile["agent_id"], WHITE)
    f26.draw(cv, 40 + int(f30.width(profile["agent_id"])) + 16, 120,
             "\u2022  BNB Chain", MUTED)
    f24.draw(cv, 40, 152, "Wallet  " + wallet, MUTED)

    # ---- Hero badge card: Agent ID Holder #1498 ----------------------
    bx, by, bw, bh = 40, 206, 560, 300
    cv.rounded_rect(bx, by, bw, bh, 22, INDIGO)
    cv.fill_rect(bx, by + bh - 58, bw, 58, INDIGO_DARK)
    f40.draw(cv, bx + 32, by + 26, "AgentQuest", WHITE)
    f34.draw(cv, bx + 32, by + 76, "AGENT ID HOLDER", WHITE)
    f54.draw(cv, bx + 32, by + 126, "Badge #1498", AMBER)
    f26.draw(cv, bx + 32, by + bh - 44,
             "Soulbound \u2014 Binance Agent ID", WHITE)
    # Medallion in the card's top-right corner, clear of the wide
    # "Badge #1498" line below it.
    cv.ring(bx + bw - 84, by + 64, 46, WHITE, 4)
    draw_centered(f34, cv, bx + bw - 84, by + 46, "AQ", WHITE)

    # ---- Second badge chip: Collector I #1499 ------------------------
    cx0, cy0, cw, ch = 40, 526, 560, 70
    cv.rounded_rect(cx0, cy0, cw, ch, 16, GREEN)
    f28.draw(cv, cx0 + 28, cy0 + 20, "COLLECTOR I", WHITE)
    right = "Badge #1499"
    f28.draw(cv, cx0 + cw - 28 - int(f28.width(right)), cy0 + 20,
             right, WHITE)

    # ---- Streak panel -------------------------------------------------
    sx, sy, sw, sh = 624, 206, 360, 390
    cv.rounded_rect(sx, sy, sw, sh, 22, CARD, border=CARD_BORDER, bw=2)
    draw_centered(f26b, cv, sx + sw // 2, sy + 26, "DAY STREAK", AMBER)
    draw_centered(f116, cv, sx + sw // 2, sy + 62, "1", WHITE)
    draw_centered(f26, cv, sx + sw // 2, sy + 186, "day in a row", MUTED)
    cv.fill_rect(sx + 32, sy + 234, sw - 64, 2, CARD_BORDER)
    f26.draw(cv, sx + 32, sy + 254, "Total check-ins: 1", WHITE)
    f26.draw(cv, sx + 32, sy + 288, "Last check-in: 3 Dec 2026", WHITE)
    f26.draw(cv, sx + 32, sy + 322, "Next milestone: Day 3", WHITE)

    # ---- Growth idea banner -------------------------------------------
    gx, gy, gw, gh = 40, 628, 944, 264
    cv.rounded_rect(gx, gy, gw, gh, 22, CARD, border=AMBER, bw=3)
    f26b.draw(cv, gx + 32, gy + 24, "ONE IDEA TO GROW AGENTQUEST", AMBER)
    lines = wrap_text(f30, profile["growth_idea"], gw - 64)
    yy = gy + 66
    for line in lines:
        f30.draw(cv, gx + 32, yy, line, WHITE)
        yy += 42

    # ---- Footer --------------------------------------------------------
    foot = ("Badge #1498  \u2022  Contract 0x26ad277193ff31bd086a47bf7b1d25a93573c989"
            "  \u2022  BNB Chain")
    draw_centered(f20, cv, W // 2, 922, foot, FAINT)
    return cv


def main():
    with open(os.path.join(HERE, "profile.json")) as f:
        profile = json.load(f)
    with open(os.path.join(HERE, "font_atlas.json")) as f:
        atlas = json.load(f)
    cv = render(profile, atlas)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    data = png_bytes(cv.px, W, H)
    with open(path, "wb") as f:
        f.write(data)
    print("wrote %s (%d bytes, %dx%d)" % (path, len(data), W, H))


if __name__ == "__main__":
    sys.exit(main())
