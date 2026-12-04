"""The library browser: a tree on the left, thumbnails on the right."""
import calendar
import json
import os
import subprocess

from .icons import app_icon
from .library import thumb_path
from .qt import QtCore, QtGui, QtWidgets, Qt, Signal

THUMB = 240  # long edge of cached thumbnails
ICON = QtCore.QSize(210, 132)
GRID = QtCore.QSize(236, 178)
ROLE = Qt.ItemDataRole.UserRole

SORTS = (
    ("name", "Name"), ("size", "Size"), ("date", "Date"),
    ("modified", "Modified"), ("type", "Type"), ("dimensions", "Dimensions"),
)
DESC_FIRST = {"size", "date", "modified", "dimensions"}  # sensible starting direction per column


# ====================================================================== thumbnails (background threads)
def _duration_by_scanning(path):
    """Some files (e.g. Playwright's .webm recordings) have no duration in the header; read it off the packets."""
    try:
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-c", "copy", "-f", "null", "-",
             "-progress", "pipe:1", "-nostats"],
            capture_output=True, text=True, timeout=120,
        ).stdout
        last = 0.0
        for ln in out.splitlines():
            if ln.startswith("out_time_us="):
                try:
                    last = max(last, int(ln.split("=")[1]) / 1e6)
                except ValueError:
                    pass
        return last
    except (OSError, subprocess.SubprocessError):
        return 0.0


def probe_video(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height:format=duration", "-of", "json", path],
            capture_output=True, text=True, timeout=20,
        ).stdout
        data = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0, 0, 0.0
    st = (data.get("streams") or [{}])[0]
    try:
        dur = float(data.get("format", {}).get("duration") or 0)
    except ValueError:
        dur = 0.0
    if dur <= 0:
        dur = _duration_by_scanning(path)
    return int(st.get("width") or 0), int(st.get("height") or 0), dur


def video_frame(path, cache, duration):
    t = "0.5" if duration < 3 else "1.0"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", t, "-i", path, "-frames:v", "1",
             "-vf", f"scale={THUMB}:-2", cache],
            capture_output=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return QtGui.QImage()
    return QtGui.QImage(cache)


class ThumbSignals(QtCore.QObject):
    done = Signal(str, QtGui.QImage, int, int, float)  # path, thumbnail, width, height, duration


class ThumbJob(QtCore.QRunnable):
    def __init__(self, item, signals):
        super().__init__()
        self.item, self.signals = item, signals

    def run(self):
        it = self.item
        w = h = 0
        dur = 0.0
        img = QtGui.QImage()
        cache = thumb_path(it)
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            if it.kind == "video":
                w, h, dur = probe_video(it.path)
                img = QtGui.QImage(cache) if os.path.exists(cache) else video_frame(it.path, cache, dur)
            else:
                reader = QtGui.QImageReader(it.path)
                size = reader.size()
                w, h = size.width(), size.height()
                if os.path.exists(cache):
                    img = QtGui.QImage(cache)
                else:
                    reader.setAutoTransform(True)
                    if size.isValid():
                        reader.setScaledSize(size.scaled(THUMB, THUMB, Qt.AspectRatioMode.KeepAspectRatio))
                    img = reader.read()
                    if not img.isNull():
                        img.save(cache, "PNG")
        except Exception:  # a bad file must never take the browser down
            pass
        self.signals.done.emit(it.path, img, w, h, dur)


# ====================================================================== the window
class LibraryWindow(QtWidgets.QMainWindow):
    open_editor = Signal(str)
    edit_video = Signal(str)
    closed = Signal()

    def __init__(self, lib):
        super().__init__()
        self.lib = lib
        self.flt = None
        self.flt_key = "all"
        self.flt_name = "All captures"
        self.sort_key = "date"
        self.desc = True
        self.rows = {}
        self.setWindowTitle("Grabbit Library")
        self.setWindowIcon(app_icon())
        self.resize(1280, 800)

        self.signals = ThumbSignals()
        self.signals.done.connect(self._on_thumb)
        self.pool = QtCore.QThreadPool(self)
        self.pool.setMaxThreadCount(4)

        # ---- left: tree
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setMinimumWidth(210)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(lambda cur, _prev: self._on_tree(cur))

        # ---- right: heading + search + sort + thumbnails
        right = QtWidgets.QWidget()
        box = QtWidgets.QVBoxLayout(right)
        box.setContentsMargins(10, 8, 10, 4)
        top = QtWidgets.QHBoxLayout()
        self.heading = QtWidgets.QLabel()
        self.heading.setStyleSheet("font-size: 20px; font-weight: 600;")
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Type to search")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(260)
        self.search.textChanged.connect(lambda _t: self._populate())
        top.addWidget(self.heading, 1)
        top.addWidget(self.search)
        box.addLayout(top)

        sortbar = QtWidgets.QHBoxLayout()
        sortbar.addWidget(QtWidgets.QLabel("Sort by"))
        self.sort_btns = {}
        for key, label in SORTS:
            b = QtWidgets.QToolButton()
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.clicked.connect(lambda _c=False, k=key: self._on_sort(k))
            sortbar.addWidget(b)
            self.sort_btns[key] = (b, label)
        sortbar.addStretch(1)
        box.addLayout(sortbar)

        self.list = QtWidgets.QListWidget()
        self.list.setViewMode(QtWidgets.QListView.ViewMode.IconMode)
        self.list.setIconSize(ICON)
        self.list.setGridSize(GRID)
        self.list.setResizeMode(QtWidgets.QListView.ResizeMode.Adjust)
        self.list.setMovement(QtWidgets.QListView.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemActivated.connect(lambda li: self._open([li.data(ROLE)]))
        box.addWidget(self.list, 1)

        split = QtWidgets.QSplitter()
        split.addWidget(self.tree)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([250, 1030])
        self.setCentralWidget(split)
        self.status = self.statusBar()

        refresh = QtGui.QAction(self)
        refresh.setShortcut(QtGui.QKeySequence("F5"))
        refresh.triggered.connect(lambda _c=False: self.refresh())
        self.addAction(refresh)
        find = QtGui.QAction(self)
        find.setShortcut(QtGui.QKeySequence("Ctrl+F"))
        find.triggered.connect(lambda _c=False: self.search.setFocus())
        self.addAction(find)
        rename = QtGui.QAction(self)
        rename.setShortcut(QtGui.QKeySequence("F2"))
        rename.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        rename.triggered.connect(lambda _c=False: (lambda p: p and len(p) == 1 and self._rename(p[0]))(self._selected()))
        self.list.addAction(rename)
        delete = QtGui.QAction(self)
        delete.setShortcut(QtGui.QKeySequence("Delete"))
        delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)  # only while the thumbnails have focus
        delete.triggered.connect(lambda _c=False: self._delete(self._selected()))
        self.list.addAction(delete)

        self._update_sort_buttons()

    # ---------------------------------------------------------------- refreshing
    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()

    def closeEvent(self, ev):
        ev.accept()
        self.closed.emit()

    def refresh(self):
        self.lib.scan()
        self._build_tree()
        self._populate()

    def _build_tree(self):
        s = self.lib.summary()
        self.tree.blockSignals(True)
        self.tree.clear()

        def node(parent, text, count, key):
            it = QtWidgets.QTreeWidgetItem(parent if parent is not None else self.tree)
            it.setText(0, text)
            it.setText(1, "" if count is None else str(count))
            it.setData(0, ROLE, key)
            return it

        node(None, "All captures", len(self.lib.items), "all")
        node(None, "Images", s["kinds"]["image"], "kind:image")
        node(None, "Videos", s["kinds"]["video"], "kind:video")
        node(None, "Animated GIFs", s["kinds"]["gif"], "kind:gif")
        node(None, "Recent captures", s["recent"], "recent")
        for year in sorted(s["years"], reverse=True):
            months = s["years"][year]
            y = node(None, str(year), sum(months.values()), f"year:{year}")
            for m in sorted(months, reverse=True):
                node(y, calendar.month_name[m], months[m], f"month:{year}:{m}")
        if s["apps"]:
            parent = node(None, "Applications", sum(s["apps"].values()), "apps")
            for name in sorted(s["apps"], key=str.lower):
                node(parent, name, s["apps"][name], f"app:{name}")
            parent.setExpanded(True)
        if s["tags"]:
            parent = node(None, "Tags", len(s["tags"]), "tags")
            for name in sorted(s["tags"]):
                node(parent, name, s["tags"][name], f"tag:{name}")
            parent.setExpanded(True)

        # keep the selection you had; fall back to "All captures"
        target = None
        it = QtWidgets.QTreeWidgetItemIterator(self.tree)
        while it.value():
            node_ = it.value()
            if node_.data(0, ROLE) == self.flt_key:
                target = node_
                break
            it += 1
        if target is None:
            target = self.tree.topLevelItem(0)
            self.flt_key, self.flt, self.flt_name = "all", None, "All captures"
        self.tree.setCurrentItem(target)
        name = target.text(0)
        if self.flt_key.startswith("month:") and target.parent() is not None:
            name = f"{name} {target.parent().text(0)}"
        self.flt_name = name
        self.tree.blockSignals(False)

    @staticmethod
    def _parse_key(key):
        parts = key.split(":")
        if parts[0] in ("year", "month"):
            return (parts[0],) + tuple(int(p) for p in parts[1:])
        if parts[0] in ("kind", "app", "tag"):
            return (parts[0], ":".join(parts[1:]))
        if parts[0] in ("recent", "apps", "tags"):
            return (parts[0],)
        return None

    def _on_tree(self, cur):
        if cur is None:
            return
        self.flt_key = cur.data(0, ROLE)
        self.flt = self._parse_key(self.flt_key)
        parent = cur.parent()
        self.flt_name = cur.text(0)
        if self.flt_key.startswith("month:") and parent is not None:
            self.flt_name = f"{cur.text(0)} {parent.text(0)}"
        self._populate()

    # ---------------------------------------------------------------- sorting
    def _on_sort(self, key):
        if key == self.sort_key:
            self.desc = not self.desc
        else:
            self.sort_key = key
            self.desc = key in DESC_FIRST
        self._update_sort_buttons()
        self._populate()

    def _update_sort_buttons(self):
        for key, (btn, label) in self.sort_btns.items():
            active = key == self.sort_key
            btn.setChecked(active)
            btn.setText(label + ((" ▼" if self.desc else " ▲") if active else ""))

    # ---------------------------------------------------------------- the grid
    def _populate(self):
        items = self.lib.query(self.flt, self.search.text(), self.sort_key, self.desc)
        self.list.clear()
        self.rows = {}
        self.heading.setText(self.flt_name)
        for it in items:
            li = QtWidgets.QListWidgetItem(self._placeholder(), it.name)
            li.setData(ROLE, it.path)
            li.setToolTip(self._tooltip(it))
            self.list.addItem(li)
            self.rows[it.path] = li
            self._load_thumb(it, li)
        total = sum(i.size for i in items)
        self.status.showMessage(f"{len(items)} items  ·  {total / 1e6:.1f} MB")

    @staticmethod
    def _tooltip(it):
        lines = [it.path]
        if it.width:
            lines.append(f"{it.width} × {it.height}")
        if it.app:
            lines.append(f"From: {it.app}")
        if it.tags:
            lines.append("Tags: " + ", ".join(it.tags))
        return "\n".join(lines)

    @staticmethod
    def _placeholder():
        pm = QtGui.QPixmap(ICON)
        pm.fill(QtGui.QColor(60, 62, 68))
        return QtGui.QIcon(pm)

    def _load_thumb(self, it, li):
        cache = thumb_path(it)
        if it.width and os.path.exists(cache):  # seen before: instant
            img = QtGui.QImage(cache)
            if not img.isNull():
                li.setIcon(self._icon(img, it))
                return
        self.pool.start(ThumbJob(it, self.signals))

    def _on_thumb(self, path, img, w, h, dur):
        it = self.lib.by_path.get(path)
        li = self.rows.get(path)
        if it is None:
            return
        if w or dur:
            self.lib.set_info(path, w, h, dur)
        if li is not None and not img.isNull():
            li.setIcon(self._icon(img, it))
            li.setToolTip(self._tooltip(it))

    def _icon(self, img, it):
        canvas = QtGui.QPixmap(ICON)
        canvas.fill(QtGui.QColor(35, 36, 40))
        p = QtGui.QPainter(canvas)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        pm = QtGui.QPixmap.fromImage(img).scaled(
            ICON, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        x, y = (ICON.width() - pm.width()) // 2, (ICON.height() - pm.height()) // 2
        p.drawPixmap(x, y, pm)
        rect = QtCore.QRectF(x, y, pm.width(), pm.height())
        if it.kind == "video" and it.duration:
            secs = int(round(it.duration))
            self._badge(p, rect, f"{secs // 60:02d}:{secs % 60:02d}")
        elif it.kind == "gif":
            self._badge(p, rect, "GIF")
        p.end()
        return QtGui.QIcon(canvas)

    @staticmethod
    def _badge(p, rect, text):
        fm = p.fontMetrics()
        w, h = fm.horizontalAdvance(text) + 12, fm.height() + 4
        box = QtCore.QRectF(rect.right() - w - 5, rect.bottom() - h - 5, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(0, 0, 0, 200))
        p.drawRoundedRect(box, 5, 5)
        p.setPen(QtGui.QColor("white"))
        p.drawText(box, text, QtGui.QTextOption(Qt.AlignmentFlag.AlignCenter))

    # ---------------------------------------------------------------- actions
    def _selected(self):
        return [li.data(ROLE) for li in self.list.selectedItems()]

    def _open(self, paths):
        if not paths:
            return
        it = self.lib.by_path.get(paths[0])
        if it is not None and it.kind == "image":
            self.open_editor.emit(paths[0])
        else:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(paths[0]))

    def _menu(self, pos):
        paths = self._selected()
        if not paths:
            return
        it = self.lib.by_path.get(paths[0])
        if it is None:
            return
        menu = QtWidgets.QMenu(self)
        n = len(paths)
        menu.addAction("Edit" if it.kind == "image" else "Play / open").triggered.connect(
            lambda _c=False: self._open(paths))
        if it.kind == "video":
            menu.addAction("Edit video (banner, trim)…").triggered.connect(
                lambda _c=False: self.edit_video.emit(paths[0]))
        if it.kind in ("image", "gif"):
            menu.addAction("Copy image").triggered.connect(lambda _c=False: self._copy_image(paths[0]))
        menu.addAction("Show in folder").triggered.connect(
            lambda _c=False: QtGui.QDesktopServices.openUrl(
                QtCore.QUrl.fromLocalFile(os.path.dirname(paths[0]))))
        menu.addSeparator()
        menu.addAction("Add tag…").triggered.connect(lambda _c=False: self._add_tag(paths))
        tags = sorted({t for p in paths if p in self.lib.by_path for t in self.lib.by_path[p].tags})
        if tags:
            sub = menu.addMenu("Remove tag")
            for t in tags:
                sub.addAction(t).triggered.connect(lambda _c=False, t=t: self._remove_tag(paths, t))
        if n == 1:
            menu.addAction("Rename…").triggered.connect(lambda _c=False: self._rename(paths[0]))
        menu.addSeparator()
        label = "Move to trash" if n == 1 else f"Move {n} items to trash"
        menu.addAction(label).triggered.connect(lambda _c=False: self._delete(paths))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def _copy_image(self, path):
        img = QtGui.QImage(path)
        if not img.isNull():
            QtWidgets.QApplication.clipboard().setImage(img)
            self.status.showMessage("Copied to clipboard.", 3000)

    def _add_tag(self, paths):
        tag, ok = QtWidgets.QInputDialog.getText(self, "Add tag", "Tag:")
        if ok and tag.strip():
            self.lib.add_tag(paths, tag)
            self._build_tree()
            self._populate()

    def _remove_tag(self, paths, tag):
        self.lib.remove_tag(paths, tag)
        self._build_tree()
        self._populate()

    def _rename(self, path):
        if not path:
            return
        folder, fname = os.path.split(path)
        stem, ext = os.path.splitext(fname)
        text, ok = QtWidgets.QInputDialog.getText(self, "Rename", f"New name (the {ext} stays):", text=stem)
        text = text.strip().replace("/", "-") if ok else ""
        if not text or text == stem:
            return
        new = os.path.join(folder, text + ext)
        if os.path.exists(new):
            QtWidgets.QMessageBox.warning(self, "Grabbit", "There's already a file with that name.")
            return
        try:
            os.rename(path, new)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "Grabbit", f"Couldn't rename it:\n{e}")
            return
        self.lib.rename(path, new)
        self.refresh()

    def _delete(self, paths):
        if not paths:
            return
        B = QtWidgets.QMessageBox.StandardButton
        what = os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} items"
        if QtWidgets.QMessageBox.question(
            self, "Grabbit", f"Move {what} to the trash?", B.Yes | B.Cancel, B.Cancel
        ) != B.Yes:
            return
        failed = 0
        for p in paths:
            res = QtCore.QFile.moveToTrash(p)
            ok = res[0] if isinstance(res, tuple) else res  # PySide6 may hand back (bool, trashPath)
            if ok:
                self.lib.forget(p)
            else:
                failed += 1
        if failed:
            QtWidgets.QMessageBox.warning(self, "Grabbit", f"Couldn't move {failed} file(s) to the trash.")
        self._build_tree()
        self._populate()
