"""Measure and cache shaped text using Pillow's layout engine."""

import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, features


@lru_cache(maxsize=32)
def _font(size, font_path):
    if font_path is None:
        return ImageFont.load_default(size=size)
    layout = ImageFont.Layout.RAQM if features.check_feature("raqm") else ImageFont.Layout.BASIC
    return ImageFont.truetype(font_path, size, layout_engine=layout)


@lru_cache(maxsize=512)
def text_mask(text, size, max_width, rtl=False, font_path=None):
    """Return an ink mask with stable wrapped layout for a supplied font."""
    if rtl and (not font_path or not features.check_feature("raqm")):
        raise ValueError("RTL rendering requires a suitable font path and Pillow with RAQM.")
    font = _font(size, font_path)
    options = {"direction": "rtl"} if rtl else {}
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        words = []
        for word in paragraph.split():
            # Hard-wrap a single word that is wider than the box (font metrics differ between Pillow versions).
            while len(word) > 1 and font.getlength(word, **options) > max_width - 1:
                cut = len(word) - 1
                while cut > 1 and font.getlength(word[:cut], **options) > max_width - 1:
                    cut -= 1
                words.append(word[:cut])
                word = word[cut:]
            words.append(word)
        for word in words:
            candidate = f"{line} {word}".strip()
            if line and font.getlength(candidate, **options) > max_width:
                lines.append(line)
                line = word
            else:
                line = candidate
        lines.append(line)
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    layout = dict(font=font, align="center", spacing=round(size * 0.18), **options)
    value = "\n".join(lines)
    left, top, right, bottom = draw.multiline_textbbox((0, 0), value, **layout)
    # Pillow >= 11 may return fractional bounding boxes; image sizes must be integers.
    left, top = math.floor(left), math.floor(top)
    width = max(1, math.ceil(right) - left)
    if width > max_width:
        raise ValueError(f"Text exceeds the available width of {max_width} pixels.")
    mask = Image.new("L", (width, max(1, math.ceil(bottom) - top)))
    ImageDraw.Draw(mask).multiline_text((-left, -top), value, fill=255, **layout)
    return mask
