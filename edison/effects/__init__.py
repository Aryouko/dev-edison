"""Effect plugins. Importing this package registers every effect of ``video.py`` and ``audio.py``."""

from edison.effects import audio, video  # imported to register the effects
from edison.effects.base import (AUDIO, VIDEO, AudioEffect, Effect, FFmpegEffect, Param, PedalboardEffect,
                                 VideoEffect, effects_of, get_effect)

__all__ = ["audio", "video", "AUDIO", "VIDEO", "AudioEffect", "Effect", "FFmpegEffect", "Param",
           "PedalboardEffect", "VideoEffect", "effects_of", "get_effect"]
