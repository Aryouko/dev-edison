"""Audio effects, in the order of the CDC ("Pop-up effets" > "Audio").

Reverberation, echo and pitch come from Spotify's pedalboard (``PedalboardEffect``).
An audio effect processes the whole sound of a clip at once (a reverberation or an
echo needs what came before); the result is kept in a cache
(see :mod:`edison.render.audio_effects`).
"""

import pedalboard

from edison.effects.base import AudioEffect, Param, PedalboardEffect, register

FADE = "fade"  # stored as the fade_in / fade_out of the clip, not in its effect list


@register
class Reverb(PedalboardEffect):
    type_id = "reverb"
    label = "Réverbération"
    description = "Donne l'impression que le son résonne dans une pièce."
    params = (
        Param("size", "Taille de la pièce", 1.5, 0.2, 4.0, 0.1, suffix=" s"),
        Param("mix", "Mélange", 35, 0, 100, suffix=" %"),
    )

    def plugins(self, values):
        mix = values["mix"] / 100
        return [pedalboard.Reverb(room_size=values["size"] / 4.0, wet_level=mix, dry_level=1 - mix)]


@register
class Echo(PedalboardEffect):
    type_id = "echo"
    label = "Écho"
    description = "Répète le son avec un léger retard."
    params = (
        Param("delay", "Retard", 0.35, 0.05, 1.5, 0.05, suffix=" s"),
        Param("feedback", "Répétitions", 45, 0, 90, suffix=" %"),
        Param("mix", "Mélange", 50, 0, 100, suffix=" %"),
    )

    def plugins(self, values):
        return [pedalboard.Delay(delay_seconds=values["delay"], feedback=values["feedback"] / 100,
                                 mix=values["mix"] / 100)]


@register
class Pitch(PedalboardEffect):
    type_id = "pitch"
    label = "Hauteur (aigu / grave)"
    description = "Rend la voix plus aiguë ou plus grave sans changer la durée."
    params = (Param("semitones", "Demi-tons", 5, -12, 12),)

    def plugins(self, values):
        return [pedalboard.PitchShift(semitones=values["semitones"])]


@register
class Fade(AudioEffect):
    """Fade in / fade out. Its values are stored on the clip (``fade_in``, ``fade_out``)."""

    type_id = FADE
    label = "Fondu entrant / sortant"
    description = "Le son apparaît et disparaît progressivement (0 s désactive le fondu)."
    params = (
        Param("fade_in", "Fondu entrant", 1.0, 0.0, 10.0, 0.1, suffix=" s"),
        Param("fade_out", "Fondu sortant", 1.0, 0.0, 10.0, 0.1, suffix=" s"),
    )

    def process(self, samples, values, sample_rate):
        return samples  # applied by the mixer through the clip fades
