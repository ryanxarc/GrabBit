"""Screen capture backends: one module per display system, picked once from the session type.

A backend provides NAME, SUPPORTED, grab_screen(screen) and video_input(x, y, w, h, fps, cursor).
"""
import os

from . import wayland, x11


def current(environ=None):
    environ = os.environ if environ is None else environ
    if environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return wayland
    return x11
