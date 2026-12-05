"""Auto light and Shadows."""
import numpy as np

LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


def levels(rgb):
    """Dark and bright points (5th and 97th percentile of brightness), 0..1."""
    lum = rgb @ LUMA / 255
    return float(np.percentile(lum, 5)), float(np.percentile(lum, 97))


def tone(rgb, black, white, shadows=0):
    span = max(0.2 if shadows > 0 else 0.35, white - black)  # floor stops dark frames turning to noise
    gamma = 1 - 0.6 * shadows / 100
    return 255 * np.clip((rgb / 255 - black) / span, 0, 1) ** gamma


def smooth(a):
    """3x3 average of a 2D array."""
    p = np.pad(a, 1, mode="edge")
    return sum(p[j:j + a.shape[0], i:i + a.shape[1]] for j in range(3) for i in range(3)) / 9
