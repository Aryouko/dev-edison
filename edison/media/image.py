"""Reading of image files (Pillow).

``cv2.imread`` is not used: it cannot open a path with accents on Windows.
"""

import numpy as np
from PIL import Image, UnidentifiedImageError


def load_image(path: str, max_width: int | None = None) -> np.ndarray:
    """Return the RGB picture of an image file.

    Parameters
    ----------
    path : str
        Image file.
    max_width : int, optional
        Reduce the picture to this width (thumbnails).

    Returns
    -------
    numpy.ndarray
        RGB picture ``(height, width, 3)``, uint8.

    Raises
    ------
    OSError
        If the file is missing or is not a readable image.
    """
    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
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
