"""One flat, dark look for the whole app."""
from .qt import QtGui, QtWidgets

QSS = """
QGroupBox { background: #1c1c1f; border: 1px solid #2e2e33; border-radius: 8px;
            margin-top: 20px; padding: 8px 6px 6px 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 4px; top: 2px; color: #ffb81c; font-weight: 600; }
QPushButton { background: #2a2a2f; border: 1px solid #3a3a41; border-radius: 6px; padding: 5px 10px; }
QPushButton:hover { background: #34343a; border-color: #55555e; }
QPushButton:pressed { background: #202024; }
QPushButton:disabled { color: #6a6a70; background: #222226; }
QPushButton#chip:checked { background: #ffb81c; border-color: #ffb81c; color: #141414; font-weight: 600; }
QToolTip { background: #26262b; color: #eeeeee; border: 1px solid #ffb81c; padding: 5px; }
"""


def apply(app):
    app.setStyle("Fusion")
    pal = QtGui.QPalette()
    role = QtGui.QPalette.ColorRole
    for name, color in (("Window", "#141416"), ("WindowText", "#dddddd"), ("Base", "#1c1c1f"),
                        ("AlternateBase", "#232327"), ("Text", "#dddddd"), ("Button", "#2a2a2f"),
                        ("ButtonText", "#dddddd"), ("Highlight", "#ffb81c"), ("HighlightedText", "#141414"),
                        ("ToolTipBase", "#26262b"), ("ToolTipText", "#eeeeee"), ("PlaceholderText", "#808086"),
                        ("Link", "#ffb81c")):
        pal.setColor(getattr(role, name), QtGui.QColor(color))
    for name in ("Text", "ButtonText", "WindowText"):
        pal.setColor(QtGui.QPalette.ColorGroup.Disabled, getattr(role, name), QtGui.QColor("#6a6a70"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
