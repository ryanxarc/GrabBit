"""The Grabbit library: finds your captures, remembers app/tags/sizes, and answers queries.

Pure Python (no Qt) so it can be tested without a display.

Files live on disk as normal files (library/YYYY/MM/...); a small sqlite database next to them
remembers what a file can't say about itself: which app it was captured from, its tags, and its
cached dimensions/duration. Delete the database and you only lose tags and app names.
"""
import hashlib
import os
import re
import sqlite3
import subprocess
import time
from dataclasses import dataclass

from . import config

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
GIF_EXT = {".gif"}
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov"}
STAMP_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})")
RECENT_DAYS = 7
SORT_KEYS = ("name", "size", "date", "modified", "type", "dimensions")


def kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in GIF_EXT:
        return "gif"
    if ext in VIDEO_EXT:
        return "video"
    return None


def created_time(path, mtime):
    """When it was captured: read from the filename stamp if there is one, else the file's mtime."""
    m = STAMP_RE.search(os.path.basename(path))
    if m:
        try:
            y, mo, d, h, mi, s = (int(g) for g in m.groups())
            return time.mktime((y, mo, d, h, mi, s, 0, 0, -1))
        except (ValueError, OverflowError):
            pass
    return mtime


@dataclass
class Item:
    path: str
    kind: str  # image | gif | video
    created: float
    modified: float
    size: int
    app: str = ""
    tags: tuple = ()
    width: int = 0
    height: int = 0
    duration: float = 0.0

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def year(self):
        return time.localtime(self.created).tm_year

    @property
    def month(self):
        return time.localtime(self.created).tm_mon

    @property
    def blob(self):
        return f"{self.name} {self.app} {' '.join(self.tags)}".lower()


def thumb_path(item):
    key = hashlib.sha1(f"{item.path}|{item.modified}|{item.size}".encode()).hexdigest()[:24]
    return str(config.HOME_DIR / ".thumbs" / f"{key}.png")


def _match(item, flt):
    """flt is None (everything) or a tuple like ('kind','image'), ('recent',), ('month', 2026, 11)."""
    if not flt:
        return True
    what = flt[0]
    if what == "kind":
        return item.kind == flt[1]
    if what == "recent":
        return item.created >= time.time() - RECENT_DAYS * 86400
    if what == "year":
        return item.year == flt[1]
    if what == "month":
        return item.year == flt[1] and item.month == flt[2]
    if what == "app":
        return item.app == flt[1]
    if what == "apps":
        return bool(item.app)
    if what == "tag":
        return flt[1] in item.tags
    if what == "tags":
        return bool(item.tags)
    return True


_SORTERS = {
    "name": lambda i: i.name.lower(),
    "size": lambda i: i.size,
    "date": lambda i: i.created,
    "modified": lambda i: i.modified,
    "type": lambda i: (i.kind, i.name.lower()),
    "dimensions": lambda i: i.width * i.height,
}


class Library:
    def __init__(self, db_path=None, roots=None):
        self.set_roots(roots or config.roots())
        self.set_extra([] if roots else config.extra_dirs())
        db_path = str(db_path or (config.HOME_DIR / "library.db"))
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS meta (path TEXT PRIMARY KEY, app TEXT NOT NULL DEFAULT '', "
            "tags TEXT NOT NULL DEFAULT '')"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS info (path TEXT PRIMARY KEY, mtime REAL, w INTEGER, h INTEGER, dur REAL)"
        )
        self.db.commit()
        self.items = []
        self.by_path = {}

    # ---------------------------------------------------------------- files
    def set_roots(self, roots):
        seen = []
        for r in roots:
            rp = os.path.realpath(str(r))
            if rp not in seen:
                seen.append(rp)
        self.roots = seen

    def set_extra(self, dirs):
        """Folders that are only sources: shown in the library, but copied into the save folder to edit."""
        self.extra = [os.path.realpath(str(d)) for d in dirs]

    def contains(self, path):
        """Is this file already inside the library folders?"""
        rp = os.path.realpath(path)
        if any(rp == r or rp.startswith(r + os.sep) for r in self.extra):
            return False  # source folders are scanned, but files in them get copied in before editing
        return any(rp == r or rp.startswith(r + os.sep) for r in self.roots)

    def scan(self):
        meta = {p: (a, t) for p, a, t in self.db.execute("SELECT path, app, tags FROM meta")}
        info = {p: (m, w, h, d) for p, m, w, h, d in self.db.execute("SELECT path, mtime, w, h, dur FROM info")}
        seen, items = set(), []
        for root in self.roots:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for fn in filenames:
                    kind = kind_of(fn)
                    path = os.path.join(dirpath, fn)
                    if kind is None or path in seen:
                        continue
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    seen.add(path)
                    app, tags = meta.get(path, ("", ""))
                    it = Item(
                        path, kind, created_time(path, st.st_mtime), st.st_mtime, st.st_size,
                        app, tuple(t for t in tags.split(",") if t),
                    )
                    cached = info.get(path)
                    if cached and cached[0] is not None and abs(cached[0] - st.st_mtime) < 1e-6:
                        it.width, it.height, it.duration = cached[1] or 0, cached[2] or 0, cached[3] or 0.0
                    items.append(it)
        self.items = items
        self.by_path = {i.path: i for i in items}
        return items

    # ---------------------------------------------------------------- metadata
    def _upsert(self, column, path, value):
        self.db.execute(
            f"INSERT INTO meta(path, {column}) VALUES(?, ?) ON CONFLICT(path) DO UPDATE SET {column}=excluded.{column}",
            (path, value),
        )
        self.db.commit()

    def _tags(self, path):
        row = self.db.execute("SELECT tags FROM meta WHERE path=?", (path,)).fetchone()
        return {t for t in (row[0] if row else "").split(",") if t}

    def _store_tags(self, path, tags):
        self._upsert("tags", path, ",".join(sorted(tags)))
        it = self.by_path.get(path)
        if it:
            it.tags = tuple(sorted(tags))

    def set_app(self, path, app):
        self._upsert("app", path, app)
        it = self.by_path.get(path)
        if it:
            it.app = app

    def add_tag(self, paths, tag):
        tag = tag.strip().lower().replace(",", " ")
        if not tag:
            return
        for p in paths:
            self._store_tags(p, self._tags(p) | {tag})

    def remove_tag(self, paths, tag):
        for p in paths:
            self._store_tags(p, self._tags(p) - {tag})

    def copy_meta(self, src, dst):
        """An edited copy inherits where it came from and how it was tagged."""
        row = self.db.execute("SELECT app, tags FROM meta WHERE path=?", (src,)).fetchone()
        if row:
            self.db.execute(
                "INSERT INTO meta(path, app, tags) VALUES(?, ?, ?) "
                "ON CONFLICT(path) DO UPDATE SET app=excluded.app, tags=excluded.tags",
                (dst, row[0], row[1]),
            )
            self.db.commit()

    def set_info(self, path, width, height, duration):
        it = self.by_path.get(path)
        if it is None:
            return
        it.width, it.height, it.duration = width, height, duration
        self.db.execute(
            "INSERT INTO info(path, mtime, w, h, dur) VALUES(?, ?, ?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
            "mtime=excluded.mtime, w=excluded.w, h=excluded.h, dur=excluded.dur",
            (path, it.modified, width, height, duration),
        )
        self.db.commit()

    def rename(self, old, new):
        """Move the app/tag/size info over to the file's new path (the file itself is already renamed)."""
        for table in ("meta", "info"):
            self.db.execute(f"DELETE FROM {table} WHERE path=?", (new,))
            self.db.execute(f"UPDATE {table} SET path=? WHERE path=?", (new, old))
        self.db.commit()
        it = self.by_path.pop(old, None)
        if it in self.items:
            self.items.remove(it)

    def forget(self, path):
        self.db.execute("DELETE FROM meta WHERE path=?", (path,))
        self.db.execute("DELETE FROM info WHERE path=?", (path,))
        self.db.commit()
        it = self.by_path.pop(path, None)
        if it in self.items:
            self.items.remove(it)

    # ---------------------------------------------------------------- queries
    def query(self, flt=None, text="", sort="date", desc=True):
        items = [i for i in self.items if _match(i, flt)]
        words = text.lower().split()
        if words:
            items = [i for i in items if all(w in i.blob for w in words)]
        return sorted(items, key=_SORTERS.get(sort, _SORTERS["date"]), reverse=desc)

    def summary(self):
        """Counts for the tree on the left."""
        s = {"kinds": {"image": 0, "video": 0, "gif": 0}, "recent": 0, "years": {}, "apps": {}, "tags": {}}
        cutoff = time.time() - RECENT_DAYS * 86400
        for i in self.items:
            s["kinds"][i.kind] += 1
            if i.created >= cutoff:
                s["recent"] += 1
            months = s["years"].setdefault(i.year, {})
            months[i.month] = months.get(i.month, 0) + 1
            if i.app:
                s["apps"][i.app] = s["apps"].get(i.app, 0) + 1
            for t in i.tags:
                s["tags"][t] = s["tags"].get(t, 0) + 1
        return s


# ====================================================================== which app was captured
def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def pretty_app(wm_class):
    name = wm_class.replace("-", " ").replace("_", " ").strip()
    return name[:1].upper() + name[1:] if name else ""


def window_at(x, y):
    """(app name, window title) of the topmost normal window covering desktop point (x, y).

    Best effort via xprop/xwininfo (standard on Mint). Returns ("", "") if anything is missing.
    """
    ids = re.findall(r"0x[0-9a-fA-F]+", _run(["xprop", "-root", "_NET_CLIENT_LIST_STACKING"]))
    for wid in reversed(ids):  # the list is bottom-to-top, so walk it top-down
        geo = _run(["xwininfo", "-id", wid])
        try:
            wx = int(re.search(r"Absolute upper-left X:\s+(-?\d+)", geo).group(1))
            wy = int(re.search(r"Absolute upper-left Y:\s+(-?\d+)", geo).group(1))
            ww = int(re.search(r"Width:\s+(\d+)", geo).group(1))
            wh = int(re.search(r"Height:\s+(\d+)", geo).group(1))
        except AttributeError:
            continue
        if "IsViewable" not in geo or not (wx <= x < wx + ww and wy <= y < wy + wh):
            continue
        props = _run(["xprop", "-id", wid, "WM_CLASS", "_NET_WM_NAME", "WM_NAME"])
        cls = re.search(r'WM_CLASS\(STRING\) = "([^"]*)"(?:, "([^"]*)")?', props)
        title = re.search(r'_NET_WM_NAME\(UTF8_STRING\) = "(.*)"', props) or re.search(
            r'WM_NAME\(\w+\) = "(.*)"', props
        )
        app = pretty_app((cls.group(2) or cls.group(1)) if cls else "")
        if app.lower().startswith("grabbit"):
            continue
        return app, (title.group(1) if title else "")
    return "", ""
