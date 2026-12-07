"""Audio effects, CDC "Pop-up effets" > "Audio".

The audio effects use Spotify's ``pedalboard`` library (``PedalboardEffect``): only
the plugins and their settings are given (``Reverb`` below).

An audio effect receives the whole sound of a clip. As it can take a moment, compute it
in a background thread and keep the result in a cache (sprint S5): the audio callback of
the player only reads the result.
"""

import pedalboard

from edison.effects.base import Param, PedalboardEffect, register


@register
class Reverb(PedalboardEffect):
    """Complete example: a pedalboard plugin with two parameters."""

    type_id = "reverb"
    label = "Réverbération"
    description = "Donne l'impression que le son résonne dans une pièce."
    params = (
        Param("room_size", "Taille de la pièce", 50, 0, 100, suffix=" %"),
        Param("mix", "Mélange", 35, 0, 100, suffix=" %"),
    )

    def plugins(self, values):
        return [pedalboard.Reverb(room_size=values["room_size"] / 100, wet_level=values["mix"] / 100,
                                  dry_level=1 - values["mix"] / 100)]


# TODO(S5) — the other audio effects of the CDC (classes like ``Reverb``):
# * Écho ("echo"):            [pedalboard.Delay(delay_seconds=..., feedback=..., mix=...)]
# * Hauteur ("pitch"):        [pedalboard.PitchShift(semitones=...)]  (aigu / grave, same duration)
# * Fondu entrant / sortant: not a pedalboard plugin: it is stored on the clip
#   (Clip.fade_in, Clip.fade_out) and applied by mix_audio; the pop-up only edits these values.
