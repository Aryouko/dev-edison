"""Analysis of a file at import (CDC "Onglet Import" > "Charger une vidéo (FFmpeg)")."""

from pathlib import Path

import av
import numpy as np
from PIL import Image, UnidentifiedImageError

from edison.config import AUDIO_EXTENSIONS, DEFAULT_IMAGE_DURATION, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from edison.model.project import AUDIO, IMAGE, VIDEO, Media, new_id


class UnsupportedMediaError(Exception):
    """Raised when a file cannot be imported. The message is shown to the user."""


def accepted_formats_text() -> str:
    """Return the accepted formats, for the error message required by the CDC."""
    video = ", ".join(ext[1:] for ext in VIDEO_EXTENSIONS)
    audio = ", ".join(ext[1:] for ext in AUDIO_EXTENSIONS)
    image = ", ".join(ext[1:] for ext in IMAGE_EXTENSIONS)
    return f"Vidéo : {video}\nAudio : {audio}\nImage : {image}"


def is_supported(path: str) -> bool:
    """Return True if the extension of ``path`` is accepted."""
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS + AUDIO_EXTENSIONS + IMAGE_EXTENSIONS


def _duration(container, stream) -> float:
    """Duration of the file in seconds (container first, then the stream as a fallback)."""
    if container.duration is not None:
        return container.duration / av.time_base
    if stream is not None and stream.duration is not None and stream.time_base is not None:
        return float(stream.duration * stream.time_base)
    return 0.0


def _probe_image(file_path: Path) -> Media:
    """Read the size of an image with Pillow (``cv2.imread`` cannot open a path with accents on Windows)."""
    try:
        with Image.open(file_path) as image:
            width, height = image.size
    except (UnidentifiedImageError, OSError) as error:
        raise UnsupportedMediaError("Image illisible ou corrompue.") from error
    return Media(id=new_id(), path=str(file_path), kind=IMAGE, duration=DEFAULT_IMAGE_DURATION,
                 width=width, height=height)


def probe_media(path: str) -> Media:
    """Open a file with FFmpeg (or Pillow for an image) and read its properties.

    Parameters
    ----------
    path : str
        File to import.

    Returns
    -------
    Media
        New library entry (``id=new_id()``, absolute ``path``, kind, duration, fps...).
        An image lasts ``DEFAULT_IMAGE_DURATION`` seconds.

    Raises
    ------
    UnsupportedMediaError
        If the format is not accepted or the file cannot be read.
    """
    if not is_supported(path):
        raise UnsupportedMediaError("Format non pris en charge.")

    file_path = Path(path).resolve()
    extension = file_path.suffix.lower()
    if extension in IMAGE_EXTENSIONS:
        return _probe_image(file_path)
    try:
        with av.open(str(file_path)) as container:
            video = container.streams.video[0] if container.streams.video else None
            audio = container.streams.audio[0] if container.streams.audio else None

            if extension in VIDEO_EXTENSIONS and video is None:
                raise UnsupportedMediaError("Le fichier ne contient pas d'image vidéo.")
            if extension in AUDIO_EXTENSIONS and audio is None:
                raise UnsupportedMediaError("Le fichier ne contient pas de son.")

            duration = _duration(container, video or audio)
            if duration <= 0:
                raise UnsupportedMediaError("Durée du fichier illisible.")

            if video is not None:
                return Media(
                    id=new_id(),
                    path=str(file_path),
                    kind=VIDEO,
                    duration=duration,
                    has_audio=audio is not None,
                    width=video.codec_context.width,
                    height=video.codec_context.height,
                    fps=float(video.average_rate) if video.average_rate else 0.0,
                )
            return Media(id=new_id(), path=str(file_path), kind=AUDIO, duration=duration, has_audio=True)
    except UnsupportedMediaError:
        raise
    except (av.error.FFmpegError, OSError) as error:
        raise UnsupportedMediaError("Fichier illisible ou corrompu.") from error


def video_thumbnail(media: Media, max_width: int = 320) -> np.ndarray | None:
    """Return a small RGB picture of the video or image, drawn on its tile in the "Import" tab.

    For a video, the frame is taken at 10 % of the duration (1 s at most). Returns None for an
    audio media or if nothing can be decoded (a missing thumbnail must not prevent the import).
    """
    if media.kind not in (VIDEO, IMAGE) or not media.width or not media.height:
        return None
    width = min(max_width, media.width)
    height = max(1, round(width * media.height / media.width))
    if media.kind == IMAGE:
        try:
            with Image.open(media.path) as image:
                return np.asarray(image.convert("RGB").resize((width, height)))
        except (UnidentifiedImageError, OSError):
            return None

    from edison.media.video_decoder import VideoDecoder

    try:
        decoder = VideoDecoder(media.path)
    except (av.error.FFmpegError, OSError, IndexError):
        return None
    try:
        return decoder.frame_at(min(media.duration * 0.1, 1.0), width, height)
    except av.error.FFmpegError:
        return None
    finally:
        decoder.close()
