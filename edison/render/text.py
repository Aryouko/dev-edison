"""Drawing of the text clips (Pillow).

The fonts are shipped with Edison, so a project looks the same on every computer.
Sizes are relative to the height of the output: the preview and the export match.
"""

from functools import lru_cache

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

from edison.config import ASSETS_DIR
from edison.model.project import TextContent

FONTS = {  # identifier saved in the projects -> (name shown to the user, file)
    "poppins_bold": ("Poppins gras", "Poppins-Bold.ttf"),
    "poppins": ("Poppins", "Poppins-Regular.ttf"),
    "lobster": ("Lobster", "Lobster-Regular.ttf"),
    "bangers": ("Bangers", "Bangers-Regular.ttf"),
    "abril": ("Abril Fatface", "AbrilFatface-Regular.ttf"),
}
REFERENCE_HEIGHT = 1080  # output height for which the texts are measured
MAX_FILL = 0.95  # a text wider or higher than this part of the output is reduced to fit


def _color(value: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    try:
        return ImageColor.getrgb(value)[:3]
    except (ValueError, AttributeError):  # project file modified by hand
        return default


def _layout(text: TextContent, pixels: float) -> tuple[dict, tuple[float, float, float, float]]:
    """Options of the Pillow drawing functions for a font size, and box of the drawn text."""
    _, file = FONTS.get(text.font, FONTS["poppins_bold"])
    options = {
        "text": text.content.replace("\t", "    "),
        "font": ImageFont.truetype(str(ASSETS_DIR / "fonts" / file), max(1.0, pixels)),
        "align": text.align if text.align in ("left", "center", "right") else "center",
        "spacing": pixels * 0.15,
        "stroke_width": pixels * text.outline / 100,
    }
    left, top, right, bottom = ImageDraw.Draw(Image.new("L", (1, 1))).multiline_textbbox((0, 0), **options)
    margin = pixels * 0.1  # room for the effects (blur) and for a comfortable frame
    return options, (left - margin, top - margin, right + margin, bottom + margin)


@lru_cache(maxsize=64)
def _reference_size(text: TextContent) -> tuple[float, float]:
    _, (left, top, right, bottom) = _layout(text, text.size / 100 * REFERENCE_HEIGHT)
    return right - left, bottom - top


def text_size(text: TextContent, width: int, height: int) -> tuple[float, float]:
    """Size of a text in an output of ``width x height``, reduced if needed to fit in it."""
    reference_width, reference_height = _reference_size(text)
    scale = min(height / REFERENCE_HEIGHT, MAX_FILL * width / reference_width, MAX_FILL * height / reference_height)
    return reference_width * scale, reference_height * scale


@lru_cache(maxsize=8)
def text_picture(text: TextContent, width: int, height: int) -> np.ndarray:
    """Draw a text in a transparent picture of this size (see :func:`text_size`).

    Returns
    -------
    numpy.ndarray
        RGBA picture ``(height, width, 4)``, shared: it must not be modified.
    """
    fill = _color(text.color, (255, 255, 255))
    outline = _color(text.outline_color, (0, 0, 0))
    pixels = text.size / 100 * REFERENCE_HEIGHT * height / _reference_size(text)[1]
    options, (left, top, right, bottom) = _layout(text, pixels)
    # The transparent parts have the colour of the edge of the letters: no dark halo when blurred
    background = (outline if text.outline > 0 else fill) + (0,)
    picture = Image.new("RGBA", (max(1, round(right - left)), max(1, round(bottom - top))), background)
    ImageDraw.Draw(picture).multiline_text((-left, -top), fill=fill + (255,), stroke_fill=outline + (255,), **options)
    if picture.size != (width, height):  # a few pixels, because of the rounding of the letters
        picture = picture.resize((width, height))
    return np.asarray(picture)
