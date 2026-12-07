"""Video effects, CDC "Pop-up effets" > "Vidéo".

Two kinds of effects:
* ``FFmpegEffect``: the effect is an FFmpeg filter, only its options are given (``Negative`` below).
* ``VideoEffect``: the computation is written with OpenCV / NumPy, for the effects no filter provides.

Performance: the preview calls the effects for every frame (~30 per second): keep the
pictures in uint8 and prefer OpenCV functions to float NumPy computations.
"""

from edison.effects.base import FFmpegEffect, register


@register
class Negative(FFmpegEffect):
    """Complete example: an FFmpeg filter, without parameter."""

    type_id = "negative"
    label = "Couleurs négatives"
    description = "Inverse les couleurs de l'image."

    def filters(self, values):
        return [("negate", "")]


# TODO(S5) — the other video effects of the CDC.
#
# With an FFmpeg filter (class like ``Negative``, options built from the ``Param`` values):
# * Flou ("blur"):                  [("gblur", f"sigma={...}")], sigma proportional to the picture width
# * Noir et blanc ("black_and_white"): [("hue", "s=0")]
# * Saturation ("saturation"):      [("hue", f"s={...}")]  (s=1: unchanged, 0: grey, 2: very colourful)
# * Correction de couleur ("color_correction"):
#       [("exposure", f"exposure={...}"), ("colortemperature", f"temperature={...}")]
#       for the contrast: ("colorcontrast", ...) or ("lutrgb", ...)
#   ``eq`` (brightness/contrast) is NOT in the FFmpeg of PyAV; list of the filters available:
#   ``sorted(av.filter.filters_available)``.
#
# Without a ready-made filter (class ``VideoEffect``, computation in ``apply`` with OpenCV):
# * Paillettes ("sparkles"): small bright crosses at fixed random positions
#   (np.random.default_rng(seed)) whose brightness blinks with t; draw them on a black
#   layer (cv2.line, cv2.circle), blur the layer for a glow, add it with cv2.add.
# * Étoile filante ("shooting_star"): a head moving across the screen during a period,
#   followed by a trail that fades out (several cv2.line of decreasing brightness).
# * Boing boing ("boing"): the camera zooms in while going up and zooms out while going
#   down: wave = sin(2π f t); scale = 1 + amplitude * (wave + 1) / 2; vertical shift
#   = (scale - 1) * height / 2 * wave; apply with cv2.warpAffine.
# * Effet trou noir ("black_hole"): to define (cv2.remap with a spiral distortion?).
