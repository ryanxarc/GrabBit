"""Run an effect on a QImage; the result is the same size, so annotations stay where they are."""
import numpy as np

from ..qt import QtCore, QtGui, Qt
from . import PRESETS, apply, output_size


def apply_to_image(image, preset):
    w, h = output_size(image.width(), image.height(), PRESETS[preset]["columns"])
    small = image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QtGui.QImage.Format.Format_RGB888)
    bits = small.constBits()
    if hasattr(bits, "setsize"):  # PyQt6 hands back a bare pointer
        bits.setsize(small.sizeInBytes())
    rows = np.frombuffer(bits, np.uint8, small.sizeInBytes()).reshape(h, small.bytesPerLine())
    out = apply(rows[:, :w * 3].reshape(h, w, 3), preset)
    oh, ow = out.shape[:2]
    big = QtGui.QImage(out.tobytes(), ow, oh, ow * 3, QtGui.QImage.Format.Format_RGB888).copy()
    big = big.scaled(QtCore.QSize(image.width(), image.height()), Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.FastTransformation)
    return big.convertToFormat(QtGui.QImage.Format.Format_ARGB32)
