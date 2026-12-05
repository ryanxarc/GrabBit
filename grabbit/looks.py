"""What the retro looks are made of. No NumPy and no Qt here, so menus and saved presets work without either."""

EGA = [
    (0, 0, 0), (0, 0, 170), (0, 170, 0), (0, 170, 170), (170, 0, 0), (170, 0, 170), (170, 85, 0), (170, 170, 170),
    (85, 85, 85), (85, 85, 255), (85, 255, 85), (85, 255, 255), (255, 85, 85), (255, 85, 255), (255, 255, 85),
    (255, 255, 255),
]
COLOR_NAMES = ["black", "blue", "green", "cyan", "red", "magenta", "brown", "light gray", "dark gray", "light blue",
               "light green", "light cyan", "light red", "light magenta", "yellow", "white"]

_PIXELS = {"mode": "pixels", "columns": 160, "outline": 60, "screen": None}
_BARS = {"mode": "bars", "rows": 50, "shadows": 0, "screen": None}
PRESETS = {
    "adventure": {**_PIXELS, "palette": "ega", "shadows": 0},
    "amber": {**_PIXELS, "palette": "mono", "shadows": 20, "screen": "amber"},
    "green": {**_PIXELS, "palette": "mono", "shadows": 20, "screen": "green"},
    "redbars": {**_BARS, "fg": 12, "bg": 1},
    "greenbars": {**_BARS, "fg": 10, "bg": 0},
}

# (name, preset, frame rate for video; 0 = smooth)
BUILTIN = (
    ("Green monitor", "green", 0),
    ("Amber monitor", "amber", 0),
    ("Amber 8-bit game", "amber", 8),
    ("Adventure", "adventure", 0),
    ("Red bars", "redbars", 0),
    ("Green bars", "greenbars", 0),
)
