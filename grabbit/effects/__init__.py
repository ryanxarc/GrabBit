"""Retro picture effects. Pure NumPy on RGB arrays (height, width, 3), no Qt, so the image editor,
the video exporter and the command line can all share them."""
from .pixel import pixelate
from .screens import SCREENS, phosphor

PRESETS = {
    "adventure": {"palette": "ega", "columns": 160, "outline": 60, "shadows": 0, "screen": None},
    "amber": {"palette": "mono", "columns": 160, "outline": 60, "shadows": 20, "screen": "amber"},
    "green": {"palette": "mono", "columns": 160, "outline": 60, "shadows": 20, "screen": "green"},
}


def output_size(width, height, columns):
    """(w, h) of the small picture the effect works on."""
    w = columns * 2
    return w, max(1, round(w * height / width))


def apply(small, preset):
    """Run a preset on a frame already scaled to output_size(); returns the picture 4x larger."""
    p = PRESETS[preset]
    big = pixelate(small, p["palette"], p["outline"], p["shadows"]).repeat(4, axis=0).repeat(4, axis=1)
    return phosphor(big, SCREENS[p["screen"]]) if p["screen"] else big
