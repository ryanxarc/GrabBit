"""Looks you can pick with one click: the built-in ones, plus your own, kept in the library's SQLite file."""
import json
import sqlite3
from contextlib import closing

from .looks import BUILTIN, PRESETS


class Preset:
    def __init__(self, name, fx, fps, builtin):
        self.name, self.fx, self.fps, self.builtin = name, fx, fps, builtin


class Store:
    def __init__(self, path=None):
        if path is None:
            from . import config

            config.HOME_DIR.mkdir(parents=True, exist_ok=True)
            path = config.HOME_DIR / "library.db"
        self.path = str(path)
        self._run("CREATE TABLE IF NOT EXISTS presets (name TEXT PRIMARY KEY, data TEXT NOT NULL)")

    def _run(self, sql, args=()):
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                return db.execute(sql, args).fetchall()

    def all(self):
        out = [Preset(name, dict(PRESETS[key]), fps, True) for name, key, fps in BUILTIN]
        for name, data in self._run("SELECT name, data FROM presets ORDER BY name COLLATE NOCASE"):
            try:
                saved = json.loads(data)
                base = PRESETS["redbars" if saved["fx"]["mode"] == "bars" else "amber"]
                out.append(Preset(name, {**base, **saved["fx"]}, int(saved.get("fps", 0)), False))
            except (ValueError, KeyError, TypeError):
                continue  # a damaged row shouldn't take the others with it
        return out

    def save(self, name, fx, fps=0):
        """Add your own preset, or overwrite one of yours with the same name."""
        name = name.strip()
        if not name:
            raise ValueError("Give it a name.")
        if name.lower() in {n.lower() for n, _k, _f in BUILTIN} | {"original"}:
            raise ValueError("That name belongs to a built-in preset. Pick another.")
        self._run("INSERT OR REPLACE INTO presets (name, data) VALUES (?, ?)",
                  (name, json.dumps({"fx": fx, "fps": fps})))
        return name

    def delete(self, name):
        self._run("DELETE FROM presets WHERE name = ?", (name,))
