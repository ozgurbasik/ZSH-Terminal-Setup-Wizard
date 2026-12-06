"""Text banners with FIGlet fonts, optionally colored with 256-color ANSI codes."""

from __future__ import annotations

import colorsys
from typing import List, Optional

import pyfiglet

FONTS = ["ansi_shadow", "standard", "slant", "big", "small", "doom", "banner3", "larry3d", "starwars",
         "3d-ascii", "isometric1", "block", "bubble", "digital", "graffiti", "lean", "shadow", "speed",
         "smslant", "calvin_s", "ogre", "colossal", "epic", "roman", "sub-zero", "electronic", "bloody"]
COLORS = ["none", "rainbow", "sunset", "ocean", "matrix", "single"]
_GRADIENTS = {"sunset": ((251, 191, 36), (236, 72, 153)), "ocean": ((56, 189, 248), (99, 102, 241)),
              "matrix": ((187, 247, 208), (22, 163, 74))}


class TextArtError(ValueError):
    pass


def _xterm256(r: int, g: int, b: int) -> int:
    q = lambda v: 0 if v < 48 else 1 if v < 115 else (v - 35) // 40
    return 16 + 36 * q(r) + 6 * q(g) + q(b)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def render(text: str, font: str = "ansi_shadow", color: str = "none", hex_color: Optional[str] = None,
           width: int = 100) -> str:
    text = text.strip()
    if not text or len(text) > 40 or "\n" in text:
        raise TextArtError("Type 1–40 characters on one line.")
    if font not in FONTS:
        raise TextArtError("Unknown font")
    if color not in COLORS:
        raise TextArtError("Unknown color style")
    art = pyfiglet.figlet_format(text, font=font, width=width).rstrip("\n")
    lines: List[str] = [l.rstrip() for l in art.split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    if color == "none":
        return "\n".join(lines) + "\n"
    n = max(len(lines) - 1, 1)
    out = []
    for i, line in enumerate(lines):
        if color == "rainbow":
            r, g, b = (int(c * 255) for c in colorsys.hsv_to_rgb(i / (n + 1), 0.65, 1.0))
        elif color == "single":
            h = (hex_color or "#34d399").lstrip("#")
            if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
                raise TextArtError("Pick a color like #34d399")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        else:
            r, g, b = _lerp(*_GRADIENTS[color], i / n)
        out.append(f"\x1b[38;5;{_xterm256(r, g, b)}m{line}\x1b[0m" if line else line)
    return "\n".join(out) + "\n"
