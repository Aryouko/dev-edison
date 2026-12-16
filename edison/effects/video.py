"""Video effects, in the order of the CDC ("Pop-up effets" > "Vidéo").

* Effects provided by FFmpeg (``FFmpegEffect``): flou, noir et blanc, saturation,
  correction de couleur, couleurs négatives. Only their options are given.
* Effects written with OpenCV (``VideoEffect``), because no filter does them:
  paillettes, étoile filante, boing boing, trou noir.

Every size is relative to the picture width, so the preview (small pictures) and the
export (full size pictures) look the same.
"""

import math
from functools import lru_cache

import cv2
import numpy as np

from edison.effects.base import FFmpegEffect, Param, VideoEffect, register

COLORS = (("gold", "Or"), ("white", "Blanc"), ("lime", "Citron"), ("purple", "Violet"))
RGB = {"gold": (255, 214, 120), "white": (255, 255, 255), "lime": (225, 248, 37), "purple": (160, 90, 255)}


def _add_light(frame: np.ndarray, light: np.ndarray) -> np.ndarray:
    """Add a light layer (uint8 picture, black = no light) with a soft glow around it."""
    sigma = max(1.0, frame.shape[1] * 0.004)
    glow = cv2.GaussianBlur(light, (0, 0), sigma)
    return cv2.add(frame, cv2.addWeighted(light, 1.0, glow, 1.5, 0))


@register
class Blur(FFmpegEffect):
    type_id = "blur"
    moves_pixels = True
    label = "Flou"
    description = "Adoucit l'image."
    params = (Param("strength", "Intensité", 40, 0, 100, suffix=" %"),)

    def filters(self, values, width, height):
        sigma = values["strength"] / 100 * width * 0.02
        return [("gblur", f"sigma={sigma:.2f}")]


@register
class Sparkles(VideoEffect):
    type_id = "sparkles"
    label = "Paillettes"
    description = "Des paillettes scintillent sur l'image."
    params = (
        Param("density", "Quantité", 40, 5, 150, animated=False),
        Param("size", "Taille", 50, 10, 100, suffix=" %"),
        Param("color", "Couleur", "gold", choices=COLORS),
    )

    def apply(self, frame, t, values, duration):
        height, width = frame.shape[:2]
        rng = np.random.default_rng(2026)  # same sparkles on every frame, only their brightness changes
        count = int(values["density"])
        xs, ys = rng.random(count) * width, rng.random(count) * height
        phases, speeds, sizes = rng.random(count), 0.6 + rng.random(count) * 1.4, 0.5 + rng.random(count)
        brightness = np.clip(np.sin(2 * math.pi * (t * speeds + phases)), 0, 1) ** 2
        color = RGB[values["color"]]
        light = np.zeros((height, width, 3), dtype=np.uint8)
        base = width * 0.018 * values["size"] / 100
        for x, y, size, shine in zip(xs, ys, sizes, brightness):
            if shine < 0.05:
                continue
            radius = base * size * shine
            tone = tuple(float(c * shine) for c in color)
            thickness = max(1, int(radius / 5))
            center = (int(x), int(y))
            cv2.line(light, (int(x - radius), int(y)), (int(x + radius), int(y)), tone, thickness, cv2.LINE_AA)
            cv2.line(light, (int(x), int(y - radius)), (int(x), int(y + radius)), tone, thickness, cv2.LINE_AA)
            cv2.circle(light, center, max(1, int(radius / 3)), tone, -1, cv2.LINE_AA)
        return _add_light(frame, light)


@register
class ShootingStar(VideoEffect):
    type_id = "shooting_star"
    label = "Étoile filante"
    description = "Une étoile traverse l'écran en laissant une traînée."
    params = (
        Param("period", "Durée d'un passage", 2.0, 0.5, 6.0, 0.1, suffix=" s", animated=False),
        Param("direction", "Direction", "ltr", choices=(("ltr", "De gauche à droite"), ("rtl", "De droite à gauche"))),
        Param("color", "Couleur", "white", choices=COLORS),
    )

    TRAIL_SEGMENTS = 24

    def apply(self, frame, t, values, duration):
        height, width = frame.shape[:2]
        progress = (t % values["period"]) / values["period"]
        start, end = np.array([-0.1 * width, 0.12 * height]), np.array([1.1 * width, 0.55 * height])
        if values["direction"] == "rtl":
            start[0], end[0] = width - start[0], width - end[0]
        head = start + (end - start) * progress
        backward = (start - end) / np.linalg.norm(end - start)
        trail = width * 0.28
        color = RGB[values["color"]]
        light = np.zeros((height, width, 3), dtype=np.uint8)
        for index in range(self.TRAIL_SEGMENTS):  # the trail fades and thins out behind the head
            fade = 1 - index / self.TRAIL_SEGMENTS
            first = head + backward * trail * index / self.TRAIL_SEGMENTS
            second = head + backward * trail * (index + 1) / self.TRAIL_SEGMENTS
            thickness = max(1, int(width * 0.006 * fade))
            cv2.line(light, tuple(int(v) for v in first), tuple(int(v) for v in second),
                     tuple(float(c * fade ** 2) for c in color), thickness, cv2.LINE_AA)
        cv2.circle(light, tuple(int(v) for v in head), max(2, int(width * 0.007)), (255, 255, 255), -1, cv2.LINE_AA)
        return _add_light(frame, light)


@register
class Boing(VideoEffect):
    type_id = "boing"
    moves_pixels = True
    label = "Boing boing"
    description = "La caméra zoome en montant puis dézoome en redescendant, comme un rebond."
    params = (
        Param("amplitude", "Amplitude", 15, 2, 40, suffix=" %"),
        Param("frequency", "Rebonds par seconde", 1.5, 0.2, 5.0, 0.1, animated=False),
    )

    def apply(self, frame, t, values, duration):
        height, width = frame.shape[:2]
        wave = math.sin(2 * math.pi * values["frequency"] * t)  # -1 (bas) .. 1 (haut)
        scale = 1 + values["amplitude"] / 100 * (wave + 1) / 2
        # The camera goes up while zooming in; the shift stays inside the zoom margin (no black edge).
        shift = (scale - 1) * height / 2 * wave
        matrix = np.array([[scale, 0, (1 - scale) * width / 2],
                           [0, scale, (1 - scale) * height / 2 + shift]], dtype=np.float32)
        return cv2.warpAffine(frame, matrix, (width, height), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REFLECT)


@register
class BlackAndWhite(FFmpegEffect):
    type_id = "black_and_white"
    label = "Noir et blanc"
    description = "Retire les couleurs."
    params = (Param("strength", "Intensité", 100, 0, 100, suffix=" %"),)

    def filters(self, values, width, height):
        return [("hue", f"s={1 - values['strength'] / 100:.2f}")]  # s = 0: grey, 1: unchanged


@lru_cache(maxsize=4)
def _polar_grid(size: int) -> tuple[np.ndarray, np.ndarray]:
    """Distance to the centre and angle of each pixel of a square (computed once per size)."""
    ys, xs = np.indices((size, size), dtype=np.float32)
    dx, dy = xs - size / 2, ys - size / 2
    return np.hypot(dx, dy), np.arctan2(dy, dx)


@register
class BlackHole(VideoEffect):
    type_id = "black_hole"
    moves_pixels = True
    label = "Effet trou noir"
    description = "L'image tourbillonne et est aspirée vers un trou noir au centre."
    params = (
        Param("strength", "Intensité", 60, 0, 100, suffix=" %"),
        Param("size", "Taille", 60, 10, 100, suffix=" %"),
        Param("speed", "Vitesse de rotation", 0.5, 0.0, 3.0, 0.1, suffix=" tour/s", animated=False),
    )

    def apply(self, frame, t, values, duration):
        height, width = frame.shape[:2]
        radius = max(2, int(values["size"] / 100 * min(width, height) / 2))
        # Only the square around the hole changes: compute it alone (much faster).
        left, top = width // 2 - radius, height // 2 - radius
        distance, angle = _polar_grid(2 * radius)
        closeness = np.clip(1 - distance / radius, 0, 1)  # 1 at the centre, 0 at the edge of the hole
        strength = values["strength"] / 100
        # Twist (stronger near the centre, turning with time) and pull: each pixel shows a point farther away.
        twist = closeness ** 2 * strength * (4 * math.pi) + closeness * 2 * math.pi * values["speed"] * t
        source = distance * (1 + strength * closeness)
        map_x = (width / 2 + source * np.cos(angle + twist)).astype(np.float32)
        map_y = (height / 2 + source * np.sin(angle + twist)).astype(np.float32)
        swirled = cv2.remap(frame, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        # Darkness growing towards the centre, black disk in the middle (event horizon)
        light = np.clip(1 - strength * closeness ** 3 * 1.4, 0, 1)
        result = frame.copy()
        result[top:top + 2 * radius, left:left + 2 * radius] = (swirled * light[..., None]).astype(np.uint8)
        return result


@register
class Saturation(FFmpegEffect):
    type_id = "saturation"
    label = "Saturation"
    description = "Rend les couleurs plus vives ou plus ternes."
    params = (Param("amount", "Saturation", 40, -100, 100, suffix=" %"),)

    def filters(self, values, width, height):
        return [("hue", f"s={1 + values['amount'] / 100:.2f}")]  # s = 0: grey, 1: unchanged, 2: very colourful


@register
class ColorCorrection(FFmpegEffect):
    type_id = "color_correction"
    label = "Correction de couleur"
    description = "Règle la luminosité, le contraste et la température de l'image."
    params = (
        Param("brightness", "Luminosité", 0, -100, 100, suffix=" %"),
        Param("contrast", "Contraste", 0, -100, 100, suffix=" %"),
        Param("temperature", "Température", 0, -100, 100, suffix=" %"),
    )

    def filters(self, values, width, height):
        # ``eq`` (brightness/contrast) is missing from the FFmpeg of PyAV: ``lutrgb`` computes each channel.
        contrast = 1 + values["contrast"] / 100
        brightness = values["brightness"] / 100 * 128
        warmth = values["temperature"] / 100 * 40  # warm = more red, less blue

        def level(shift):
            return f"clip((val-128)*{contrast:.3f}+128+{brightness + shift:.2f},0,255)"

        return [("lutrgb", f"r={level(warmth)}:g={level(0)}:b={level(-warmth)}")]


@register
class Negative(FFmpegEffect):
    type_id = "negative"
    label = "Couleurs négatives"
    description = "Inverse les couleurs de l'image."

    def filters(self, values, width, height):
        return [("negate", "")]
