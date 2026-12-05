"""DOS bars: two colors only, and the brighter the cell, the wider its vertical bar."""
import numpy as np

from .pixel import EGA
from .tone import LUMA, levels, tone

COLOR_NAMES = ["black", "blue", "green", "cyan", "red", "magenta", "brown", "light gray", "dark gray", "light blue",
               "light green", "light cyan", "light red", "light magenta", "yellow", "white"]
CELL = 8  # a cell is 8 wide; each half of it is 8 tall


def bars(rgb, fg=12, bg=1, shadows=0, light=None):
    """`rgb` holds one pixel per half cell; fg and bg are numbers into the 16 DOS colors."""
    rgb = rgb.astype(np.float32)
    lum = tone((rgb @ LUMA)[..., None], *(light or levels(rgb)), shadows)[..., 0]
    widths = np.floor(lum / 255 * CELL + 0.5).repeat(CELL, axis=0).repeat(CELL, axis=1)
    on = np.tile(np.arange(CELL), rgb.shape[1]) < widths
    return np.array([EGA[bg], EGA[fg]], dtype=np.uint8)[on.astype(np.intp)]
