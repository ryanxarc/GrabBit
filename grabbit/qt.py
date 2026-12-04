"""Qt binding shim: PySide6 first, PyQt6 as the fallback. Everything else imports from here.

The code uses fully-qualified Qt6 enums (Qt.AlignmentFlag.AlignCenter, etc.) and explicit ints
wherever Qt wants ints, so it runs unchanged on either binding.
"""
try:
    from PySide6 import QtCore, QtGui, QtNetwork, QtWidgets
    from PySide6.QtCore import Signal

    BINDING = "PySide6"
except ImportError:  # Mint's apt package is python3-pyqt6
    from PyQt6 import QtCore, QtGui, QtNetwork, QtWidgets
    from PyQt6.QtCore import pyqtSignal as Signal

    BINDING = "PyQt6"

Qt = QtCore.Qt

__all__ = ["QtCore", "QtGui", "QtNetwork", "QtWidgets", "Qt", "Signal", "BINDING"]
