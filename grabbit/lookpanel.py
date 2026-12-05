"""The retro effect controls, in separate modules: presets, picture, bars, screen and motion.
Both the picture editor and the video editor use this."""
from .looks import COLOR_NAMES, EGA
from .presets import Store
from .qt import QtCore, QtGui, QtWidgets, Qt, Signal

# (module title, [(setting, label, choices or (low, high), tooltip)])
MODULES = (
    ("Picture", (
        ("columns", "Detail", (40, 240), "Right: smaller blocks and a finer picture. Left: chunkier."),
        ("outline", "Outline", (0, 100), "Sharpens edges and texture on the green and amber monitors."),
        ("shadows", "Shadows", (0, 100), "Brings out what's hiding in the dark parts."),
    )),
    ("DOS bars", (
        ("rows", "Bar rows", [("25 (chunky)", 25), ("50", 50), ("100 (fine)", 100)], "How many rows of bars."),
        ("fg", "Bar color", [(n, i) for i, n in enumerate(COLOR_NAMES)], "Color of the bars."),
        ("bg", "Background", [(n, i) for i, n in enumerate(COLOR_NAMES)], "Color behind the bars."),
    )),
    ("Screen", (
        ("screen", "Monitor", [("full color", None), ("amber", "amber"), ("green", "green")],
         "Show it on an old one-color monitor, with scanlines."),
    )),
)
RATES = [("smooth", 0), ("15", 15), ("12", 12), ("8 (old game)", 8), ("5 (struggling PC)", 5), ("3 (slideshow)", 3)]
MOTION = ("Motion", (("fps", "Frame rate", RATES, "Lower numbers give the jerky motion of an old game."),))


class LookPanel(QtWidgets.QWidget):
    changed = Signal(object, int)  # effect settings (None = original picture), frame rate

    def __init__(self, video=False, parent=None):
        super().__init__(parent)
        self.video = video
        self.fx, self.fps, self.name = None, 0, None
        self.store = Store()
        self.presets = []
        self._loading = False
        self.setMinimumWidth(260)
        main = QtWidgets.QVBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)

        card = QtWidgets.QGroupBox("Presets")
        lay = QtWidgets.QVBoxLayout(card)
        self.grid = QtWidgets.QGridLayout()
        self.grid.setSpacing(6)
        lay.addLayout(self.grid)
        row = QtWidgets.QHBoxLayout()
        self.save_btn = QtWidgets.QPushButton("Save as mine…")
        self.save_btn.setToolTip("Keep the current settings as your own preset.")
        self.save_btn.clicked.connect(lambda: self._save())
        self.delete_btn = QtWidgets.QPushButton("Delete")
        self.delete_btn.setToolTip("Remove the selected preset of yours. Built-in ones stay.")
        self.delete_btn.clicked.connect(lambda: self._delete())
        row.addWidget(self.save_btn)
        row.addWidget(self.delete_btn)
        lay.addLayout(row)
        main.addWidget(card)

        self.rows, self.cards = {}, []
        for title, items in (*MODULES, *((MOTION,) if video else ())):
            card = QtWidgets.QGroupBox(title)
            lay = QtWidgets.QVBoxLayout(card)
            keys = []
            for key, label, spec, tip in items:
                keys.append(key)
                self._row(lay, key, label, spec, tip)
            self.cards.append((card, keys))
            main.addWidget(card)
        main.addStretch(1)
        self.refresh()

    # ---------------------------------------------------------------- building
    def _row(self, parent, key, label, spec, tip):
        box = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 2)
        lay.setSpacing(3)
        head = QtWidgets.QHBoxLayout()
        head.addWidget(QtWidgets.QLabel(label))
        head.addStretch(1)
        number = QtWidgets.QLabel()
        head.addWidget(number)
        lay.addLayout(head)
        if isinstance(spec, tuple):
            w = QtWidgets.QSlider(Qt.Orientation.Horizontal)
            w.setRange(*spec)
            w.valueChanged.connect(lambda v, k=key: self._set(k, v))
        else:
            w = QtWidgets.QComboBox()
            for text, value in spec:
                w.addItem(text, value)
                if key in ("fg", "bg"):
                    swatch = QtGui.QPixmap(14, 14)
                    swatch.fill(QtGui.QColor(*EGA[value]))
                    w.setItemIcon(w.count() - 1, QtGui.QIcon(swatch))
            w.currentIndexChanged.connect(lambda _i, k=key, c=w: self._set(k, c.currentData()))
        lay.addWidget(w)
        box.setToolTip(tip)
        w.setToolTip(tip)
        parent.addWidget(box)
        self.rows[key] = (box, w, number, spec)

    def refresh(self):
        """Re-read the presets and redraw the buttons."""
        self.presets = self.store.all()
        while self.grid.count():
            old = self.grid.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        self.chips = {}
        for i, preset in enumerate([None, *self.presets]):
            name = preset.name if preset else None
            chip = QtWidgets.QPushButton(name or "Original")
            chip.setObjectName("chip")
            chip.setCheckable(True)
            if preset is None:
                chip.setToolTip("No effect: the real picture.")
            else:
                chip.setToolTip("Built-in preset." if preset.builtin else "One of yours.")
            chip.clicked.connect(lambda _c=False, p=preset: self._pick(p))
            self.grid.addWidget(chip, i // 2, i % 2)
            self.chips[name] = chip
        self._show()

    def showEvent(self, ev):
        super().showEvent(ev)
        QtCore.QTimer.singleShot(0, self.refresh)  # the other editor may have saved one

    # ---------------------------------------------------------------- state
    def load(self, fx, fps=None):
        """Show these settings without reporting them back as a change."""
        self.fx = dict(fx) if fx else None
        if fps is not None:
            self.fps = fps
        if self.fx is None:
            self.name = None
        elif not self._matches(self.name):
            self.name = next((p.name for p in self.presets if self._matches(p.name)), None)
        self._show()

    def _matches(self, name):
        return any(p.name == name and p.fx == self.fx and (not self.video or p.fps == self.fps)
                   for p in self.presets)

    def _show(self):
        self._loading = True
        for name, chip in self.chips.items():
            chip.setChecked(name == self.name and (name is not None or self.fx is None))
        for card, keys in self.cards:
            any_used = False
            for key in keys:
                box, w, number, spec = self.rows[key]
                used = self.fx is not None and (key == "fps" or key in self.fx)
                if key == "outline":
                    used = used and self.fx.get("palette") == "mono"
                box.setVisible(used)
                if not used:
                    continue
                any_used = True
                value = self.fps if key == "fps" else self.fx[key]
                if isinstance(spec, tuple):
                    w.setValue(value)
                    number.setText(str(value))
                else:
                    w.setCurrentIndex(next((i for i, (_t, v) in enumerate(spec) if v == value), 0))
            card.setVisible(any_used)
        self.save_btn.setEnabled(self.fx is not None)
        self.delete_btn.setEnabled(any(p.name == self.name and not p.builtin for p in self.presets))
        self._loading = False

    # ---------------------------------------------------------------- actions
    def _pick(self, preset):
        if preset is None:
            self.fx, self.name = None, None
        else:
            self.fx, self.name = dict(preset.fx), preset.name
            if self.video:
                self.fps = preset.fps
        self._show()
        self.changed.emit(dict(self.fx) if self.fx else None, self.fps)

    def _set(self, key, value):
        if self._loading or self.fx is None:
            return
        if key == "fps":
            self.fps = value
        else:
            self.fx[key] = value
        # keep your own preset selected while you tweak it, so Delete and Save still point at it
        if not any(p.name == self.name and not p.builtin for p in self.presets):
            self.name = None
        self._show()
        self.changed.emit(dict(self.fx), self.fps)

    def _save(self):
        if self.fx is None:
            return
        mine = next((p.name for p in self.presets if p.name == self.name and not p.builtin), "")
        name, ok = QtWidgets.QInputDialog.getText(
            self, "Save preset", "Name for this preset:", QtWidgets.QLineEdit.EchoMode.Normal, mine)
        if not ok:
            return
        try:
            self.name = self.store.save(name, self.fx, self.fps)
        except ValueError as err:
            QtWidgets.QMessageBox.warning(self, "Grabbit", str(err))
            return
        self.refresh()

    def _delete(self):
        if self.name is None:
            return
        buttons = QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(self, "Grabbit", f"Delete your preset “{self.name}”?") != buttons.Yes:
            return
        self.store.delete(self.name)
        self.name = None
        self.refresh()
