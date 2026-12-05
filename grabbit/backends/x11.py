"""X11 capture: Qt for stills, ffmpeg's x11grab for video."""
import os

NAME = "x11"
SUPPORTED = True


def grab_screen(screen):
    return screen.grabWindow(0)


def display_name():
    display = os.environ.get("DISPLAY", ":0")
    if "." not in display.split(":")[-1]:
        display += ".0"
    return display


def video_input(x, y, w, h, fps, cursor=True, display=None):
    """ffmpeg input arguments for a region of the desktop (physical pixels)."""
    return [
        "-thread_queue_size", "512", "-f", "x11grab", "-framerate", str(fps),
        "-draw_mouse", "1" if cursor else "0",
        "-video_size", f"{w}x{h}", "-i", f"{display or display_name()}+{x},{y}",
    ]
