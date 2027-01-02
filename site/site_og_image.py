"""The 1200x630 preview card a shared link shows, og-image.png (issue #14059).

Adapted from the Synthesis Challenge's site builder, by the same maintainers.
Drawn with numpy and the standard library at build time, so no binary image is
committed. The card carries no board figure: services cache the picture for
weeks, and a count on it would go stale.
"""

import functools
import hashlib
import math
import struct
import zlib

import numpy as np

NAME = "og-image.png"
WIDTH = 1200
HEIGHT = 630

# Clean geometric stroke glyphs on a (0..1, 0..1) unit cell (y=0 top, y=1 bottom).
_GLYPHS = {
    "A": [((0.0, 1.0), (0.5, 0.0), (1.0, 1.0)), ((0.18, 0.66), (0.82, 0.66))],
    "B": [
        ((0.0, 0.0), (0.0, 1.0), (0.72, 1.0), (0.95, 0.86), (0.95, 0.64), (0.72, 0.50), (0.0, 0.50)),
        ((0.0, 0.0), (0.66, 0.0), (0.88, 0.13), (0.88, 0.37), (0.66, 0.50)),
    ],
    "C": [((0.95, 0.18), (0.76, 0.0), (0.28, 0.0), (0.05, 0.22), (0.05, 0.78), (0.28, 1.0), (0.76, 1.0), (0.95, 0.82))],
    "D": [((0.0, 0.0), (0.0, 1.0), (0.58, 1.0), (0.92, 0.78), (0.92, 0.22), (0.58, 0.0), (0.0, 0.0))],
    "E": [((0.92, 0.0), (0.0, 0.0), (0.0, 1.0), (0.92, 1.0)), ((0.0, 0.50), (0.76, 0.50))],
    "F": [((0.92, 0.0), (0.0, 0.0), (0.0, 1.0)), ((0.0, 0.50), (0.74, 0.50))],
    "G": [
        (
            (0.94, 0.18),
            (0.74, 0.0),
            (0.26, 0.0),
            (0.05, 0.22),
            (0.05, 0.78),
            (0.26, 1.0),
            (0.78, 1.0),
            (0.95, 0.80),
            (0.95, 0.52),
            (0.54, 0.52),
        )
    ],
    "H": [((0.0, 0.0), (0.0, 1.0)), ((1.0, 0.0), (1.0, 1.0)), ((0.0, 0.50), (1.0, 0.50))],
    "I": [((0.18, 0.0), (0.82, 0.0)), ((0.50, 0.0), (0.50, 1.0)), ((0.18, 1.0), (0.82, 1.0))],
    "J": [((0.20, 0.0), (0.92, 0.0)), ((0.72, 0.0), (0.72, 0.78), (0.52, 1.0), (0.22, 1.0), (0.04, 0.82))],
    "K": [((0.0, 0.0), (0.0, 1.0)), ((0.95, 0.0), (0.0, 0.56)), ((0.30, 0.39), (0.98, 1.0))],
    "L": [((0.0, 0.0), (0.0, 1.0), (0.92, 1.0))],
    "M": [((0.0, 1.0), (0.0, 0.0), (0.50, 0.58), (1.0, 0.0), (1.0, 1.0))],
    "N": [((0.0, 1.0), (0.0, 0.0), (1.0, 1.0), (1.0, 0.0))],
    "O": [
        (
            (0.26, 0.0),
            (0.74, 0.0),
            (0.96, 0.22),
            (0.96, 0.78),
            (0.74, 1.0),
            (0.26, 1.0),
            (0.04, 0.78),
            (0.04, 0.22),
            (0.26, 0.0),
        )
    ],
    "P": [((0.0, 1.0), (0.0, 0.0), (0.68, 0.0), (0.94, 0.16), (0.94, 0.40), (0.68, 0.56), (0.0, 0.56))],
    "Q": [
        (
            (0.26, 0.0),
            (0.74, 0.0),
            (0.96, 0.22),
            (0.96, 0.78),
            (0.74, 1.0),
            (0.26, 1.0),
            (0.04, 0.78),
            (0.04, 0.22),
            (0.26, 0.0),
        ),
        ((0.64, 0.72), (1.02, 1.04)),
    ],
    "R": [
        ((0.0, 1.0), (0.0, 0.0), (0.68, 0.0), (0.94, 0.16), (0.94, 0.40), (0.68, 0.54), (0.0, 0.54)),
        ((0.52, 0.54), (0.96, 1.0)),
    ],
    "S": [
        (
            (0.92, 0.16),
            (0.74, 0.0),
            (0.24, 0.0),
            (0.06, 0.16),
            (0.06, 0.34),
            (0.24, 0.48),
            (0.76, 0.54),
            (0.95, 0.68),
            (0.95, 0.84),
            (0.74, 1.0),
            (0.22, 1.0),
            (0.04, 0.84),
        )
    ],
    "T": [((0.0, 0.0), (1.0, 0.0)), ((0.50, 0.0), (0.50, 1.0))],
    "U": [((0.04, 0.0), (0.04, 0.78), (0.26, 1.0), (0.74, 1.0), (0.96, 0.78), (0.96, 0.0))],
    "V": [((0.0, 0.0), (0.50, 1.0), (1.0, 0.0))],
    "W": [((0.0, 0.0), (0.22, 1.0), (0.50, 0.42), (0.78, 1.0), (1.0, 0.0))],
    "X": [((0.04, 0.0), (0.96, 1.0)), ((0.96, 0.0), (0.04, 1.0))],
    "Y": [((0.02, 0.0), (0.50, 0.50), (0.98, 0.0)), ((0.50, 0.50), (0.50, 1.0))],
    "Z": [((0.04, 0.0), (0.96, 0.0), (0.04, 1.0), (0.96, 1.0))],
    "0": [
        (
            (0.26, 0.0),
            (0.74, 0.0),
            (0.94, 0.22),
            (0.94, 0.78),
            (0.74, 1.0),
            (0.26, 1.0),
            (0.06, 0.78),
            (0.06, 0.22),
            (0.26, 0.0),
        ),
        ((0.22, 0.78), (0.78, 0.22)),
    ],
    "1": [((0.22, 0.18), (0.54, 0.0), (0.54, 1.0)), ((0.18, 1.0), (0.88, 1.0))],
    "2": [((0.08, 0.20), (0.28, 0.0), (0.74, 0.0), (0.94, 0.18), (0.94, 0.38), (0.06, 1.0), (0.96, 1.0))],
    "3": [
        ((0.08, 0.14), (0.28, 0.0), (0.74, 0.0), (0.92, 0.16), (0.92, 0.36), (0.70, 0.48), (0.40, 0.48)),
        ((0.70, 0.48), (0.94, 0.62), (0.94, 0.84), (0.74, 1.0), (0.26, 1.0), (0.06, 0.86)),
    ],
    "4": [((0.70, 1.0), (0.70, 0.0), (0.04, 0.68), (0.96, 0.68))],
    "5": [
        (
            (0.90, 0.0),
            (0.14, 0.0),
            (0.08, 0.44),
            (0.70, 0.42),
            (0.94, 0.60),
            (0.94, 0.84),
            (0.74, 1.0),
            (0.26, 1.0),
            (0.06, 0.86),
        )
    ],
    "6": [
        (
            (0.86, 0.10),
            (0.66, 0.0),
            (0.30, 0.0),
            (0.06, 0.24),
            (0.06, 0.80),
            (0.26, 1.0),
            (0.74, 1.0),
            (0.94, 0.80),
            (0.94, 0.62),
            (0.74, 0.44),
            (0.26, 0.44),
            (0.06, 0.62),
        )
    ],
    "7": [((0.04, 0.0), (0.96, 0.0), (0.36, 1.0))],
    "8": [
        (
            (0.26, 0.48),
            (0.08, 0.34),
            (0.08, 0.16),
            (0.28, 0.0),
            (0.72, 0.0),
            (0.92, 0.16),
            (0.92, 0.34),
            (0.74, 0.48),
            (0.26, 0.48),
            (0.06, 0.64),
            (0.06, 0.84),
            (0.26, 1.0),
            (0.74, 1.0),
            (0.94, 0.84),
            (0.94, 0.64),
            (0.74, 0.48),
        )
    ],
    "9": [
        (
            (0.14, 0.90),
            (0.34, 1.0),
            (0.70, 1.0),
            (0.94, 0.76),
            (0.94, 0.20),
            (0.74, 0.0),
            (0.26, 0.0),
            (0.06, 0.20),
            (0.06, 0.38),
            (0.26, 0.56),
            (0.74, 0.56),
            (0.94, 0.38),
        )
    ],
    "-": [((0.12, 0.52), (0.88, 0.52))],
    "+": [((0.10, 0.52), (0.90, 0.52)), ((0.50, 0.16), (0.50, 0.88))],
    "=": [((0.10, 0.36), (0.90, 0.36)), ((0.10, 0.68), (0.90, 0.68))],
    ".": [((0.46, 0.94), (0.54, 0.94))],
    ":": [((0.48, 0.30), (0.52, 0.30)), ((0.48, 0.76), (0.52, 0.76))],
    "/": [((0.86, 0.0), (0.14, 1.0))],
    " ": [],
}


def _hex_rgb(code: str):
    code = code.lstrip("#")
    return np.array([int(code[0:2], 16), int(code[2:4], 16), int(code[4:6], 16)], dtype=np.float32)


def _blend(canvas, mask, color, alpha=1.0):
    a = np.clip(mask * alpha, 0.0, 1.0)[..., None]
    canvas[:] = canvas * (1.0 - a) + color[None, None, :] * a


def _draw_segment(canvas, x0, y0, x1, y1, radius, color, alpha=1.0):
    pad = int(math.ceil(radius + 2.0))
    xmin = max(0, int(math.floor(min(x0, x1))) - pad)
    xmax = min(canvas.shape[1], int(math.ceil(max(x0, x1))) + pad + 1)
    ymin = max(0, int(math.floor(min(y0, y1))) - pad)
    ymax = min(canvas.shape[0], int(math.ceil(max(y0, y1))) + pad + 1)
    if xmin >= xmax or ymin >= ymax:
        return
    xs = np.arange(xmin, xmax, dtype=np.float32)[None, :]
    ys = np.arange(ymin, ymax, dtype=np.float32)[:, None]
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    if l2 < 1e-6:
        dist = np.hypot(xs - x0, ys - y0)
    else:
        t = np.clip(((xs - x0) * dx + (ys - y0) * dy) / l2, 0.0, 1.0)
        dist = np.hypot(xs - (x0 + t * dx), ys - (y0 + t * dy))
    cov = np.clip(radius + 0.75 - dist, 0.0, 1.5) / 1.5
    _blend(canvas[ymin:ymax, xmin:xmax], cov, color, alpha)


def _draw_circle(canvas, cx, cy, r, color, alpha=1.0):
    _draw_segment(canvas, cx, cy, cx, cy, r, color, alpha)


def _draw_rounded_rect(canvas, x, y, w, h, r, fill, fill_alpha=1.0, stroke=None, stroke_w=1.5, stroke_alpha=1.0):
    pad = int(math.ceil(stroke_w + 3.0))
    xmin = max(0, int(math.floor(x)) - pad)
    xmax = min(canvas.shape[1], int(math.ceil(x + w)) + pad + 1)
    ymin = max(0, int(math.floor(y)) - pad)
    ymax = min(canvas.shape[0], int(math.ceil(y + h)) + pad + 1)
    if xmin >= xmax or ymin >= ymax:
        return
    xs = np.arange(xmin, xmax, dtype=np.float32)[None, :] - (x + w * 0.5)
    ys = np.arange(ymin, ymax, dtype=np.float32)[:, None] - (y + h * 0.5)
    qx = np.abs(xs) - (w * 0.5 - r)
    qy = np.abs(ys) - (h * 0.5 - r)
    sdf = np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0)) + np.minimum(np.maximum(qx, qy), 0.0) - r
    if fill is not None:
        cov = np.clip(0.75 - sdf, 0.0, 1.5) / 1.5
        _blend(canvas[ymin:ymax, xmin:xmax], cov, fill, fill_alpha)
    if stroke is not None:
        ring = np.clip(stroke_w * 0.5 + 0.75 - np.abs(sdf), 0.0, 1.5) / 1.5
        _blend(canvas[ymin:ymax, xmin:xmax], ring, stroke, stroke_alpha)


def _measure_text(text, char_w, tracking=0.34):
    total = 0.0
    for i, ch in enumerate(text.upper()):
        total += char_w * (0.55 if ch in ("I", ".", ":", " ") else 1.0)
        if i + 1 < len(text):
            total += char_w * tracking
    return total


def _draw_text(canvas, text, x, y, char_w, char_h, stroke_r, color, alpha=1.0, tracking=0.34):
    cur_x = float(x)
    for ch in text.upper():
        if ch not in _GLYPHS:
            raise ValueError(f"og-image: no glyph for {ch!r} in {text!r}; add it to _GLYPHS")
        strokes = _GLYPHS[ch]
        advance = char_w * (0.55 if ch in ("I", ".", ":", " ") else 1.0)
        for poly in strokes:
            for (ax, ay), (bx, by) in zip(poly, poly[1:]):
                _draw_segment(
                    canvas,
                    cur_x + ax * advance,
                    y + ay * char_h,
                    cur_x + bx * advance,
                    y + by * char_h,
                    stroke_r,
                    color,
                    alpha,
                )
        cur_x += advance + char_w * tracking
    return cur_x


def _encode_png(rgb: np.ndarray) -> bytes:
    """Encode a uint8 (H, W, 3) RGB array as an uncompressed-filter PNG."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[row].tobytes() for row in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, level=9)) + chunk(b"IEND", b"")
    )


def _hero(canvas, c):
    """Draw the background, the mark and the text of the left half."""
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH].astype(np.float32)
    _blend(canvas, np.exp(-(((xx - 980.0) / 420.0) ** 2 + ((yy - 140.0) / 300.0) ** 2)), c["purple_hi"], 0.45)
    _blend(canvas, np.exp(-(((xx - 160.0) / 360.0) ** 2 + ((yy - 560.0) / 260.0) ** 2)), c["purple"], 0.55)
    _draw_rounded_rect(canvas, 72, 56, 76, 8, 4, c["yellow"])

    # The six-node mark of site_assets.MARK, one node highlighted.
    mx, my = 104.0, 128.0
    _draw_rounded_rect(
        canvas, mx - 38, my - 38, 76, 76, 16, c["card"], 0.95, stroke=c["white"], stroke_w=1.6, stroke_alpha=0.22
    )
    ring = [
        (mx, my - 22),
        (mx - 20, my - 11),
        (mx - 20, my + 11),
        (mx, my + 22),
        (mx + 20, my + 11),
        (mx + 20, my - 11),
    ]
    for a, b in zip(ring, ring[1:] + ring[:1]):
        _draw_segment(canvas, *a, *b, 2.2, c["white"], 0.88)
    for px, py in ring[1:]:
        _draw_circle(canvas, px, py, 5.2, c["white"])
    _draw_circle(canvas, *ring[0], 6.0, c["yellow"])

    _draw_text(canvas, "UNITARY FOUNDATION", 162, 117, 15.0, 22.0, 2.0, c["yellow"], 0.95, tracking=0.45)
    _draw_text(canvas, "QEC", 72, 206, 46.0, 68.0, 5.0, c["white"])
    _draw_text(canvas, "CHALLENGE", 72, 294, 46.0, 68.0, 5.0, c["white"])
    _draw_text(canvas, "FIND BETTER QUANTUM", 74, 402, 13.5, 21.0, 1.7, c["muted"], 0.92, tracking=0.36)
    _draw_text(canvas, "ERROR-CORRECTING CODES", 74, 436, 13.5, 21.0, 1.7, c["muted"], 0.92, tracking=0.36)

    x = 72.0
    for label, dot in (("MACHINE-CHECKED", c["green"]), ("OPEN LEADERBOARD", c["yellow"])):
        w = _measure_text(label, 9.5, tracking=0.32) + 66.0
        _draw_rounded_rect(canvas, x, 502, w, 48, 24, c["card"], 0.92, stroke=c["white"], stroke_alpha=0.18)
        _draw_circle(canvas, x + 24, 526, 5.5, dot)
        _draw_text(canvas, label, x + 42, 519, 9.5, 14.5, 1.35, c["white"], 0.92, tracking=0.32)
        x += w + 16.0
    _draw_text(canvas, "QECCHALLENGE.COM", 74, 578, 8.8, 13.0, 1.1, c["subtle"], 0.85)


def _panel(canvas, c):
    """Draw the right panel: a Pareto frontier over a small Tanner graph."""
    rx, ry, rw, rh = 758, 92, 376, 456
    _draw_rounded_rect(canvas, rx, ry, rw, rh, 22, c["card"], 0.90, stroke=c["white"], stroke_alpha=0.16)
    _draw_text(canvas, "PARETO FRONTIER", rx + 28, ry + 28, 11.0, 16.0, 1.5, c["yellow"], 0.95, tracking=0.38)

    # Distance against qubits: up and to the left is better.
    x0, y0, x1, y1 = rx + 36, ry + 264, rx + rw - 32, ry + 84
    _draw_segment(canvas, x0, y0, x1, y0, 1.3, c["white"], 0.35)
    _draw_segment(canvas, x0, y0, x0, y1, 1.3, c["white"], 0.35)
    _draw_text(canvas, "QUBITS", x1 - 74, y0 + 14, 8.2, 12.0, 1.1, c["subtle"], 0.9)
    _draw_text(canvas, "DISTANCE", x0 + 10, y1 - 4, 8.2, 12.0, 1.1, c["subtle"], 0.9)
    for dx, dy in ((104, 146), (160, 118), (214, 126), (262, 84)):
        _draw_circle(canvas, x0 + dx, y1 + dy, 4.5, c["subtle"], 0.45)
    front = [(x0 + 40, y1 + 140), (x0 + 96, y1 + 98), (x0 + 172, y1 + 62), (x0 + 262, y1 + 34)]
    for (ax, ay), (bx, by) in zip(front, front[1:]):
        _draw_segment(canvas, ax, ay, bx, ay, 2.2, c["yellow"], 0.78)
        _draw_segment(canvas, bx, ay, bx, by, 2.2, c["yellow"], 0.78)
    for fx, fy in front:
        _draw_circle(canvas, fx, fy, 12.0, c["yellow"], 0.22)
        _draw_circle(canvas, fx, fy, 5.8, c["yellow"])

    # The [7,4] Hamming code's Tanner graph: three checks over seven qubits.
    qubits = [(rx + 44 + 48 * i, ry + 406) for i in range(7)]
    checks = [(rx + 92 + 96 * j, ry + 336) for j in range(3)]
    for j, check in enumerate(checks):
        for i, qubit in enumerate(qubits):
            if (i + 1) >> j & 1:
                _draw_segment(canvas, *check, *qubit, 1.2, c["white"], 0.4)
    for qx, qy in qubits:
        _draw_circle(canvas, qx, qy, 7.5, c["white"])
    for hx, hy in checks:
        _draw_rounded_rect(canvas, hx - 10, hy - 10, 20, 20, 4, c["yellow"])


@functools.cache
def card():
    """Return the PNG bytes of the preview card."""
    colours = {
        "purple": "#36006c",
        "purple_hi": "#5b19a6",
        "yellow": "#ffff00",
        "green": "#059669",
        "white": "#ffffff",
        "muted": "#d4d4d8",
        "subtle": "#9ca3af",
        "card": "#18181f",
    }
    c = {name: _hex_rgb(code) for name, code in colours.items()}
    canvas = np.empty((HEIGHT, WIDTH, 3), dtype=np.float32)
    canvas[:] = _hex_rgb("#111111")
    _hero(canvas, c)
    _panel(canvas, c)
    return _encode_png(np.clip(np.rint(canvas), 0, 255).astype(np.uint8))


@functools.cache
def version():
    """Return a short digest of the card, for its URL."""
    return hashlib.sha256(card()).hexdigest()[:12]
