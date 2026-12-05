"""Retro picture effects. Pure NumPy on RGB arrays (height, width, 3), no Qt, so the image editor,
the video exporter and the command line can all share them."""
from ..looks import COLOR_NAMES, EGA, PRESETS
from .bars import bars
from .pixel import pixelate
from .screens import SCREENS, phosphor


def settings(effect):
    """A preset name, or a settings dict of your own, as a dict."""
    return dict(PRESETS[effect] if isinstance(effect, str) else effect)


def output_size(width, height, effect):
    """(w, h) of the small picture the effect works on."""
    s = settings(effect)
    if s["mode"] == "bars":
        return max(1, round(s["rows"] * 2 * width / height)), s["rows"] * 2
    w = s["columns"] * 2
    return w, max(1, round(w * height / width))


def apply(small, effect, light=None):
    """Run an effect on a frame already scaled to output_size(); returns the finished, bigger picture."""
    s = settings(effect)
    if s["mode"] == "bars":
        big = bars(small, s["fg"], s["bg"], s["shadows"], light)
    else:
        big = pixelate(small, s["palette"], s["outline"], s["shadows"], light).repeat(4, axis=0).repeat(4, axis=1)
    return phosphor(big, SCREENS[s["screen"]]) if s["screen"] else big
