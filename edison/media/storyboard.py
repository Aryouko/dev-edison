"""Storyboard of a video: what the timeline draws on its clips.

* small pictures taken at regular times (the film strip);
* times of the key frames, the pictures stored whole in the file, from which the
  decoder starts when the playback jumps (the other pictures only store changes).
"""

import math
from dataclasses import dataclass

import av
import numpy as np

from edison.media.video_decoder import VideoDecoder
from edison.model.project import Media
from edison.utils import fit_size

THUMBNAIL_HEIGHT = 96  # twice the height of a track: sharp on high density screens
MIN_STEP = 0.5  # seconds between two pictures
MAX_THUMBNAILS = 120  # longer videos have more widely spaced pictures


@dataclass
class Storyboard:
    """Pictures and key frames of a video.

    Attributes
    ----------
    step : float
        Seconds between two pictures.
    pictures : list of numpy.ndarray
        Small RGB pictures; number ``i`` covers the source times from ``i * step`` to ``(i + 1) * step``.
    keyframes : numpy.ndarray
        Sorted times of the key frames in the source, in seconds.
    """

    step: float
    pictures: list[np.ndarray]
    keyframes: np.ndarray

    def index_at(self, time: float) -> int:
        """Number of the picture to show for a source time."""
        return min(max(int(time / self.step), 0), len(self.pictures) - 1)


def keyframe_times(path: str, is_cancelled=lambda: False) -> np.ndarray:
    """Return the times of the key frames of a video, in seconds.

    The file is read without being decoded, which is fast even for a long video.
    """
    times = []
    with av.open(path) as container:
        stream = container.streams.video[0]
        offset = stream.start_time or 0
        for packet in container.demux(stream):
            if is_cancelled():
                break
            if packet.is_keyframe and packet.pts is not None:
                times.append(float((packet.pts - offset) * stream.time_base))
    return np.array(sorted(times), dtype=np.float64)


def build_storyboard(media: Media, is_cancelled=lambda: False) -> Storyboard | None:
    """Read the pictures and the key frames of a video. Slow: call it from a worker thread.

    Returns
    -------
    Storyboard or None
        None if cancelled, or if no picture can be decoded.
    """
    keyframes = keyframe_times(media.path, is_cancelled)
    step = max(MIN_STEP, media.duration / MAX_THUMBNAILS)
    width, height = fit_size(media.width, media.height, THUMBNAIL_HEIGHT * 4, THUMBNAIL_HEIGHT)
    pictures = []
    decoder = VideoDecoder(media.path)
    try:
        for index in range(max(1, math.ceil(media.duration / step - 1e-6))):
            if is_cancelled():
                return None
            picture = decoder.frame_at(min((index + 0.5) * step, media.duration), width, height)
            if picture is not None:
                pictures.append(picture)
    finally:
        decoder.close()
    return Storyboard(step, pictures, keyframes) if pictures else None
