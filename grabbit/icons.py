"""Icons drawn in code, so there are no image assets to ship."""
from .qt import QtCore, QtGui, Qt

SIZE = 28
F = QtCore.QPointF
R = QtCore.QRectF


def _canvas(size=SIZE, scale=2):
    pm = QtGui.QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    return pm, p


def draw_text(p, rect, text, align=Qt.AlignmentFlag.AlignCenter):
    """drawText with a QTextOption, which behaves the same on PySide6 and PyQt6."""
    p.drawText(rect, text, QtGui.QTextOption(align))


def tool_icon(name, color="#dddddd"):
    pm, p = _canvas()
    c = QtGui.QColor(color)
    p.setPen(QtGui.QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "select":
        p.setBrush(c)
        p.drawPolygon(QtGui.QPolygonF([F(8, 4), F(8, 22), F(12.5, 17.5), F(16, 25), F(19, 23.5), F(15.5, 16.5), F(22, 16)]))
    elif name == "arrow":
        p.drawLine(F(6, 22), F(19, 9))
        p.setBrush(c)
        p.drawPolygon(QtGui.QPolygonF([F(23, 5), F(13.5, 8), F(20, 14.5)]))
    elif name == "line":
        p.drawLine(F(6, 22), F(22, 6))
    elif name == "rect":
        p.drawRect(R(5, 7, 18, 14))
    elif name == "ellipse":
        p.drawEllipse(R(4, 6, 20, 16))
    elif name == "text":
        f = p.font()
        f.setPixelSize(21)
        f.setBold(True)
        p.setFont(f)
        draw_text(p, R(0, 0, SIZE, SIZE), "T")
    elif name == "step":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor("#e5252a"))
        p.drawEllipse(R(3, 3, 22, 22))
        p.setPen(QtGui.QColor("white"))
        f = p.font()
        f.setPixelSize(15)
        f.setBold(True)
        p.setFont(f)
        draw_text(p, R(3, 3, 22, 22), "1")
    elif name == "highlight":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(255, 212, 0, 220))
        p.drawRoundedRect(R(3, 9, 22, 10), 2, 2)
    elif name == "blur":
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            for j in range(3):
                p.setBrush(QtGui.QColor(c.red(), c.green(), c.blue(), 90 + ((i + j) % 2) * 120))
                p.drawRect(R(5 + i * 6, 5 + j * 6, 6, 6))
    elif name == "pen":
        path = QtGui.QPainterPath()
        path.moveTo(5, 21)
        path.cubicTo(8, 5, 14, 27, 23, 8)
        p.drawPath(path)
    elif name == "crop":
        p.drawPolyline(QtGui.QPolygonF([F(9, 3), F(9, 19), F(25, 19)]))
        p.drawPolyline(QtGui.QPolygonF([F(3, 9), F(19, 9), F(19, 25)]))
    p.end()
    return QtGui.QIcon(pm)


def app_icon():
    """A viewfinder with a record dot (original artwork, drawn at several sizes)."""
    icon = QtGui.QIcon()
    for s in (16, 24, 32, 48, 64, 128):
        pm = QtGui.QPixmap(s, s)
        pm.fill(Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.scale(s / 64.0, s / 64.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor("#273142"))
        p.drawRoundedRect(R(2, 2, 60, 60), 14, 14)
        p.setPen(QtGui.QPen(QtGui.QColor("white"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for pts in (
            [F(14, 25), F(14, 14), F(25, 14)],
            [F(39, 14), F(50, 14), F(50, 25)],
            [F(14, 39), F(14, 50), F(25, 50)],
            [F(39, 50), F(50, 50), F(50, 39)],
        ):
            p.drawPolyline(QtGui.QPolygonF(pts))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor("#ff453a"))
        p.drawEllipse(F(32, 32), 9, 9)
        p.end()
        icon.addPixmap(pm)
    return icon
