"""Base classes of the effect plugins and their registry (Factory).

An effect declares its parameters; the settings panel of the effects pop-up is
generated from these declarations. To add an effect, write a subclass decorated
with :func:`register` in ``video.py`` or ``audio.py``: nothing else has to change.

* :class:`FFmpegEffect` / :class:`PedalboardEffect`: the effect exists in a library
  (FFmpeg filters shipped with PyAV, Spotify's pedalboard); only its settings are given.
* :class:`VideoEffect` / :class:`AudioEffect`: the computation is written by hand
  (OpenCV / NumPy), for the effects that no library provides.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from fractions import Fraction

import av
import numpy as np
import pedalboard

VIDEO = "video"
AUDIO = "audio"


@dataclass(frozen=True)
class Param:
    """Declaration of an effect parameter.

    Parameters
    ----------
    name : str
        Key in the saved parameters.
    label : str
        Name shown to the user.
    default : float or str
        Default value.
    minimum, maximum, step : float
        Range of a numeric parameter (slider).
    suffix : str
        Unit shown after the value (" %", " s"...).
    choices : tuple of (str, str)
        ``(value, label)`` pairs: the parameter is a list of choices instead of a number.
    animated : bool
        The parameter can have keyframes. False when a change during the effect would make it
        jump (number of sparkles, speed of a movement...).
    """

    name: str
    label: str
    default: float | str
    minimum: float = 0.0
    maximum: float = 100.0
    step: float = 1.0
    suffix: str = ""
    choices: tuple = field(default_factory=tuple)
    animated: bool = True

    @property
    def can_animate(self) -> bool:
        """True if the parameter can have keyframes."""
        return self.animated and not self.choices

    def clamp(self, value):
        """Return a valid value (the default if ``value`` is unusable)."""
        if self.choices:
            return value if value in {choice for choice, _ in self.choices} else self.default
        try:
            return min(max(float(value), self.minimum), self.maximum)
        except (TypeError, ValueError):
            return self.default


class Effect:
    """Base class of every effect.

    Attributes
    ----------
    type_id : str
        Identifier saved in the project files (never change it).
    label : str
        Name shown to the user.
    description : str
        One sentence shown in the effects pop-up.
    kind : str
        ``VIDEO`` or ``AUDIO``.
    params : tuple of Param
        Settings of the effect.
    moves_pixels : bool
        Video effect moving the pixels (blur, zoom, distortion): on an image with transparency,
        the transparency is transformed the same way.
    """

    type_id = ""
    label = ""
    description = ""
    kind = VIDEO
    params: tuple[Param, ...] = ()
    moves_pixels = False  # True for a video effect that moves the pixels (the transparency moves too)

    def values(self, params: dict) -> dict:
        """Complete saved parameters with the defaults and clamp them to their range."""
        return {param.name: param.clamp(params.get(param.name, param.default)) for param in self.params}

    def defaults(self) -> dict:
        """Default parameters."""
        return {param.name: param.default for param in self.params}


class VideoEffect(Effect):
    """Effect applied to the pictures."""

    kind = VIDEO

    def apply(self, frame: np.ndarray, t: float, values: dict, duration: float) -> np.ndarray:
        """Transform a picture.

        Parameters
        ----------
        frame : numpy.ndarray
            RGB picture ``(height, width, 3)``, uint8. Sizes in the parameters are relative
            to the picture, so the preview and the export give the same result.
        t : float
            Time since the beginning of the clip, in seconds (for animated effects).
        values : dict
            Parameters returned by :meth:`values`.
        duration : float
            Length of the clip, in seconds.

        Returns
        -------
        numpy.ndarray
            Transformed RGB picture of the same size, uint8.
        """
        raise NotImplementedError


class AudioEffect(Effect):
    """Effect applied to the sound of a whole clip."""

    kind = AUDIO

    def process(self, samples: np.ndarray, values: dict, sample_rate: int) -> np.ndarray:
        """Transform the samples of a clip.

        Parameters
        ----------
        samples : numpy.ndarray
            Float samples ``(count, channels)``.
        values : dict
            Parameters returned by :meth:`values`.
        sample_rate : int
            Samples per second.

        Returns
        -------
        numpy.ndarray
            Transformed samples of the same shape.
        """
        raise NotImplementedError


# ------------------------------------------------------------------------------------------
# Effects provided by libraries
# ------------------------------------------------------------------------------------------
_graphs = threading.local()  # filter graphs of each thread (a graph cannot be shared between threads)


class FFmpegEffect(VideoEffect):
    """Video effect made of FFmpeg filters (https://ffmpeg.org/ffmpeg-filters.html).

    A subclass only implements :meth:`filters`. The filters come with PyAV: the list of
    the available ones is ``sorted(av.filter.filters_available)``.
    """

    def filters(self, values: dict, width: int, height: int) -> list[tuple[str, str]]:
        """Return the filters to apply as ``(name, options)``, e.g. ``[("gblur", "sigma=5")]``."""
        raise NotImplementedError

    def apply(self, frame, t, values, duration):
        height, width = frame.shape[:2]
        graph = _filter_graph(tuple(self.filters(values, width, height)), width, height)
        picture = av.VideoFrame.from_ndarray(frame, format="rgb24")
        picture.pts = 0
        graph.push(picture)
        return graph.pull().to_ndarray(format="rgb24")


def _filter_graph(filters: tuple, width: int, height: int) -> av.filter.Graph:
    """Return a ready graph ``picture -> filters -> picture``, kept for the next frames."""
    cache = _graphs.__dict__.setdefault("cache", {})
    key = (filters, width, height)
    if key not in cache:
        if len(cache) > 16:  # the settings changed many times (slider dragged): forget the old graphs
            cache.clear()
        graph = av.filter.Graph()
        node = graph.add_buffer(width=width, height=height, format="rgb24", time_base=Fraction(1, 1000))
        for name, options in filters:
            next_node = graph.add(name, options)
            node.link_to(next_node)
            node = next_node
        node.link_to(graph.add("buffersink"))
        graph.configure()
        cache[key] = graph
    return cache[key]


class PedalboardEffect(AudioEffect):
    """Audio effect made of Spotify's pedalboard plugins (https://spotify.github.io/pedalboard/).

    A subclass only implements :meth:`plugins`.
    """

    def plugins(self, values: dict) -> list:
        """Return the pedalboard plugins to apply, e.g. ``[pedalboard.Reverb(room_size=0.5)]``."""
        raise NotImplementedError

    def process(self, samples, values, sample_rate):
        board = pedalboard.Pedalboard(self.plugins(values))
        # pedalboard works on (channels, samples): transpose there and back
        result = board(np.ascontiguousarray(samples.T, dtype=np.float32), sample_rate).T
        return np.clip(result, -1.0, 1.0).astype(np.float32)


_REGISTRY: dict[str, Effect] = {}


def register(cls):
    """Class decorator adding an effect to the registry."""
    _REGISTRY[cls.type_id] = cls()
    return cls


def get_effect(type_id: str) -> Effect | None:
    """Return the effect of this identifier (None if unknown, e.g. a project made by a newer version)."""
    return _REGISTRY.get(type_id)


def effects_of(kind: str) -> list[Effect]:
    """Return the effects of a kind, in declaration order."""
    return [effect for effect in _REGISTRY.values() if effect.kind == kind]
