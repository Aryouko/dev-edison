"""Reading of image files (Pillow).

``cv2.imread`` is not used: it cannot open a path with accents on Windows.
"""

import numpy as np
from PIL import Image, UnidentifiedImageError

THUMBNAIL_BACKGROUND = (58, 55, 68, 255)  # transparent parts of a thumbnail are shown on dark grey


def load_image(path: str, max_width: int | None = None, keep_alpha: bool = False) -> np.ndarray:
    """Return the picture of an image file.

    Parameters
    ----------
    path : str
        Image file.
    max_width : int, optional
        Reduce the picture to this width (thumbnails).
    keep_alpha : bool
        Keep the transparency: an image having some is returned as RGBA ``(height, width, 4)``.
        Otherwise the transparent parts are drawn on a dark grey background.

    Returns
    -------
    numpy.ndarray
        RGB ``(height, width, 3)`` or RGBA ``(height, width, 4)`` picture, uint8.

    Raises
    ------
    OSError
        If the file is missing or is not a readable image.
    """
    try:
        with Image.open(path) as image:
            transparent = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            image = image.convert("RGBA" if transparent else "RGB")
            if transparent and not keep_alpha:
                image = Image.alpha_composite(Image.new("RGBA", image.size, THUMBNAIL_BACKGROUND), image).convert("RGB")
            if max_width and image.width > max_width:
                image = image.resize((max_width, max(1, round(image.height * max_width / image.width))))
            return np.asarray(image)
    except UnidentifiedImageError as error:
        raise OSError(f"Image illisible : {path}") from error


def image_size(path: str) -> tuple[int, int]:
    """Return ``(width, height)`` of an image without decoding it."""
    try:
        with Image.open(path) as image:
            return image.size
    except UnidentifiedImageError as error:
        raise OSError(f"Image illisible : {path}") from error
