"""Wires capture -> editor / recorder together, plus the small launcher window and the tray icon."""
import os
import shutil

from . import config, ipc
from .capture import RegionSelector
from .editor import EditorWindow
from .icons import app_icon
from .library import Library, window_at
from .libraryui import LibraryWindow
from .overlay import RecordBar, RecordingFrame
from .qt import QtCore, QtGui, QtWidgets, Qt
from .settingsui import SettingsDialog
from .videoedit import VideoEditor
from .recorder import GifMaker, Recorder, has_ffmpeg, pulse_sources


class Launcher(QtWidgets.QWidget):
    """The little always-on-top control window (also reachable from the tray icon)."""

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        s = config.settings()
        self.setWindowTitle("Grabbit")
        self.setWindowIcon(app_icon())
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(10)

        row = QtWidgets.QHBoxLayout()
        self.btn_image = QtWidgets.QPushButton("📷  Image")
        self.btn_video = QtWidgets.QPushButton("🎬  Video")
        for b in (self.btn_image, self.btn_video):
            b.setMinimumHeight(46)
            b.setMinimumWidth(120)
            row.addWidget(b)
        lay.addLayout(row)
        self.btn_image.clicked.connect(lambda: ctl.capture_image())
        self.btn_video.clicked.connect(lambda: ctl.capture_video())

        self.sys_audio = QtWidgets.QCheckBox("Record system audio")
        self.mic = QtWidgets.QCheckBox("Record microphone")
        self.cursor = QtWidgets.QCheckBox("Show mouse cursor in video")
        for key, box, default in (
            ("system_audio", self.sys_audio, False),
            ("microphone", self.mic, False),
            ("cursor", self.cursor, True),
        ):
            box.setChecked(s.value(key, default, type=bool))
            box.toggled.connect(lambda on, k=key: config.settings().setValue(k, on))
            lay.addWidget(box)

        row2 = QtWidgets.QHBoxLayout()
        lib_btn = QtWidgets.QPushButton("🗂  Library")
        open_btn = QtWidgets.QPushButton("Open image…")
        set_btn = QtWidgets.QPushButton("⚙  Settings")
        for b in (lib_btn, open_btn, set_btn):
            b.setMinimumHeight(34)
            row2.addWidget(b)
        lay.addLayout(row2)
        lib_btn.clicked.connect(lambda: ctl.show_library())
        open_btn.clicked.connect(lambda: ctl.open_dialog())
        set_btn.clicked.connect(lambda: ctl.show_settings())
        self._boxes = (("system_audio", self.sys_audio), ("microphone", self.mic), ("cursor", self.cursor))

        tip = QtWidgets.QLabel("Tip: bind  grabbit --image  and  grabbit --video  to keys\nin Menu → Keyboard → Shortcuts.")
        tip.setStyleSheet("color: gray; font-size: 11px;")
        lay.addWidget(tip)

    def sync(self):
        """Re-read the checkboxes after the settings dialog changed them."""
        for key, box in self._boxes:
            box.blockSignals(True)
            box.setChecked(config.get(key))
            box.blockSignals(False)

    def closeEvent(self, ev):
        ev.accept()
        QtCore.QTimer.singleShot(0, self.ctl.maybe_quit)  # after we're actually hidden


class VideoDone(QtWidgets.QDialog):
    def __init__(self, path, on_edit=None):
        super().__init__()
        self.path = path
        self.gif = None
        self.setWindowTitle("Recording saved")
        self.setWindowIcon(app_icon())
        mb = os.path.getsize(path) / 1e6
        lay = QtWidgets.QVBoxLayout(self)
        self.info = QtWidgets.QLabel(f"<b>{os.path.basename(path)}</b><br>{mb:.1f} MB  ·  {os.path.dirname(path)}")
        self.info.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.info)

        row = QtWidgets.QHBoxLayout()
        play = QtWidgets.QPushButton("▶  Play")
        folder = QtWidgets.QPushButton("Open folder")
        self.gif_btn = QtWidgets.QPushButton("Make GIF")
        edit = QtWidgets.QPushButton("✎  Edit")
        copy = QtWidgets.QPushButton("Copy path")
        close = QtWidgets.QPushButton("Close")
        for b in (play, edit, folder, self.gif_btn, copy, close):
            row.addWidget(b)
        lay.addLayout(row)

        play.clicked.connect(lambda: self._open(self.path))
        edit.clicked.connect(lambda: on_edit and on_edit(self.path))
        folder.clicked.connect(lambda: self._open(os.path.dirname(self.path)))
        self.gif_btn.clicked.connect(lambda: self._make_gif())
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(self.path))
        close.clicked.connect(lambda: self.close())

    @staticmethod
    def _open(target):
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(target))

    def _make_gif(self):
        self.gif_btn.setEnabled(False)
        self.gif_btn.setText("Making GIF…")
        self.gif = GifMaker(self.path, self, config.get("gif_fps"), config.get("gif_width"))
        self.gif.finished.connect(self._gif_done)
        self.gif.start()

    def _gif_done(self, dst, ok, msg):
        if ok:
            self.gif_btn.setText("GIF saved ✓")
            self.info.setText(self.info.text() + f"<br>GIF: {os.path.basename(dst)}")
        else:
            self.gif_btn.setEnabled(True)
            self.gif_btn.setText("Make GIF")
            QtWidgets.QMessageBox.warning(self, "Grabbit", f"GIF conversion failed:\n{msg}")


class Controller(QtCore.QObject):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.editors = []
        self.selector = None
        self.recorder = None
        self.frame = None
        self.bar = None
        self.dialogs = []
        self._hidden = []
        self._pending = False  # a capture has been requested but its selector isn't up yet
        self._rec_app = ""  # which app the current recording is of
        self.lib = Library()
        self.library_win = None
        self.resident = False  # True: keep running in the tray even when no window is open

        self.launcher = Launcher(self)
        self.tray = self._make_tray()
        self.resident = bool(self.tray is not None and config.get("stay_in_tray"))
        self.ipc = ipc.Server(self)
        self.ipc.command.connect(self.handle)

        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            QtCore.QTimer.singleShot(600, self._wayland_warning)

    # ------------------------------------------------------------ plumbing
    def handle(self, cmd):
        if cmd == "image":
            self.capture_image()
        elif cmd == "video":
            self.capture_video()
        elif cmd == "stop":
            self.stop_recording()
        elif cmd == "show":
            self.show_launcher()
        elif cmd == "library":
            self.show_library()
        elif cmd == "settings":
            self.show_settings()
        elif cmd == "quit":
            self.quit()
        elif cmd.startswith("edit:"):
            self.open_file(cmd[5:])

    def show_launcher(self):
        self.launcher.show()
        self.launcher.raise_()
        self.launcher.activateWindow()

    def show_library(self):
        if self.library_win is None:
            self.library_win = LibraryWindow(self.lib)
            self.library_win.open_editor.connect(self.open_file)
            self.library_win.edit_video.connect(self.edit_video)
            self.library_win.closed.connect(lambda: QtCore.QTimer.singleShot(0, self.maybe_quit))
        self.library_win.show()
        self.library_win.raise_()
        self.library_win.activateWindow()

    def show_settings(self):
        for d in self.dialogs:
            if isinstance(d, SettingsDialog):
                d.raise_()
                d.activateWindow()
                return
        dlg = SettingsDialog()
        dlg.changed.connect(self._settings_changed)
        dlg.finished.connect(lambda _r, d=dlg: self._dialog_closed(d))
        self.dialogs.append(dlg)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _settings_changed(self):
        self.lib.set_roots(config.roots())
        self.lib.set_extra(config.extra_dirs())
        self.resident = bool(self.tray is not None and config.get("stay_in_tray"))
        self.launcher.sync()
        if self._library_visible():
            self.library_win.refresh()

    def edit_video(self, path):
        for ed in self.editors:
            if isinstance(ed, VideoEditor) and ed.path == path:
                ed.raise_()
                ed.activateWindow()
                return
        if not os.path.exists(path):
            return
        if not self.lib.contains(path):  # same rule as images: edit a copy that lives in the library
            ext = os.path.splitext(path)[1].lower().lstrip(".") or "mp4"
            dst = config.new_path("video", ext, "_import")
            try:
                shutil.copy2(path, dst)
                path = dst
            except OSError as e:
                QtWidgets.QMessageBox.warning(None, "Grabbit", f"Couldn't copy it into the library:\n{e}")
                return
            self._refresh_library()
        ed = VideoEditor(path)
        ed.saved.connect(self._on_saved)
        ed.closed.connect(self._editor_closed)
        self.editors.append(ed)
        ed.show()
        ed.raise_()
        ed.activateWindow()

    def _library_visible(self):
        return self.library_win is not None and self.library_win.isVisible()

    def _refresh_library(self):
        if self._library_visible():
            self.library_win.refresh()

    def _make_tray(self):
        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QtWidgets.QSystemTrayIcon(app_icon(), self)
        self.menu = QtWidgets.QMenu()
        for text, fn in (
            ("Show Grabbit", self.show_launcher),
            ("Capture image", self.capture_image),
            ("Record video", self.capture_video),
            ("Open library", self.show_library),
            ("Open image…", self.open_dialog),
            ("Settings…", self.show_settings),
            ("Quit", self.quit),
        ):
            act = self.menu.addAction(text)
            act.triggered.connect(lambda _checked=False, f=fn: f())
        tray.setContextMenu(self.menu)
        tray.activated.connect(self._tray_clicked)
        tray.show()
        return tray

    def _tray_clicked(self, reason):
        if reason == QtWidgets.QSystemTrayIcon.ActivationReason.Trigger:
            self.show_launcher()

    def _wayland_warning(self):
        QtWidgets.QMessageBox.warning(
            self.launcher,
            "Grabbit",
            "You're on a Wayland session, where apps aren't allowed to grab the screen directly, "
            "so captures will come out black.\n\nLog out and pick an X11 session at the login screen "
            "(Linux Mint Cinnamon uses X11 by default).",
        )

    def maybe_quit(self):
        """Exit once nothing is on screen and nothing is in progress (so no stray background process)."""
        if self.resident and self.tray is not None:
            return  # living in the tray
        if (self._busy() or self._pending or self._hidden or self.editors or self.dialogs
                or self.launcher.isVisible() or self._library_visible()):
            return
        self.app.quit()

    def quit(self):
        if self.recorder is not None:
            self.recorder.cancel()
        for ed in list(self.editors):
            if not ed.close():
                return
        self.app.quit()

    # ------------------------------------------------------------ editor
    def open_dialog(self):
        start = config.lib_dir() if config.lib_dir().exists() else os.path.expanduser("~")
        path, _flt = QtWidgets.QFileDialog.getOpenFileName(
            None, "Open image", str(start), "Images (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if path:
            self.open_file(path)

    def open_file(self, path):
        if os.path.splitext(path)[1].lower() in (".mp4", ".mkv", ".webm", ".mov"):
            self.edit_video(path)  # `grabbit --edit some.webm` opens the video editor
            return
        img = QtGui.QImage(path)
        if img.isNull():
            QtWidgets.QMessageBox.warning(None, "Grabbit", f"Couldn't open that as an image:\n{path}")
            return
        if not self.lib.contains(path):
            # Like Snagit: anything from outside is copied into the library first, and the copy is what
            # you edit, so the original file is never touched.
            ext = os.path.splitext(path)[1].lower().lstrip(".") or "png"
            dst = config.new_path("image", ext, "_import")
            try:
                shutil.copy2(path, dst)
                path = dst
            except OSError as e:
                QtWidgets.QMessageBox.warning(None, "Grabbit", f"Couldn't copy it into the library:\n{e}")
            self._refresh_library()
        self._open_editor(img, path)

    def _open_editor(self, image, path):
        ed = EditorWindow(image, path)
        ed.capture_image.connect(self.capture_image)
        ed.capture_video.connect(self.capture_video)
        ed.open_library.connect(self.show_library)
        ed.saved.connect(self._on_saved)
        ed.closed.connect(self._editor_closed)
        self.editors.append(ed)
        ed.show()
        ed.raise_()
        ed.activateWindow()

    def _editor_closed(self, ed):
        if ed in self.editors:
            self.editors.remove(ed)
        QtCore.QTimer.singleShot(0, self.maybe_quit)

    def _on_saved(self, path, src):
        """An edited copy was saved into the library: it inherits the original's app and tags."""
        if src:
            self.lib.copy_meta(src, path)
        self._refresh_library()

    # ------------------------------------------------------------ capture
    def _busy(self):
        return self.selector is not None or self.recorder is not None or self.bar is not None

    def capture_image(self):
        if not self._busy():
            self._begin_capture("image")

    def capture_video(self):
        if self.recorder is not None or self.bar is not None:
            self.stop_recording()  # pressing the video shortcut again stops the recording
            return
        if self.selector is not None:
            return
        if not has_ffmpeg():
            QtWidgets.QMessageBox.warning(None, "Grabbit", "Video needs ffmpeg:\n\nsudo apt install ffmpeg")
            return
        self._begin_capture("video")

    def _begin_capture(self, mode):
        self._pending = True
        windows = [self.launcher] + self.editors + ([self.library_win] if self.library_win else [])
        self._hidden = [w for w in windows if w.isVisible()]
        for w in self._hidden:
            w.hide()
        # give the desktop a moment to repaint without our windows before we freeze it
        QtCore.QTimer.singleShot(250, lambda: self._open_selector(mode))

    def _open_selector(self, mode):
        screen = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos()) or QtGui.QGuiApplication.primaryScreen()
        sel = RegionSelector(screen, mode)
        sel.cancelled.connect(self._capture_cancelled)
        if mode == "image":
            sel.done.connect(self._on_image)
        else:
            sel.done.connect(self._on_video_region)
        self.selector = sel
        self._pending = False
        sel.begin()

    def _restore_windows(self):
        for w in self._hidden:
            w.show()
        self._hidden = []

    def _capture_cancelled(self):
        self.selector = None
        self._restore_windows()
        QtCore.QTimer.singleShot(0, self.maybe_quit)

    def _on_image(self, img, phys, _logical):
        self.selector = None
        path = config.new_path("image")
        img.save(path, None, 92 if path.lower().endswith((".jpg", ".webp")) else -1)
        app, _title = window_at(phys.center().x(), phys.center().y())  # which app was under the box
        if app:
            self.lib.set_app(path, app)
        self._restore_windows()
        self._refresh_library()
        self._open_editor(img, path)

    # ------------------------------------------------------------ video
    def _on_video_region(self, _img, phys, logical):
        self.selector = None
        self._rec_app, _title = window_at(phys.center().x(), phys.center().y())  # before our overlays appear
        screen = QtGui.QGuiApplication.screenAt(logical.center()) or QtGui.QGuiApplication.primaryScreen()
        self.frame = RecordingFrame(logical)
        self.bar = RecordBar()
        self.bar.place(logical, screen.geometry())
        self.bar.stop_clicked.connect(self.stop_recording)
        self.bar.cancel_clicked.connect(self.cancel_recording)
        self.frame.show()
        self.bar.show()
        self.bar.start_countdown(config.get("countdown"), lambda: self._begin_recording(phys))

    def _begin_recording(self, phys):
        out = config.new_path("video")
        s = self.launcher
        sources = pulse_sources(s.sys_audio.isChecked(), s.mic.isChecked())
        self.recorder = Recorder(
            phys, out, fps=config.get("video_fps"), audio_sources=sources, cursor=s.cursor.isChecked(),
            parent=self, container=config.get("video_format"), quality=config.get("video_quality"),
            height=config.get("video_height"),
        )
        self.recorder.finished.connect(self._on_recorded)
        self.recorder.start()

    def stop_recording(self):
        if self.recorder is not None:
            if self.bar is not None:
                self.bar.show_saving()
            self.recorder.stop()
        elif self.bar is not None:  # still in the countdown
            self._teardown_recording_ui()
            self._restore_windows()
            QtCore.QTimer.singleShot(0, self.maybe_quit)

    def cancel_recording(self):
        if self.recorder is not None:
            if self.bar is not None:
                self.bar.show_saving()
            self.recorder.cancel()
        else:
            self.stop_recording()

    def _teardown_recording_ui(self):
        for w in (self.bar, self.frame):
            if w is not None:
                w.hide()
                w.deleteLater()
        self.bar = self.frame = None

    def _on_recorded(self, path, ok, message):
        self._teardown_recording_ui()
        self.recorder = None
        self._restore_windows()
        if ok:
            if self._rec_app:
                self.lib.set_app(path, self._rec_app)
            self._refresh_library()
            dlg = VideoDone(path, self.edit_video)
            dlg.finished.connect(lambda _r, d=dlg: self._dialog_closed(d))
            self.dialogs.append(dlg)
            dlg.show()
            dlg.raise_()
        elif message:
            QtWidgets.QMessageBox.warning(None, "Grabbit", f"Recording failed:\n\n{message}")
        QtCore.QTimer.singleShot(0, self.maybe_quit)

    def _dialog_closed(self, dlg):
        if dlg in self.dialogs:
            self.dialogs.remove(dlg)
        QtCore.QTimer.singleShot(0, self.maybe_quit)
