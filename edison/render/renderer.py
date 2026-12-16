"""Picture and sound of the timeline at a given time.

:func:`render_frame` and :func:`mix_audio` are used both by the preview and by
the export, which guarantees that what is seen is what is exported.
"""

import logging
import math
import os
from collections import OrderedDict

import cv2
import numpy as np

from edison.config import CHANNELS, PREVIEW_MAX_HEIGHT, PREVIEW_MAX_WIDTH, SAMPLE_RATE
from edison.media.audio import AudioStore
from edison.media.image import load_image
from edison.media.video_decoder import VideoDecoder
from edison.effects import get_effect
from edison.model.project import AUDIO, BLACK, EFFECT, IMAGE, TEXT, VIDEO, Clip, Media, Project
from edison.render.audio_effects import AudioEffectCache, is_processed
from edison.render.text import text_picture, text_size
from edison.utils import fit_size

logger = logging.getLogger(__name__)


class MediaSources:
    """Video decoders and images opened by one thread (a decoder cannot be shared)."""

    MAX_RESIZED_IMAGES = 16  # sizes kept per thread (a picture being resized asks for many sizes)

    def __init__(self):
        self._decoders: dict[tuple[str, bool], VideoDecoder | None] = {}
        self._originals: dict[str, np.ndarray | None] = {}  # media id -> image at its own size
        self._resized: OrderedDict = OrderedDict()  # (media id, width, height) -> resized image

    def picture(self, media: Media, time: float, width: int, height: int,
                second_reader: bool = False) -> np.ndarray | None:
        """Return the picture of a video at ``time`` (time in the file) or of an image.

        ``second_reader`` reads the file separately: during a transition between two parts of the
        same file, a single decoder would jump from one to the other at each picture.

        Returns
        -------
        numpy.ndarray or None
            RGB picture, or RGBA for an image with transparency; None if the file is unreadable.
        """
        if media.kind == IMAGE:
            return self._image(media, width, height)
        decoder = self.decoder(media, second_reader)
        return decoder.frame_at(time, width, height) if decoder else None

    def _image(self, media: Media, width: int, height: int) -> np.ndarray | None:
        """An image is read once, then resized on demand (the last sizes are kept)."""
        if media.id not in self._originals:
            try:
                self._originals[media.id] = load_image(media.path, keep_alpha=True)
            except OSError:  # missing or unreadable file: the clip is not drawn
                logger.warning("Cannot read %s", media.path)
                self._originals[media.id] = None
        original = self._originals[media.id]
        if original is None:
            return None
        key = (media.id, width, height)
        if key not in self._resized:
            shrinking = width < original.shape[1]
            self._resized[key] = cv2.resize(original, (width, height),
                                            interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR)
            if len(self._resized) > self.MAX_RESIZED_IMAGES:
                self._resized.popitem(last=False)
        self._resized.move_to_end(key)
        return self._resized[key]

    def decoder(self, media: Media, second_reader: bool = False) -> VideoDecoder | None:
        """Return the decoder of a media, opened on first use (None if the file is unreadable)."""
        key = (media.id, second_reader)
        if key not in self._decoders:
            decoder = None
            if os.path.exists(media.path):
                try:
                    decoder = VideoDecoder(media.path)
                except Exception:  # an unreadable file must not stop the rendering
                    logger.exception("Cannot open %s", media.path)
            self._decoders[key] = decoder
        return self._decoders[key]

    def close(self) -> None:
        """Close every decoder."""
        for decoder in self._decoders.values():
            if decoder is not None:
                decoder.close()
        self._decoders.clear()
        self._originals.clear()
        self._resized.clear()


def preview_size(project: Project) -> tuple[int, int]:
    """Size of the preview pictures (project aspect ratio, reduced for speed)."""
    return fit_size(project.width, project.height, PREVIEW_MAX_WIDTH, PREVIEW_MAX_HEIGHT)


def visible_layers(project: Project, time: float) -> list[tuple[Clip, Media | None]]:
    """Return the ``(clip, media)`` visible at ``time``, the one in front first.

    The texts are in front of the videos; their media is None.
    """
    layers = []
    for track in project.active_tracks(TEXT) + project.active_tracks(VIDEO):  # the top-most track is in front
        clip = track.clip_at(time)
        media = project.get_media(clip.media_id) if clip else None
        if media is not None or (clip is not None and clip.text is not None):
            layers.append((clip, media))
    return layers


def layer_geometry(media: Media | None, clip: Clip, width: int, height: int) -> tuple[int, int, int, int]:
    """Place of the picture of a clip in an output of ``width x height``.

    The picture is first fitted in the output (as on a TV; a text has its own size), then scaled by ``clip.scale``
    and centred on ``(clip.position_x, clip.position_y)``. Used by the rendering AND by the
    render area to draw the frame of the selected picture: both always agree.
    This is the place before the rotation, which turns the picture around its centre.

    Returns
    -------
    tuple of int
        ``(left, top, picture_width, picture_height)`` in pixels of the output.
    """
    if clip.text is not None:
        fitted_width, fitted_height = text_size(clip.text, width, height)
    else:
        fitted_width, fitted_height = fit_size(media.width, media.height, width, height)
    picture_width = max(2, round(fitted_width * clip.scale))
    picture_height = max(2, round(fitted_height * clip.scale))
    left = round(clip.position_x * width - picture_width / 2)
    top = round(clip.position_y * height - picture_height / 2)
    return left, top, picture_width, picture_height


def render_frame(project: Project, time: float, width: int, height: int, sources: MediaSources) -> np.ndarray:
    """Render the picture of the timeline at ``time``.

    The visible clips of the video and text tracks are drawn from the bottom track to the top one:
    each picture covers the ones below, except where it is transparent (images with an
    alpha channel). Each clip is placed and sized by :func:`layer_geometry` and gets its
    own effects; the effect blocks of the effect tracks are then applied to the whole picture.

    Parameters
    ----------
    project : Project
        Rendered project.
    time : float
        Timeline position, in seconds.
    width, height : int
        Output size.
    sources : MediaSources
        Decoders of the calling thread.

    Returns
    -------
    numpy.ndarray
        RGB picture of shape ``(height, width, 3)``.
    """
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    for clip, media in reversed(visible_layers(project, time)):  # from the back to the front
        before = _clip_before(project, clip, time)
        if before is None:
            _draw_clip(frame, clip, media, time, sources)
            continue
        before_media = project.get_media(before.media_id)
        same_file = before_media is not None and before_media is media
        progress = (time - clip.start) / clip.transition_duration
        if clip.transition == BLACK:
            if progress < 0.5:
                _draw_clip(frame, before, before_media, time, sources, same_file, light=1 - 2 * progress)
            else:
                _draw_clip(frame, clip, media, time, sources, light=2 * progress - 1)
        else:  # the two whole pictures are mixed: the clips may have different sizes and places
            mixed = frame.copy()
            _draw_clip(mixed, before, before_media, time, sources, same_file)
            _draw_clip(frame, clip, media, time, sources)
            cv2.addWeighted(mixed, 1 - progress, frame, progress, 0, dst=frame)
    for track in project.active_tracks(EFFECT):
        block = track.clip_at(time)
        if block is not None:
            frame = apply_video_effects(frame, block, time)
    return frame


def _clip_before(project: Project, clip: Clip, time: float) -> Clip | None:
    """Return the clip still visible at ``time`` because it fades into ``clip``."""
    if not clip.transition or time >= clip.start + clip.transition_duration:
        return None
    return project.find_clip(clip.id)[0].transition_into(clip)


def _draw_clip(frame: np.ndarray, clip: Clip, media: Media | None, time: float, sources: MediaSources,
               second_reader: bool = False, light: float = 1.0) -> None:
    """Draw one clip on ``frame``, with its effects, its place and its rotation.

    ``light`` darkens it (0: black). After its end, a video goes on, then stays on its last picture.
    """
    if clip.text is None and media is None:
        return  # media removed from the project
    height, width = frame.shape[:2]
    left, top, picture_width, picture_height = layer_geometry(media, clip, width, height)
    if clip.text is not None:
        picture = text_picture(clip.text, picture_width, picture_height)
    else:
        source_time = clip.source_time(time)
        if time >= clip.end and media.kind == VIDEO:
            source_time = min(source_time, max(clip.in_point, media.duration - 1.5 / (media.fps or 30)))
        picture = sources.picture(media, source_time, picture_width, picture_height, second_reader)
    if picture is None:
        return
    picture = apply_video_effects(picture, clip, time)
    if light < 1:
        colors = cv2.convertScaleAbs(np.ascontiguousarray(picture[..., :3]), alpha=max(light, 0.0))
        picture = colors if picture.shape[2] == 3 else np.dstack([colors, picture[..., 3]])
    if clip.rotation:
        picture, left, top = _rotate(picture, left, top, clip.rotation, width, height)
    _paste(frame, picture, left, top)


def _rotate(picture: np.ndarray, left: int, top: int, angle: float, width: int,
            height: int) -> tuple[np.ndarray, int, int]:
    """Turn a picture placed at ``(left, top)`` around its centre, ``angle`` degrees clockwise.

    Only the part visible in an output of ``width x height`` is computed.

    Returns
    -------
    tuple
        ``(picture, left, top)``; the picture has an alpha channel, transparent around its edges.
    """
    picture_height, picture_width = picture.shape[:2]
    center_x, center_y = left + picture_width / 2, top + picture_height / 2
    if angle % 90 == 0:  # exact: no pixel is blended
        turned = np.rot90(picture, -int(angle // 90))
        return turned, round(center_x - turned.shape[1] / 2), round(center_y - turned.shape[0] / 2)
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    half_width = (picture_width * abs(cos) + picture_height * abs(sin)) / 2 + 1
    half_height = (picture_width * abs(sin) + picture_height * abs(cos)) / 2 + 1
    x0, x1 = max(0, math.floor(center_x - half_width)), min(width, math.ceil(center_x + half_width))
    y0, y1 = max(0, math.floor(center_y - half_height)), min(height, math.ceil(center_y + half_height))
    if x0 >= x1 or y0 >= y1:
        return picture[:0, :0], 0, 0  # entirely outside the output
    # Position in the result of each pixel of the picture (0.5: a coordinate is the middle of a pixel)
    dx, dy = (1 - picture_width) / 2, (1 - picture_height) / 2
    matrix = np.array([[cos, -sin, cos * dx - sin * dy + center_x - 0.5 - x0],
                       [sin, cos, sin * dx + cos * dy + center_y - 0.5 - y0]])
    size = (x1 - x0, y1 - y0)
    alpha = picture[..., 3] if picture.shape[2] == 4 else np.full(picture.shape[:2], 255, dtype=np.uint8)
    colors = cv2.warpAffine(np.ascontiguousarray(picture[..., :3]), matrix, size, flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
    alpha = cv2.warpAffine(np.ascontiguousarray(alpha), matrix, size, flags=cv2.INTER_LINEAR)
    return np.dstack([colors, alpha]), x0, y0


def _paste(frame: np.ndarray, picture: np.ndarray, left: int, top: int) -> None:
    """Draw ``picture`` (RGB or RGBA) on ``frame`` at ``(left, top)``; the parts outside are cut."""
    height, width = frame.shape[:2]
    x0, y0 = max(left, 0), max(top, 0)
    x1, y1 = min(left + picture.shape[1], width), min(top + picture.shape[0], height)
    if x0 >= x1 or y0 >= y1:
        return  # entirely outside the picture
    part = picture[y0 - top:y1 - top, x0 - left:x1 - left]
    if part.shape[2] == 3:
        frame[y0:y1, x0:x1] = part
        return
    alpha = part[..., 3:4].astype(np.float32) / 255
    background = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (part[..., :3] * alpha + background * (1 - alpha)).astype(np.uint8)


def apply_video_effects(picture: np.ndarray, clip: Clip, time: float) -> np.ndarray:
    """Apply the video effects of a clip, in order (unknown effects are ignored).

    For a picture with transparency, the effects change the colours; the effects that move
    the pixels (``Effect.moves_pixels``: blur, bounce, black hole) also move the transparency.
    """
    if picture.shape[2] == 4:
        colors, alpha = np.ascontiguousarray(picture[..., :3]), np.ascontiguousarray(picture[..., 3])
    else:
        colors, alpha = picture, None
    for effect in clip.effects:
        plugin = get_effect(effect.type)
        if plugin is None or plugin.kind != VIDEO:
            continue
        local_time = time - clip.start
        values = plugin.values(effect.params_at(clip.source_time(time)))
        try:
            colors = plugin.apply(colors, local_time, values, clip.duration)
            if alpha is not None and plugin.moves_pixels:
                alpha = plugin.apply(cv2.cvtColor(alpha, cv2.COLOR_GRAY2RGB), local_time, values, clip.duration)[..., 0]
        except Exception:  # a failing effect must not stop the playback or the export
            logger.exception("Effect %s failed", effect.type)
    colors = np.ascontiguousarray(colors, dtype=np.uint8)
    return colors if alpha is None else np.dstack([colors, alpha])


def mix_audio(project: Project, start: int, count: int, store: AudioStore,
              effects: AudioEffectCache | None = None, compute: bool = False) -> np.ndarray:
    """Mix the audio tracks between two sample positions.

    Parameters
    ----------
    project : Project
        Rendered project.
    start : int
        First sample (timeline position x ``SAMPLE_RATE``).
    count : int
        Number of samples.
    store : AudioStore
        Decoded audio of the media.
    effects : AudioEffectCache, optional
        Processed sound of the clips with audio effects or another speed.
    compute : bool
        Compute the processed sound when missing (export). During playback, a clip
        whose processing is not finished yet is played without its effects (or is silent if its
        speed is changed).

    Returns
    -------
    numpy.ndarray
        Float samples in ``[-1, 1]``, shape ``(count, CHANNELS)``.
    """
    output = np.zeros((count, CHANNELS), dtype=np.float32)
    stop = start + count
    for track in project.active_tracks(AUDIO):
        for clip in track.clips:
            if clip.start * SAMPLE_RATE >= stop:
                break  # the clips are sorted
            following = track.transition_after(clip)
            tail = following.transition_duration if following else 0.0  # heard after its end
            clip_start = int(round(clip.start * SAMPLE_RATE))
            clip_stop = clip_start + int(round((clip.duration + tail) * SAMPLE_RATE))
            first, last = max(start, clip_start), min(stop, clip_stop)
            samples = store.get(clip.media_id) if first < last else None
            if samples is None:
                continue
            source_first = int(round(clip.in_point * SAMPLE_RATE)) + first - clip_start
            processed = effects.get(clip, compute, tail) if effects is not None and is_processed(clip) else None
            if processed is None and clip.speed != 1:
                continue  # silent until it is ready: at the wrong speed, it would not match the picture
            if processed is not None:  # the processed sound starts at the beginning of the clip
                samples, source_first = processed, first - clip_start
            chunk = np.asarray(samples[source_first:source_first + last - first])
            if len(chunk) == 0:
                continue
            positions = (np.arange(len(chunk)) + first - clip_start) / SAMPLE_RATE
            gain = gain_envelope(clip, positions)
            if following is not None:
                gain *= _transition_gain(following.transition, 1 - (positions - clip.duration) / tail)
            if track.transition_into(clip) is not None:
                gain *= _transition_gain(clip.transition, positions / clip.transition_duration)
            output[first - start:first - start + len(chunk)] += chunk * gain[:, None]
    np.clip(output, -1.0, 1.0, out=output)
    return output


def _transition_gain(kind: str, progress: np.ndarray) -> np.ndarray:
    """Volume of a clip which arrives, from 0 to 1 (a clip which leaves is the same, reversed)."""
    if kind == BLACK:
        progress = 2 * progress - 1  # the first one is silent before the second one starts
    return np.clip(progress, 0.0, 1.0).astype(np.float32)


def gain_envelope(clip: Clip, positions: np.ndarray) -> np.ndarray:
    """Volume envelope of a clip (volume and fades) at positions inside the clip."""
    gain = np.full(len(positions), clip.volume, dtype=np.float32)
    if clip.fade_in > 0:
        gain *= np.clip(positions / clip.fade_in, 0.0, 1.0)
    if clip.fade_out > 0:
        gain *= np.clip((clip.duration - positions) / clip.fade_out, 0.0, 1.0)
    return gain
