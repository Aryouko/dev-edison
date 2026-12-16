"""Cache of the sound of clips with audio effects or another speed.

A reverberation or an echo depends on what came before, so it cannot be
computed block by block in the audio callback. The whole sound of the clip
is processed once, in a background thread, and kept here.
"""

import json
import threading
from collections import OrderedDict

import numpy as np
import pedalboard

from edison.config import SAMPLE_RATE
from edison.effects import AUDIO, get_effect
from edison.media.audio import AudioStore
from edison.model.project import Clip, Project


def audio_effects(clip: Clip) -> list:
    """Return ``[(plugin, values)]`` for the known audio effects of a clip."""
    result = []
    for effect in clip.effects:
        plugin = get_effect(effect.type)
        if plugin is not None and plugin.kind == AUDIO:
            result.append((plugin, plugin.values(effect.params)))
    return result


def is_processed(clip: Clip) -> bool:
    """Return True if the sound of a clip is not simply the one of its file."""
    return clip.speed != 1 or bool(audio_effects(clip))


class AudioEffectCache:
    """Processed sound of the clips having audio effects.

    Parameters
    ----------
    store : AudioStore
        Decoded audio of the media.
    """

    MAX_ENTRIES = 24

    def __init__(self, store: AudioStore):
        self._store = store
        self._results: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _key(clip: Clip, tail: float) -> tuple:
        effects = tuple((e.type, json.dumps(e.params, sort_keys=True)) for e in clip.effects)
        return clip.media_id, round(clip.in_point, 4), round(clip.duration + tail, 4), clip.speed, effects

    def get(self, clip: Clip, compute: bool = False, tail: float = 0.0) -> np.ndarray | None:
        """Return the processed sound of a clip.

        Parameters
        ----------
        clip : Clip
            Audio clip with effects.
        compute : bool
            Compute it now if it is not ready (never in the audio callback: too slow).
        tail : float
            Seconds still heard after the end of the clip (transition).

        Returns
        -------
        numpy.ndarray or None
            Samples of the whole clip, or None if not computed yet.
        """
        key = self._key(clip, tail)
        with self._lock:
            if key in self._results:
                self._results.move_to_end(key)
                return self._results[key]
        if not compute:
            return None
        result = self._compute(clip, tail)
        if result is not None:
            with self._lock:
                self._results[key] = result
                while len(self._results) > self.MAX_ENTRIES:
                    self._results.popitem(last=False)
        return result

    def prepare(self, project: Project) -> None:
        """Compute the sound of every clip which needs it (blocking)."""
        for track, clip in project.iter_clips():
            if track.kind == AUDIO and is_processed(clip):
                following = track.transition_after(clip)
                self.get(clip, compute=True, tail=following.transition_duration if following else 0.0)

    def clear(self) -> None:
        """Forget every result (when the project is closed)."""
        with self._lock:
            self._results.clear()

    def _compute(self, clip: Clip, tail: float) -> np.ndarray | None:
        source = self._store.get(clip.media_id)
        if source is None:
            return None
        start = int(round(clip.in_point * SAMPLE_RATE))
        count = int(round((clip.duration + tail) * SAMPLE_RATE))
        samples = np.array(source[start:start + round(count * clip.speed)], dtype=np.float32)
        if clip.speed != 1 and len(samples):  # changes the length but not the pitch
            samples = pedalboard.time_stretch(samples.T.copy(), SAMPLE_RATE, stretch_factor=clip.speed).T[:count]
        for plugin, values in audio_effects(clip):
            samples = plugin.process(samples, values, SAMPLE_RATE)
        return np.clip(samples, -1.0, 1.0).astype(np.float32)
