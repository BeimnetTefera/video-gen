"""Text drawn as images: burned-in subtitles and the end card.

FFmpeg's subtitles/drawtext filters depend on libass and fontconfig finding a
font, and on escaping Windows paths inside filter strings. Drawing each cue as a
transparent PNG with Pillow and overlaying it is the same on every OS, and lets
us pick a font that has Ethiopic letters when the text is Amharic.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

LATIN_FONTS = [
    "C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
]
ETHIOPIC_FONTS = [
    "C:/Windows/Fonts/ebrima.ttf", "C:/Windows/Fonts/nyala.ttf",
    "/System/Library/Fonts/Supplemental/Kefa.ttc", "/usr/share/fonts/truetype/noto/NotoSansEthiopic-Regular.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansEthiopic-Regular.ttf", "/usr/share/fonts/truetype/abyssinica/AbyssinicaSIL-Regular.ttf",
]


def is_ethiopic(text: str) -> bool:
    return any(0x1200 <= ord(ch) <= 0x139F or 0x2D80 <= ord(ch) <= 0x2DDF for ch in text)


@lru_cache(maxsize=None)
def font_path(ethiopic: bool) -> str | None:
    for p in (ETHIOPIC_FONTS if ethiopic else []) + LATIN_FONTS:
        if Path(p).is_file():
            return p
    return None


def font(size: int, text: str = "") -> ImageFont.FreeTypeFont:
    path = font_path(is_ethiopic(text))
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size=size)


def wrap_to_width(text: str, fnt, max_w: int) -> list[str]:
    """Greedy word wrap by measured pixel width (keeps explicit line breaks as soft spaces)."""
    words = " ".join(text.split()).split(" ")
    lines, cur = [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if cur and fnt.getlength(trial) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def render_block(text: str, frame_w: int, size: int, out: Path, max_width_frac: float = 0.86,
                 shadow: bool = True, line_gap: float = 0.28) -> tuple[int, int]:
    """Draw centred white text with a soft dark shadow on a transparent PNG cropped to the text.
    Returns the PNG's (width, height)."""
    fnt = font(size, text)
    lines = wrap_to_width(text, fnt, int(frame_w * max_width_frac))
    asc, desc = fnt.getmetrics()
    line_h = asc + desc
    step = int(line_h * (1 + line_gap))
    pad = max(8, size // 2)
    w = int(max(fnt.getlength(l) for l in lines)) + 2 * pad
    h = step * (len(lines) - 1) + line_h + 2 * pad
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sh)
        for i, l in enumerate(lines):
            x = (w - fnt.getlength(l)) / 2
            ds.text((x + 2, pad + i * step + 2), l, font=fnt, fill=(0, 0, 0, 230),
                    stroke_width=max(2, size // 14), stroke_fill=(0, 0, 0, 200))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(max(2, size // 12))))
    d = ImageDraw.Draw(img)
    for i, l in enumerate(lines):
        x = (w - fnt.getlength(l)) / 2
        d.text((x, pad + i * step), l, font=fnt, fill=(255, 255, 255, 255))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return w, h


def describe_fonts() -> str:
    return f"latin={font_path(False) or 'Pillow default'} ethiopic={font_path(True) or 'none found'} ({sys.platform})"
