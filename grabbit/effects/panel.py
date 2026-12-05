"""The side panel with the sliders for whichever effect is on."""
from ..qt import QtWidgets, Qt, Signal
from . import COLOR_NAMES, EGA

SLIDERS = (
    ("columns", "Detail", 40, 240, "More to the right: smaller blocks, finer picture."),
    ("outline", "Outline", 0, 100, "Sharpens edges and texture on the green and amber monitors."),
    ("shadows", "Shadows", 0, 100, "Brings out what's hiding in the dark parts."),
)
CHOICES = (
    ("rows", "Bar rows", [("25 (chunky)", 25), ("50", 50), ("100 (fine)", 100)], "How many rows of bars."),
    ("fg", "Bar color", [(n, i) for i, n in enumerate(COLOR_NAMES)], "Color of the bars."),
    ("bg", "Background", [(n, i) for i, n in enumerate(COLOR_NAMES)], "Color behind the bars."),
    ("screen", "Screen", [("full color", None), ("amber", "amber"), ("green", "green")], "Old one-color monitor."),
)


class EffectControls(QtWidgets.QWidget):
    changed = Signal(object)  # the new settings

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = None
        self._loading = False
        self.setMinimumWidth(230)
        form = QtWidgets.QVBoxLayout(self)
        self.rows = {}
        for key, label, lo, hi, tip in SLIDERS:
            w = QtWidgets.QSlider(Qt.Orientation.Horizontal)
            w.setRange(lo, hi)
            number = self._row(form, key, label, tip, w)
            w.valueChanged.connect(lambda v, k=key, n=number: self._set(k, v, n))
        for key, label, items, tip in CHOICES:
            w = QtWidgets.QComboBox()
            for text, value in items:
                w.addItem(text, value)
                if key in ("fg", "bg"):
                    from ..qt import QtGui

                    swatch = QtGui.QPixmap(14, 14)
                    swatch.fill(QtGui.QColor(*EGA[value]))
                    w.setItemIcon(w.count() - 1, QtGui.QIcon(swatch))
            self._row(form, key, label, tip, w)
            w.currentIndexChanged.connect(lambda _i, k=key, box=w: self._set(k, box.currentData()))
        form.addStretch(1)

    def _row(self, form, key, label, tip, widget):
        box = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 6)
        title = QtWidgets.QLabel(label)
        number = QtWidgets.QLabel()
        head = QtWidgets.QHBoxLayout()
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(number)
        lay.addLayout(head)
        lay.addWidget(widget)
        box.setToolTip(tip)
        widget.setToolTip(tip)
        form.addWidget(box)
        self.rows[key] = (box, widget, number)
        return number

    def load(self, values):
        """Show these settings without reporting them back as a change."""
        self._loading = True
        self.values = dict(values)
        for key, (box, widget, number) in self.rows.items():
            used = key in values and not (key == "outline" and values.get("palette") != "mono")
            box.setVisible(used)
            if not used:
                continue
            if isinstance(widget, QtWidgets.QSlider):
                widget.setValue(values[key])
                number.setText(str(values[key]))
            else:
                widget.setCurrentIndex(next(i for i in range(widget.count()) if widget.itemData(i) == values[key]))
        self._loading = False

    def _set(self, key, value, number=None):
        if number is not None:
            number.setText(str(value))
        if self._loading or self.values is None:
            return
        self.values[key] = value
        self.changed.emit(dict(self.values))


class EffectPanel(QtWidgets.QDockWidget):
    """The same controls docked at the side of the picture editor."""

    def __init__(self, parent=None):
        super().__init__("Adjust effect", parent)
        self.setFeatures(QtWidgets.QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.controls = EffectControls()
        self.changed = self.controls.changed
        self.load = self.controls.load
        self.setWidget(self.controls)

    @property
    def values(self):
        return self.controls.values
