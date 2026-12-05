"""Dithered pixel art: the 16 DOS colors, or four grays for the one-color monitors."""
import numpy as np

from .tone import LUMA, levels, smooth, tone

EGA = [
    (0, 0, 0), (0, 0, 170), (0, 170, 0), (0, 170, 170), (170, 0, 0), (170, 0, 170), (170, 85, 0), (170, 170, 170),
    (85, 85, 85), (85, 85, 255), (85, 255, 85), (85, 255, 255), (255, 85, 85), (255, 85, 255), (255, 255, 85),
    (255, 255, 255),
]
PALETTES = {"ega": EGA, "mono": [(0, 0, 0), (85, 85, 85), (170, 170, 170), (255, 255, 255)]}
# ordered dither: a fixed pattern, so it holds still between frames
BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32) + 0.5) / 16 - 0.5
SPREAD = {"ega": 70, "mono": 80}
WEIGHT = np.array([2, 4, 3], dtype=np.float32)


def pixelate(rgb, palette="ega", outline=60, shadows=0, light=None):
    """`light` is (black, white); leave it out to measure it from this picture."""
    rgb = rgb.astype(np.float32)
    toned = tone(rgb, *(light or levels(rgb)), shadows)
    h, w = rgb.shape[:2]
    if palette == "mono":  # Outline sharpens edges and texture
        gray = toned @ LUMA
        gray = np.clip(gray + (gray - smooth(gray)) * outline / 100 * 2.5, 0, 255)
        toned = np.repeat(gray[..., None], 3, axis=2)
    dithered = toned + np.tile(BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w, None] * SPREAD[palette]
    colors = np.array(PALETTES[palette], dtype=np.float32)
    best = np.zeros((h, w), dtype=np.intp)
    score = np.full((h, w), np.inf, dtype=np.float32)
    for n, c in enumerate(colors):
        err = ((dithered - c) ** 2) @ WEIGHT
        closer = err < score
        best[closer] = n
        score[closer] = err[closer]
    return colors.astype(np.uint8)[best]
