"""Settings dialog: folders, video defaults, image/GIF defaults."""
import os

from . import config
from .icons import app_icon
from .qt import QtWidgets, Signal


class SettingsDialog(QtWidgets.QDialog):
    changed = Signal()   # emitted after Save so the library can rescan

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Grabbit settings")
        self.setWindowIcon(app_icon())
        self.resize(560, 460)
        lay = QtWidgets.QVBoxLayout(self)
        tabs = QtWidgets.QTabWidget()
        lay.addWidget(tabs, 1)
        tabs.addTab(self._general_tab(), "General")
        tabs.addTab(self._folders_tab(), "Folders")
        tabs.addTab(self._video_tab(), "Video")
        tabs.addTab(self._image_tab(), "Images && GIF")
        row = QtWidgets.QHBoxLayout()
        reset = QtWidgets.QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        row.addStretch(1)
        bb = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)
        self._load()

    # ------------------------------------------------------------ tabs
    def _general_tab(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        self.autostart = QtWidgets.QCheckBox("Start Grabbit when I log in (waits quietly in the tray)")
        self.stay = QtWidgets.QCheckBox("Keep Grabbit in the tray when I close its windows")
        v.addWidget(self.autostart)
        v.addWidget(self.stay)
        note = QtWidgets.QLabel(
            "Left-click the tray icon to open the control window; right-click for the menu.\n"
            "Bind  grabbit --image  and  grabbit --video  to keys for instant captures.")
        note.setStyleSheet("color: gray;")
        v.addWidget(note)
        v.addStretch(1)
        return w

    def _folders_tab(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.addWidget(QtWidgets.QLabel("<b>Save folder</b> — new captures go here (sorted into year/month):"))
        row = QtWidgets.QHBoxLayout()
        self.lib_edit = QtWidgets.QLineEdit()
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse_lib)
        row.addWidget(self.lib_edit, 1)
        row.addWidget(b)
        v.addLayout(row)
        v.addSpacing(10)
        v.addWidget(QtWidgets.QLabel("<b>Source folders</b> — the library also shows images and videos found in these:"))
        self.extra = QtWidgets.QListWidget()
        v.addWidget(self.extra, 1)
        r2 = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add folder…")
        rem = QtWidgets.QPushButton("Remove")
        add.clicked.connect(self._add_extra)
        rem.clicked.connect(self._remove_extra)
        r2.addWidget(add)
        r2.addWidget(rem)
        r2.addStretch(1)
        v.addLayout(r2)
        v.addWidget(QtWidgets.QLabel("Files in source folders are copied into the save folder before you edit them."))
        return w

    def _video_tab(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self.vfmt = QtWidgets.QComboBox()
        for key, label in (("mp4", "MP4 (H.264) — plays everywhere"), ("mkv", "MKV (H.264) — safest if a recording crashes"),
                           ("webm", "WebM (VP9) — small, web-friendly")):
            self.vfmt.addItem(label, key)
        f.addRow("Format", self.vfmt)
        self.vq = QtWidgets.QComboBox()
        for key, label in (("low", "Small file"), ("medium", "Balanced"), ("high", "High quality")):
            self.vq.addItem(label, key)
        f.addRow("Quality", self.vq)
        self.vfps = QtWidgets.QComboBox()
        for n in (15, 24, 30, 60):
            self.vfps.addItem(f"{n} fps", n)
        f.addRow("Frame rate", self.vfps)
        self.vh = QtWidgets.QComboBox()
        for label, hgt in (("Same as the screen", 0), ("Max 1080p", 1080), ("Max 720p", 720), ("Max 480p", 480)):
            self.vh.addItem(label, hgt)
        f.addRow("Resolution", self.vh)
        self.cd = QtWidgets.QSpinBox()
        self.cd.setRange(0, 10)
        self.cd.setSuffix(" seconds (0 = start right away)")
        f.addRow("Countdown", self.cd)
        self.sys_audio = QtWidgets.QCheckBox("Record system audio by default")
        self.mic = QtWidgets.QCheckBox("Record microphone by default")
        self.cursor = QtWidgets.QCheckBox("Show the mouse cursor")
        for c in (self.sys_audio, self.mic, self.cursor):
            f.addRow(c)
        return w

    def _image_tab(self):
        w = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(w)
        self.ifmt = QtWidgets.QComboBox()
        for key, label in (("png", "PNG — lossless"), ("jpg", "JPG — smaller"), ("webp", "WebP — smaller")):
            self.ifmt.addItem(label, key)
        f.addRow("Screenshot format", self.ifmt)
        self.gfps = QtWidgets.QComboBox()
        for n in (8, 10, 15, 20, 25):
            self.gfps.addItem(f"{n} fps", n)
        f.addRow("GIF frame rate", self.gfps)
        self.gw = QtWidgets.QSpinBox()
        self.gw.setRange(160, 3840)
        self.gw.setSingleStep(80)
        self.gw.setSuffix(" px wide (max)")
        f.addRow("GIF size", self.gw)
        return w

    # ------------------------------------------------------------ load / save
    @staticmethod
    def _select(combo, value):
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)
                return

    def _load(self, defaults=False):
        g = (lambda k: config.DEFAULTS[k]) if defaults else config.get
        self.lib_edit.setText(str(config.default_lib_dir()) if defaults else str(config.lib_dir()))
        self.extra.clear()
        if not defaults:
            for d in config.extra_dirs():
                self.extra.addItem(str(d))
        self.autostart.setChecked(False if defaults else config.autostart_enabled())
        self.stay.setChecked(bool(g("stay_in_tray")))
        self._select(self.vfmt, g("video_format"))
        self._select(self.vq, g("video_quality"))
        self._select(self.vfps, int(g("video_fps")))
        self._select(self.vh, int(g("video_height")))
        self.cd.setValue(int(g("countdown")))
        self.sys_audio.setChecked(bool(g("system_audio")))
        self.mic.setChecked(bool(g("microphone")))
        self.cursor.setChecked(bool(g("cursor")))
        self._select(self.ifmt, g("image_format"))
        self._select(self.gfps, int(g("gif_fps")))
        self.gw.setValue(int(g("gif_width")))

    def _reset(self):
        self._load(defaults=True)

    def _browse_lib(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose the save folder", self.lib_edit.text())
        if d:
            self.lib_edit.setText(d)

    def _add_extra(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Add a source folder", os.path.expanduser("~"))
        if d and not self._extras().count(d):
            self.extra.addItem(d)

    def _remove_extra(self):
        for it in self.extra.selectedItems():
            self.extra.takeItem(self.extra.row(it))

    def _extras(self):
        return [self.extra.item(i).text() for i in range(self.extra.count())]

    def _save(self):
        new_lib = self.lib_edit.text().strip() or str(config.default_lib_dir())
        try:
            os.makedirs(new_lib, exist_ok=True)
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "Grabbit", f"Can't use that save folder:\n{e}")
            return
        old = str(config.lib_dir())
        extras = self._extras()
        if os.path.abspath(old) != os.path.abspath(new_lib) and os.path.isdir(old) and old not in extras:
            extras.append(old)  # keep showing everything saved in the old place
        extras = [d for d in extras if os.path.abspath(d) != os.path.abspath(new_lib)]
        config.put("library_dir", new_lib)
        config.set_extra_dirs(extras)
        config.put("video_format", self.vfmt.currentData())
        config.put("video_quality", self.vq.currentData())
        config.put("video_fps", self.vfps.currentData())
        config.put("video_height", self.vh.currentData())
        config.put("countdown", self.cd.value())
        config.put("system_audio", self.sys_audio.isChecked())
        config.put("microphone", self.mic.isChecked())
        config.put("cursor", self.cursor.isChecked())
        config.put("image_format", self.ifmt.currentData())
        config.put("gif_fps", self.gfps.currentData())
        config.put("gif_width", self.gw.value())
        config.put("stay_in_tray", self.stay.isChecked() or self.autostart.isChecked())
        config.set_autostart(self.autostart.isChecked())
        self.changed.emit()
        self.accept()
