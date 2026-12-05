"""Paths and persisted settings."""
import json
import os
import time
from pathlib import Path

from .qt import QtCore

APP_NAME = "Grabbit"

# Everything lives under one folder: ~/grabbit/{app,library}. Override with GRABBIT_HOME.
HOME_DIR = Path(os.environ.get("GRABBIT_HOME", Path.home() / "grabbit"))
PICTURES_DIR = HOME_DIR / "captures"  # older locations: still shown in the library, no longer written to
VIDEOS_DIR = HOME_DIR / "videos"

DEFAULTS = {
    "library_dir": str(HOME_DIR / "library"),  # where new captures/recordings are saved: <dir>/YYYY/MM/
    "extra_dirs": "[]",  # JSON list of extra folders the library should also show
    "video_format": "mp4",  # mp4 | mkv | webm
    "video_quality": "medium",  # low | medium | high
    "video_fps": 30,
    "video_height": 0,  # 0 = keep the recorded size; otherwise scale down to this height (never up)
    "countdown": 3,  # seconds before recording starts
    "image_format": "png",  # png | jpg | webp
    "gif_fps": 15,
    "gif_width": 960,
    "system_audio": False,
    "microphone": False,
    "cursor": True,
    "stay_in_tray": False,  # keep running in the tray when every window is closed
}


def settings():
    return QtCore.QSettings("grabbit", "grabbit")


def get(key):
    default = DEFAULTS[key]
    return settings().value(key, default, type=type(default))


def put(key, value):
    settings().setValue(key, value)


def reset_all():
    s = settings()
    for key in DEFAULTS:
        s.remove(key)


def default_lib_dir():
    return Path(DEFAULTS["library_dir"])


def lib_dir():
    return Path(get("library_dir") or DEFAULTS["library_dir"])


def extra_dirs():
    try:
        dirs = json.loads(get("extra_dirs"))
    except ValueError:
        return []
    return [d for d in dirs if isinstance(d, str) and d]


def set_extra_dirs(dirs):
    put("extra_dirs", json.dumps(list(dirs)))


def roots():
    """Every folder the library scans: the save folder, your extra folders, and the older default folders."""
    out = []
    for d in [lib_dir(), *extra_dirs(), PICTURES_DIR, VIDEOS_DIR]:
        if str(d) not in out:
            out.append(str(d))
    return out


def stamp():
    return time.strftime("%Y-%m-%d_%H-%M-%S")


def new_path(kind, ext=None, suffix=""):
    """A fresh, unused, timestamped path in the library (folders are created as needed)."""
    ext = (ext or get("image_format" if kind == "image" else "video_format")).lstrip(".")
    now = time.localtime()
    folder = lib_dir() / time.strftime("%Y", now) / time.strftime("%m", now)
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{kind}_{stamp()}{suffix}"
    path = folder / f"{base}.{ext}"
    n = 1
    while path.exists():
        path = folder / f"{base}-{n}.{ext}"
        n += 1
    return str(path)


# ---------------------------------------------------------------- start at login
def autostart_path():
    app_id = os.environ.get("FLATPAK_ID")
    if app_id:  # the desktop reads the real ~/.config, not the sandbox's private one
        return Path.home() / ".config" / "autostart" / f"{app_id}.desktop"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "autostart" / "grabbit.desktop"


def autostart_enabled():
    return autostart_path().exists()


def set_autostart(on):
    """Add/remove the login entry that starts Grabbit quietly in the tray."""
    path = autostart_path()
    if not on:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    launcher = Path(__file__).resolve().parent.parent / "bin" / "grabbit"
    app_id = os.environ.get("FLATPAK_ID")
    start = f"flatpak run {app_id}" if app_id else f'"{launcher}"'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "[Desktop Entry]\nType=Application\nName=Grabbit\nComment=Screenshot, annotate and screen-record\n"
        f'Exec={start} --tray\nIcon=camera-photo\nTerminal=false\n'
        "X-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=4\n"
    )
