"""Old one-color monitors."""
import numpy as np

from .tone import LUMA

SCREENS = {"amber": (255, 184, 28), "green": (56, 255, 106)}


def phosphor(rgb, tube, scanlines=True):
    out = (rgb.astype(np.float32) @ LUMA)[..., None] * (np.array(tube, dtype=np.float32) / 255)
    if scanlines:
        out[3::4] *= 0.78
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)
