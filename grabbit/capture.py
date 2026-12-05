"""Full-screen region picker.

Freezes the screen, lets you drag a box, and hands back the pixels. In image mode the capture
happens the moment you let go of the mouse. In video mode the box stays adjustable (drag to move,
drag edges to resize) until you hit Record / Enter.
"""
from . import backends
from .qt import QtCore, QtGui, QtWidgets, Qt, Signal

GRAB = 8  # px reach of the edge/corner handles

_CURSORS = {
    "l": Qt.CursorShape.SizeHorCursor,
    "r": Qt.CursorShape.SizeHorCursor,
    "t": Qt.CursorShape.SizeVerCursor,
    "b": Qt.CursorShape.SizeVerCursor,
    "lt": Qt.CursorShape.SizeFDiagCursor,
    "rb": Qt.CursorShape.SizeFDiagCursor,
    "rt": Qt.CursorShape.SizeBDiagCursor,
    "lb": Qt.CursorShape.SizeBDiagCursor,
    "move": Qt.CursorShape.SizeAllCursor,
}


class RegionSelector(QtWidgets.QWidget):
    # image (physical pixels), rect in physical desktop px (for ffmpeg), rect in logical desktop px
    done = Signal(QtGui.QImage, QtCore.QRect, QtCore.QRect)
    cancelled = Signal()

    def __init__(self, screen, mode="image"):
        super().__init__()
        self.mode = mode
        self.target = screen
        self.shot = backends.current().grab_screen(screen)  # grab BEFORE we show ourselves
        geo = screen.geometry()
        self.dpr = self.shot.width() / max(1, geo.width())
        self.sel = QtCore.QRect()
        self.state = "idle"  # idle | drawing | adjusting | moving | resizing
        self.anchor = QtCore.QPoint()
        self.edges = ""
        self.grab_off = QtCore.QPoint()
        self.bar = None

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setGeometry(geo)
        if mode == "video":
            self._build_bar()

    # ---------------------------------------------------------------- setup
    def begin(self):
        self.setScreen(self.target)
        self.setGeometry(self.target.geometry())
        self.showFullScreen()
        self.activateWindow()
        self.raise_()
        self.setFocus()

    def _build_bar(self):
        bar = QtWidgets.QFrame(self)
        bar.setObjectName("bar")
        bar.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        bar.setStyleSheet(
            "QFrame#bar { background: rgba(28,28,30,235); border-radius: 10px; }"
            "QPushButton { border: 0; border-radius: 7px; padding: 7px 14px; color: white; background: #3a3a3c; }"
            "QPushButton:hover { background: #4a4a4d; }"
            "QPushButton#rec { background: #ff453a; font-weight: 600; }"
            "QPushButton#rec:hover { background: #ff6259; }"
        )
        lay = QtWidgets.QHBoxLayout(bar)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)
        rec = QtWidgets.QPushButton("●  Record")
        rec.setObjectName("rec")
        cancel = QtWidgets.QPushButton("Cancel")
        for b in (rec, cancel):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lay.addWidget(b)
        rec.clicked.connect(lambda: self._confirm())
        cancel.clicked.connect(lambda: self._cancel())
        bar.hide()
        self.bar = bar

    def _place_bar(self):
        if self.bar is None:
            return
        self.bar.adjustSize()
        r = self.sel
        w, h = self.bar.width(), self.bar.height()
        x = r.center().x() - w // 2
        y = r.bottom() + 10
        if y + h > self.height():
            y = r.top() - h - 10
        if y < 0:
            y = r.bottom() - h - 10
        x = max(0, min(x, self.width() - w))
        self.bar.move(x, y)
        self.bar.show()
        self.bar.raise_()

    # ---------------------------------------------------------------- results
    def _confirm(self):
        r = self.sel.normalized()
        d = self.dpr
        phys = QtCore.QRect(round(r.x() * d), round(r.y() * d), max(1, round(r.width() * d)), max(1, round(r.height() * d)))
        img = self.shot.copy(phys).toImage()
        img.setDevicePixelRatio(1.0)
        geo = self.target.geometry()
        logical = QtCore.QRect(geo.x() + r.x(), geo.y() + r.y(), r.width(), r.height())
        # Qt reports a screen's top-left in real (native) pixels but its size in scaled pixels, so only
        # the offset *inside* the screen gets multiplied by the scale factor.
        desk = QtCore.QRect(
            geo.x() + round(r.x() * d), geo.y() + round(r.y() * d), phys.width(), phys.height()
        )
        self.hide()
        self.done.emit(img, desk, logical)
        self.deleteLater()

    def _cancel(self):
        self.hide()
        self.cancelled.emit()
        self.deleteLater()

    # ---------------------------------------------------------------- hit testing
    def _hit(self, pos):
        r = self.sel
        if not r.adjusted(-GRAB, -GRAB, GRAB, GRAB).contains(pos):
            return ""
        e = ""
        if abs(pos.x() - r.left()) <= GRAB:
            e += "l"
        elif abs(pos.x() - r.right()) <= GRAB:
            e += "r"
        if abs(pos.y() - r.top()) <= GRAB:
            e += "t"
        elif abs(pos.y() - r.bottom()) <= GRAB:
            e += "b"
        if e:
            return e
        return "move" if r.contains(pos) else ""

    def _clamp(self, pos):
        return QtCore.QPoint(max(0, min(pos.x(), self.width() - 1)), max(0, min(pos.y(), self.height() - 1)))

    # ---------------------------------------------------------------- events
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            if self.state == "idle":
                self._cancel()
            else:
                self.state = "idle"
                self.sel = QtCore.QRect()
                if self.bar:
                    self.bar.hide()
                self.update()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pos = self._clamp(e.position().toPoint())
        if self.state == "adjusting":
            hit = self._hit(pos)
            if hit == "move":
                self.state = "moving"
                self.grab_off = pos - self.sel.topLeft()
                return
            if hit:
                self.state = "resizing"
                self.edges = hit
                return
        self.state = "drawing"
        self.anchor = pos
        self.sel = QtCore.QRect(pos, pos)
        if self.bar:
            self.bar.hide()
        self.update()

    def mouseMoveEvent(self, e):
        pos = self._clamp(e.position().toPoint())
        if self.state == "drawing":
            self.sel = QtCore.QRect(self.anchor, pos).normalized()
        elif self.state == "moving":
            tl = pos - self.grab_off
            x = max(0, min(tl.x(), self.width() - self.sel.width()))
            y = max(0, min(tl.y(), self.height() - self.sel.height()))
            self.sel.moveTo(x, y)
        elif self.state == "resizing":
            r = QtCore.QRect(self.sel)
            if "l" in self.edges:
                r.setLeft(min(pos.x(), r.right() - 8))
            if "r" in self.edges:
                r.setRight(max(pos.x(), r.left() + 8))
            if "t" in self.edges:
                r.setTop(min(pos.y(), r.bottom() - 8))
            if "b" in self.edges:
                r.setBottom(max(pos.y(), r.top() + 8))
            self.sel = r.intersected(self.rect())
        elif self.state == "adjusting":
            self.setCursor(_CURSORS.get(self._hit(pos), Qt.CursorShape.CrossCursor))
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.state == "drawing":
            self.sel = self.sel.normalized()
            if self.sel.width() < 4 or self.sel.height() < 4:
                self.state = "idle"
                self.sel = QtCore.QRect()
            elif self.mode == "image":
                self._confirm()
                return
            else:
                self.state = "adjusting"
                self._place_bar()
        elif self.state in ("moving", "resizing"):
            self.state = "adjusting"
            self._place_bar()
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.state == "adjusting" and self.sel.contains(e.position().toPoint()):
            self._confirm()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.state == "adjusting":
            self._confirm()

    # ---------------------------------------------------------------- painting
    def paintEvent(self, _event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.drawPixmap(self.rect(), self.shot)
        dim = QtGui.QColor(0, 0, 0, 120)

        if self.state == "idle":
            p.fillRect(self.rect(), dim)
            self._pill(p, "Drag to select  ·  Esc to cancel", QtCore.QPointF(self.width() / 2, 40), center=True)
            return

        r = self.sel.normalized()
        path = QtGui.QPainterPath()
        path.addRect(QtCore.QRectF(self.rect()))
        path.addRect(QtCore.QRectF(r))
        p.fillPath(path, dim)

        p.setPen(QtGui.QPen(QtGui.QColor("#4da3ff"), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QtCore.QRectF(r))

        label = f"{round(r.width() * self.dpr)} × {round(r.height() * self.dpr)}"
        ly = r.top() - 30
        if ly < 4:
            ly = r.top() + 6
        self._pill(p, label, QtCore.QPointF(r.left(), ly))

        if self.state in ("adjusting", "moving", "resizing"):
            p.setPen(QtGui.QPen(QtGui.QColor("#4da3ff"), 1.5))
            p.setBrush(QtGui.QColor("white"))
            cx, cy = r.center().x(), r.center().y()
            for x, y in (
                (r.left(), r.top()), (cx, r.top()), (r.right(), r.top()),
                (r.left(), cy), (r.right(), cy),
                (r.left(), r.bottom()), (cx, r.bottom()), (r.right(), r.bottom()),
            ):
                p.drawRect(QtCore.QRectF(x - 4, y - 4, 8, 8))

    def _pill(self, p, text, pos, center=False):
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(text) + 16
        h = fm.height() + 8
        x = pos.x() - w / 2 if center else pos.x()
        box = QtCore.QRectF(x, pos.y(), w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(20, 20, 22, 225))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QtGui.QColor("white"))
        p.drawText(box, text, QtGui.QTextOption(Qt.AlignmentFlag.AlignCenter))
