"""Pillow canvas and reusable portrait-video theme."""

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw

from .reveals import clamp, eout, sm
from .text import text_mask


W, H, FPS = 1080, 1920, 30


@dataclass(frozen=True)
class DefaultTheme:
    background: tuple = (13, 23, 41)
    panel: tuple = (26, 43, 68)
    accent: tuple = (92, 219, 209)
    text: tuple = (241, 247, 252)
    muted: tuple = (170, 191, 216)
    font_path: str | None = None

    def chrome(self, canvas, t, title, duration, rtl=False):
        canvas.box((70, 145, 1010, 1675), self.panel, radius=36)
        canvas.label(title, (540, 305), 66, 830, self.text, sm(t / 0.42), rtl=rtl)
        canvas.box((125, 419, 125 + 830 * eout((t - 0.2) / 0.65), 423), self.accent)
        canvas.box((125, 1590, 955, 1601), self.background, radius=5)
        canvas.box((125, 1590, 125 + 830 * clamp(t / duration), 1601), self.accent, radius=5)


class Canvas:
    """Draw onto an RGB frame using logical portrait coordinates."""

    def __init__(self, theme):
        self.theme = theme
        self.image = Image.new("RGB", (W, H), theme.background)
        self.draw = ImageDraw.Draw(self.image, "RGBA")

    def box(self, bounds, color, alpha=1.0, radius=0):
        if alpha > 0 and bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            self.draw.rounded_rectangle(bounds, radius, fill=(*color, round(255 * clamp(alpha))))

    def circle(self, x, y, radius, color, alpha=1.0):
        if alpha > 0:
            self.draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                              fill=(*color, round(255 * clamp(alpha))))

    def measure(self, text, size, width, rtl=False):
        return text_mask(text, size, width, rtl, self.theme.font_path).size

    def label(self, text, center, size, width, color, alpha=1.0, reveal=1.0, rtl=False):
        if alpha <= 0 or reveal <= 0 or not text:
            return
        mask = text_mask(text, size, width, rtl, self.theme.font_path)
        x = round(center[0] - mask.width / 2)
        y = round(center[1] - mask.height / 2)
        if alpha < 1:
            mask = mask.point([round(value * alpha) for value in range(256)])
        visible = round(mask.width * clamp(reveal))
        if not visible:
            return
        left = mask.width - visible if rtl else 0
        right = left + visible
        self.image.paste(color, (x + left, y, x + right, y + mask.height),
                         mask.crop((left, 0, right, mask.height)))


def render_frame_rgb(theme, draw, t, width=W, height=H):
    """Render a deterministic RGB array with shape (height, width, 3)."""
    canvas = Canvas(theme)
    draw(theme, canvas, t)
    image = canvas.image
    if (width, height) != (W, H):
        image = image.resize((width, height), Image.Resampling.BILINEAR)
    return np.asarray(image)
