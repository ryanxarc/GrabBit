"""Wayland capture. Not written yet: it will go through xdg-desktop-portal (stills) and PipeWire (video).

Until then it behaves exactly as Grabbit always has on Wayland: the app warns, and captures use the
X11 calls, which come out black there.
"""
from .x11 import grab_screen, video_input  # noqa: F401

NAME = "wayland"
SUPPORTED = False
