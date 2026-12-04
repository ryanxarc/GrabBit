"""On-screen furniture while recording: a red border around the region and a small control bar.

Both sit just OUTSIDE the recorded region, so they don't show up in the video.
"""
from .qt import QtCore, QtGui, QtWidgets, Qt, Signal

PAD = 3  # border thickness, drawn outside the region

_OVERLAY_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.X11BypassWindowManagerHint
)


class RecordingFrame(QtWidgets.QWidget):
    def __init__(self, region):
        super().__init__()
        self.setWindowFlags(_OVERLAY_FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setGeometry(region.adjusted(-PAD, -PAD, PAD, PAD))

    def paintEvent(self, _event):
        p = QtGui.QPainter(self)
        pen = QtGui.QPen(QtGui.QColor("#ff453a"), PAD)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        half = PAD / 2.0
        p.drawRect(QtCore.QRectF(half, half, self.width() - PAD, self.height() - PAD))


class RecordBar(QtWidgets.QFrame):
    stop_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("bar")
        self.setWindowFlags(_OVERLAY_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(
            "QFrame#bar { background: rgba(28,28,30,240); border-radius: 12px; }"
            "QLabel { color: white; font-size: 14px; }"
            "QPushButton { border: 0; border-radius: 8px; padding: 6px 12px; color: white; background: #3a3a3c; }"
            "QPushButton:hover { background: #4a4a4d; }"
            "QPushButton#stop { background: #ff453a; font-weight: 600; }"
            "QPushButton#stop:hover { background: #ff6259; }"
        )
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 8, 8)
        lay.setSpacing(10)
        self.dot = QtWidgets.QLabel("●")
        self.dot.setStyleSheet("color: #ff453a;")
        self.label = QtWidgets.QLabel("")
        self.label.setMinimumWidth(110)
        self.stop_btn = QtWidgets.QPushButton("■  Stop")
        self.stop_btn.setObjectName("stop")
        self.cancel_btn = QtWidgets.QPushButton("✕")
        self.cancel_btn.setToolTip("Discard this recording")
        for w in (self.dot, self.label, self.stop_btn, self.cancel_btn):
            lay.addWidget(w)
        self.stop_btn.clicked.connect(lambda: self.stop_clicked.emit())
        self.cancel_btn.clicked.connect(lambda: self.cancel_clicked.emit())

        self._tick = QtCore.QTimer(self)
        self._tick.timeout.connect(self._on_tick)
        self._clock = QtCore.QElapsedTimer()
        self._count = 0
        self._on_go = None

    def place(self, region, screen_geo):
        """Move the bar below the region, or above it, or (no room) inside it."""
        self.adjustSize()
        w, h = self.width(), self.height()
        x = region.center().x() - w // 2
        y = region.bottom() + PAD + 10
        if y + h > screen_geo.bottom():
            y = region.top() - PAD - h - 10
        if y < screen_geo.top():
            y = region.bottom() - h - 12
        x = max(screen_geo.left() + 4, min(x, screen_geo.right() - w - 4))
        self.move(x, y)

    def start_countdown(self, seconds, on_go):
        self._count = seconds
        self._on_go = on_go
        if seconds <= 0:  # no countdown: go straight to recording
            self._count = 1
            self._on_tick()
            return
        self.dot.hide()
        self.label.setText(f"Starting in {self._count}…")
        self._tick.start(1000)

    def _on_tick(self):
        if self._count > 0:
            self._count -= 1
            if self._count > 0:
                self.label.setText(f"Starting in {self._count}…")
                return
            self._tick.stop()
            self.dot.show()
            self._clock.start()
            self._tick.start(250)
            if self._on_go:
                self._on_go()
            self._on_go = None
        secs = self._clock.elapsed() // 1000
        self.label.setText(f"{secs // 60:02d}:{secs % 60:02d}")
        self.dot.setVisible(not (secs % 2 == 1 and self._clock.elapsed() % 1000 > 500))

    def show_saving(self):
        self._tick.stop()
        self.dot.hide()
        self.label.setText("Saving…")
        self.stop_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
