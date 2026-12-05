"""The annotation editor.

The captured image sits at the bottom of a QGraphicsScene. Everything you add (arrows, boxes, text,
step numbers, highlights, pixelate patches, pen strokes) is a real object you can click, move,
resize, restyle and delete at any time, with full undo/redo. Export flattens it to a PNG.
"""
import math
import os
from dataclasses import dataclass

from . import __version__
from . import config
from .icons import app_icon, tool_icon
from .lookpanel import LookPanel
from .qt import QtCore, QtGui, QtWidgets, Qt, Signal

QPointF = QtCore.QPointF
QRectF = QtCore.QRectF
GI = QtWidgets.QGraphicsItem

PALETTE = ["#e5252a", "#ff8a00", "#ffd400", "#2bb24c", "#1e88e5", "#8e44ad", "#111111", "#ffffff"]
DEFAULT_RED = PALETTE[0]
YELLOW = "#ffd400"
SELECT_BLUE = "#1e88e5"

TOOLS = [
    ("select", "Select  (V)"),
    ("arrow", "Arrow  (A)"),
    ("line", "Line  (L)"),
    ("rect", "Rectangle  (R)"),
    ("ellipse", "Ellipse  (O)"),
    ("text", "Text  (T)"),
    ("step", "Step number  (N)"),
    ("highlight", "Highlight  (H)"),
    ("blur", "Pixelate / redact  (B)"),
    ("pen", "Pen  (P)"),
    ("crop", "Crop  (C)"),
]

KEYMAP = {
    Qt.Key.Key_V: "select", Qt.Key.Key_A: "arrow", Qt.Key.Key_L: "line", Qt.Key.Key_R: "rect",
    Qt.Key.Key_O: "ellipse", Qt.Key.Key_T: "text", Qt.Key.Key_N: "step", Qt.Key.Key_H: "highlight",
    Qt.Key.Key_B: "blur", Qt.Key.Key_P: "pen", Qt.Key.Key_C: "crop",
}


@dataclass
class Style:
    color: str = DEFAULT_RED
    width: int = 4
    font_size: int = 24
    font_family: str = ""
    bold: bool = True
    italic: bool = False
    underline: bool = False
    fill: bool = False
    shadow: bool = True


def contrast(hex_color):
    c = QtGui.QColor(hex_color)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#111111" if lum > 165 else "#ffffff"


def make_pen(color, width):
    return QtGui.QPen(
        QtGui.QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
    )


def _tup(pt):
    return (pt.x(), pt.y())


# ============================================================ undo commands
class AddCommand(QtGui.QUndoCommand):
    def __init__(self, scene, item):
        super().__init__("Add")
        self.scene, self.item = scene, item

    def redo(self):
        if self.item.scene() is None:
            self.scene.addItem(self.item)

    def undo(self):
        self.item.setSelected(False)
        self.scene.removeItem(self.item)


class RemoveCommand(QtGui.QUndoCommand):
    def __init__(self, scene, items):
        super().__init__("Delete")
        self.scene, self.items = scene, list(items)

    def redo(self):
        for it in self.items:
            it.setSelected(False)
            if it.scene() is not None:
                self.scene.removeItem(it)

    def undo(self):
        for it in self.items:
            if it.scene() is None:
                self.scene.addItem(it)


class StateCommand(QtGui.QUndoCommand):
    """Any change to one object (move, resize, restyle, text edit) as a before/after snapshot."""

    def __init__(self, item, before, after):
        super().__init__("Edit")
        self.item, self.before, self.after = item, before, after

    def redo(self):
        self.item.set_state(self.after)

    def undo(self):
        self.item.set_state(self.before)


class CropCommand(QtGui.QUndoCommand):
    def __init__(self, scene, rect):
        super().__init__("Crop")
        self.scene = scene
        self.rect = rect.intersected(scene.base.rect())
        self.old = scene.base
        self.new = scene.base.copy(self.rect)
        self.old_raw = scene.raw  # the picture under an effect gets cropped along with it
        self.new_raw = None if scene.raw is None else scene.raw.copy(self.rect)
        self.delta = QPointF(self.rect.topLeft())

    def _shift(self, sign):
        for it in self.scene.annots():
            it.moveBy(sign * self.delta.x(), sign * self.delta.y())

    def redo(self):
        self.scene.raw = self.new_raw
        self.scene.set_base(self.new)
        self._shift(-1)

    def undo(self):
        self.scene.raw = self.old_raw
        self.scene.set_base(self.old)
        self._shift(+1)


class EffectCommand(QtGui.QUndoCommand):
    """Swap the picture for a retro version of it (or back). Effects never stack: each starts from the original."""

    def __init__(self, scene, effect):
        super().__init__("Effect")
        self.scene = scene
        self.old, self.old_raw, self.old_fx = scene.base, scene.raw, scene.fx
        original = scene.base if scene.raw is None else scene.raw
        if effect:
            from .effects import settings  # needs NumPy, so only loaded when used
            from .effects.qimage import apply_to_image

            self.new_fx = settings(effect)
            self.new, self.new_raw = apply_to_image(original, self.new_fx), original
        else:
            self.new, self.new_raw, self.new_fx = original, None, None

    def id(self):
        return 7001

    def mergeWith(self, other):
        # a run of slider tweaks undoes in one step
        if self.new_fx is None or other.new_fx is None:
            return False
        self.new, self.new_raw, self.new_fx = other.new, other.new_raw, other.new_fx
        return True

    def redo(self):
        self.scene.fx, self.scene.raw = self.new_fx, self.new_raw
        self.scene.set_base(self.new)

    def undo(self):
        self.scene.fx, self.scene.raw = self.old_fx, self.old_raw
        self.scene.set_base(self.old)


# ============================================================ items
class AnnotMixin:
    """Shared behaviour for every annotation: styling, state snapshots, shadow, handle dragging."""

    kind = ""
    supports_shadow = True
    supports_fill = False

    def init_annot(self, style):
        self.color = style.color
        self.width = style.width
        self.font_size = style.font_size
        self.font_family = style.font_family
        self.bold, self.italic, self.underline = style.bold, style.italic, style.underline
        self.fill = bool(style.fill) if self.supports_fill else False
        self.shadow = False
        self._handle = None
        self.setFlag(GI.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(GI.GraphicsItemFlag.ItemIsMovable, True)

    # ---- state -------------------------------------------------------
    def extra_state(self):
        return {}

    def apply_extra(self, s):
        pass

    def on_style(self):
        pass

    def get_state(self):
        s = self.extra_state()
        s.update(
            pos=_tup(self.pos()), color=self.color, width=self.width, font_size=self.font_size,
            font_family=self.font_family, bold=self.bold, italic=self.italic, underline=self.underline,
            fill=self.fill, shadow=self.shadow,
        )
        return s

    def set_state(self, s):
        self.prepareGeometryChange()
        self.setPos(s["pos"][0], s["pos"][1])
        self.color, self.width, self.font_size, self.fill = s["color"], s["width"], s["font_size"], s["fill"]
        self.font_family, self.bold = s["font_family"], s["bold"]
        self.italic, self.underline = s["italic"], s["underline"]
        if s["shadow"] != self.shadow:
            self.set_shadow(s["shadow"])
        self.apply_extra(s)
        self.on_style()
        self.update()

    def apply_style(self, **kw):
        self.prepareGeometryChange()
        if "color" in kw:
            self.color = kw["color"]
        if "width" in kw:
            self.width = kw["width"]
        if "font_size" in kw:
            self.font_size = kw["font_size"]
        for key in ("font_family", "bold", "italic", "underline"):
            if key in kw:
                setattr(self, key, kw[key])
        if "fill" in kw and self.supports_fill:
            self.fill = bool(kw["fill"])
        if "shadow" in kw and self.supports_shadow:
            self.set_shadow(kw["shadow"])
        self.on_style()
        self.update()

    def set_shadow(self, on):
        self.shadow = bool(on) and self.supports_shadow
        if self.shadow:
            fx = QtWidgets.QGraphicsDropShadowEffect()
            fx.setBlurRadius(7)
            fx.setOffset(1, 2)
            fx.setColor(QtGui.QColor(0, 0, 0, 100))
            self.setGraphicsEffect(fx)
        else:
            self.setGraphicsEffect(None)

    # ---- handles -----------------------------------------------------
    def hr(self):
        """Handle radius in scene units, kept a roughly constant size on screen."""
        sc = self.scene()
        views = sc.views() if sc is not None else []
        zoom = views[0].transform().m11() if views else 1.0
        return max(4.0, min(24.0, 6.0 / max(zoom, 0.05)))

    def handle_at(self, pos):
        return None

    def drag_handle(self, name, pos):
        pass

    def in_edit(self):
        return False

    def draw_handle(self, p, pt):
        pen = QtGui.QPen(QtGui.QColor(SELECT_BLUE), 1.5)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(QtGui.QColor("white"))
        r = self.hr() * 0.85
        p.drawEllipse(pt, r, r)

    def draw_selection_box(self, p, rect):
        if not self.isSelected():
            return
        pen = QtGui.QPen(QtGui.QColor(SELECT_BLUE), 1.2, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect.adjusted(-3, -3, 3, 3))

    # ---- events ------------------------------------------------------
    def mousePressEvent(self, ev):
        self._handle = None
        if self.isSelected() and ev.button() == Qt.MouseButton.LeftButton and not self.in_edit():
            self._handle = self.handle_at(ev.pos())
        if self._handle is not None:
            ev.accept()
        else:
            super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._handle is not None:
            self.drag_handle(self._handle, ev.pos())
            ev.accept()
        else:
            super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._handle = None
        super().mouseReleaseEvent(ev)


class LineItem(AnnotMixin, QtWidgets.QGraphicsItem):
    """A line, optionally with an arrowhead on the p2 end. Both ends are draggable."""

    def __init__(self, style, arrow=True):
        super().__init__()
        self.init_annot(style)
        self.arrow = arrow
        self.kind = "arrow" if arrow else "line"
        self.p1 = QPointF(0, 0)
        self.p2 = QPointF(0, 0)

    def set_p2(self, pt):
        self.prepareGeometryChange()
        self.p2 = QPointF(pt)
        self.update()

    def extra_state(self):
        return {"p1": _tup(self.p1), "p2": _tup(self.p2)}

    def apply_extra(self, s):
        self.p1, self.p2 = QPointF(*s["p1"]), QPointF(*s["p2"])

    def _head(self):
        dx, dy = self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y()
        length = math.hypot(dx, dy)
        if length < 1:
            return None, self.p2
        ux, uy = dx / length, dy / length
        size = min(length * 0.9, 10 + self.width * 2.4)
        base = QPointF(self.p2.x() - ux * size, self.p2.y() - uy * size)
        nx, ny, half = -uy, ux, size * 0.5
        poly = QtGui.QPolygonF([
            self.p2,
            QPointF(base.x() + nx * half, base.y() + ny * half),
            QPointF(base.x() - nx * half, base.y() - ny * half),
        ])
        return poly, base

    def boundingRect(self):
        pad = 40 + self.width * 2.5
        return QRectF(self.p1, self.p2).normalized().adjusted(-pad, -pad, pad, pad)

    def shape(self):
        path = QtGui.QPainterPath()
        path.moveTo(self.p1)
        path.lineTo(self.p2)
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(max(self.width + 8, 14))
        out = stroker.createStroke(path)
        if self.isSelected():
            r = self.hr() + 3
            out.addEllipse(self.p1, r, r)
            out.addEllipse(self.p2, r, r)
        return out

    def handle_at(self, pos):
        r = self.hr() + 4
        for name, pt in (("p1", self.p1), ("p2", self.p2)):
            if math.hypot(pos.x() - pt.x(), pos.y() - pt.y()) <= r:
                return name
        return None

    def drag_handle(self, name, pos):
        self.prepareGeometryChange()
        if name == "p1":
            self.p1 = QPointF(pos)
        else:
            self.p2 = QPointF(pos)
        self.update()

    def paint(self, p, option, widget=None):
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        head, base = self._head() if self.arrow else (None, self.p2)
        p.setPen(make_pen(self.color, self.width))
        p.drawLine(self.p1, base)
        if head is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(self.color))
            p.drawPolygon(head)
        if self.isSelected():
            self.draw_handle(p, self.p1)
            self.draw_handle(p, self.p2)


class RectItem(AnnotMixin, QtWidgets.QGraphicsItem):
    """Rectangle / ellipse / highlight / pixelate patch, with 8 resize handles."""

    supports_fill = True

    def __init__(self, style, kind):
        super().__init__()
        self.kind = kind
        if kind in ("highlight", "blur"):
            self.supports_shadow = False
            self.supports_fill = False
        self.init_annot(style)
        if kind == "highlight" and style.color == DEFAULT_RED:
            self.color = YELLOW  # a red highlighter is rarely what anyone wants
        self.rect = QRectF(0, 0, 0, 0)
        self._cache_key = None
        self._cache = None

    def set_rect(self, rect):
        self.prepareGeometryChange()
        self.rect = QRectF(rect)
        self.update()

    def extra_state(self):
        return {"rect": (self.rect.x(), self.rect.y(), self.rect.width(), self.rect.height())}

    def apply_extra(self, s):
        self.rect = QRectF(*s["rect"])

    def handle_points(self):
        r = self.rect
        cx, cy = r.center().x(), r.center().y()
        return {
            "tl": QPointF(r.left(), r.top()), "t": QPointF(cx, r.top()), "tr": QPointF(r.right(), r.top()),
            "r": QPointF(r.right(), cy), "br": QPointF(r.right(), r.bottom()), "b": QPointF(cx, r.bottom()),
            "bl": QPointF(r.left(), r.bottom()), "l": QPointF(r.left(), cy),
        }

    def handle_at(self, pos):
        reach = self.hr() + 4
        for name, pt in self.handle_points().items():
            if abs(pos.x() - pt.x()) <= reach and abs(pos.y() - pt.y()) <= reach:
                return name
        return None

    def drag_handle(self, name, pos):
        self.prepareGeometryChange()
        r = QRectF(self.rect)
        if "l" in name:
            r.setLeft(min(pos.x(), r.right() - 6))
        if "r" in name:
            r.setRight(max(pos.x(), r.left() + 6))
        if "t" in name:
            r.setTop(min(pos.y(), r.bottom() - 6))
        if "b" in name:
            r.setBottom(max(pos.y(), r.top() + 6))
        self.rect = r
        self.update()

    def boundingRect(self):
        pad = self.width / 2.0 + 30
        return self.rect.adjusted(-pad, -pad, pad, pad)

    def shape(self):
        path = QtGui.QPainterPath()
        if self.kind in ("highlight", "blur"):
            path.addRect(self.rect)
        else:
            outline = QtGui.QPainterPath()
            if self.kind == "ellipse":
                outline.addEllipse(self.rect)
            else:
                outline.addRect(self.rect)
            stroker = QtGui.QPainterPathStroker()
            stroker.setWidth(max(self.width + 8, 14))
            path = stroker.createStroke(outline)
            if self.fill:
                path.addPath(outline)
        if self.isSelected():
            r = self.hr() + 3
            for pt in self.handle_points().values():
                path.addEllipse(pt, r, r)
        return path

    def _pixelated(self):
        sc = self.scene()
        if sc is None:
            return None, None
        base = sc.base
        area = self.mapRectToScene(self.rect).toAlignedRect().intersected(base.rect())
        if area.isEmpty():
            return None, None
        key = (area.x(), area.y(), area.width(), area.height(), base.cacheKey())
        if key != self._cache_key:
            src = base.copy(area)
            block = 10
            small = src.scaled(
                max(1, area.width() // block), max(1, area.height() // block),
                Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
            self._cache = small.scaled(
                area.width(), area.height(), Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            self._cache_key = key
        return self._cache, area

    def paint(self, p, option, widget=None):
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        if self.kind == "blur":
            img, area = self._pixelated()
            if img is not None:
                p.drawImage(self.mapFromScene(QPointF(area.topLeft())), img)
        elif self.kind == "highlight":
            c = QtGui.QColor(self.color)
            c.setAlpha(110)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRect(self.rect)
        else:
            p.setPen(make_pen(self.color, self.width))
            if self.fill:
                c = QtGui.QColor(self.color)
                c.setAlpha(70)
                p.setBrush(c)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
            if self.kind == "ellipse":
                p.drawEllipse(self.rect)
            else:
                p.drawRect(self.rect)
        if self.isSelected():
            self.draw_selection_box(p, self.rect)
            for pt in self.handle_points().values():
                self.draw_handle(p, pt)


class StepItem(AnnotMixin, QtWidgets.QGraphicsItem):
    """A numbered circle (1, 2, 3...) for walking someone through a screenshot."""

    kind = "step"

    def __init__(self, style, number):
        super().__init__()
        self.init_annot(style)
        self.number = number
        self.on_style()

    def on_style(self):
        self.size = max(20, self.font_size * 1.6)

    def extra_state(self):
        return {"number": self.number}

    def apply_extra(self, s):
        self.number = s["number"]

    def boundingRect(self):
        s = self.size / 2 + 12
        return QRectF(-s, -s, 2 * s, 2 * s)

    def shape(self):
        path = QtGui.QPainterPath()
        path.addEllipse(QPointF(0, 0), self.size / 2, self.size / 2)
        return path

    def paint(self, p, option, widget=None):
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QRectF(-self.size / 2, -self.size / 2, self.size, self.size)
        p.setPen(QtGui.QPen(QtGui.QColor(contrast(self.color)), max(1.5, self.size / 18.0)))
        p.setBrush(QtGui.QColor(self.color))
        p.drawEllipse(r)
        p.setPen(QtGui.QColor(contrast(self.color)))
        f = p.font()
        f.setBold(True)
        f.setPixelSize(max(8, int(self.size * 0.55)))
        p.setFont(f)
        p.drawText(r, str(self.number), QtGui.QTextOption(Qt.AlignmentFlag.AlignCenter))
        if self.isSelected():
            self.draw_selection_box(p, r)


class PenItem(AnnotMixin, QtWidgets.QGraphicsItem):
    kind = "pen"

    def __init__(self, style):
        super().__init__()
        self.init_annot(style)
        self.points = [QPointF(0, 0)]
        self._path = QtGui.QPainterPath(QPointF(0, 0))

    def add_point(self, pt):
        self.prepareGeometryChange()
        self.points.append(QPointF(pt))
        self._path.lineTo(pt)
        self.update()

    def extra_state(self):
        return {"points": tuple(_tup(pt) for pt in self.points)}

    def apply_extra(self, s):
        self.points = [QPointF(*t) for t in s["points"]]
        self._path = QtGui.QPainterPath(self.points[0])
        for pt in self.points[1:]:
            self._path.lineTo(pt)

    def boundingRect(self):
        pad = self.width + 6
        return self._path.boundingRect().adjusted(-pad, -pad, pad, pad)

    def shape(self):
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(max(self.width + 8, 14))
        return stroker.createStroke(self._path)

    def paint(self, p, option, widget=None):
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(make_pen(self.color, self.width))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(self._path)
        if self.isSelected():
            self.draw_selection_box(p, self._path.boundingRect())


class TextItem(AnnotMixin, QtWidgets.QGraphicsTextItem):
    """Editable text. Double-click to edit, click away or Esc to finish. 'Fill' makes it a callout."""

    kind = "text"
    supports_fill = True

    def __init__(self, style):
        super().__init__()
        self.init_annot(style)
        self.editing = False
        self._new = False
        self._edit_before = None
        self.document().setDocumentMargin(7)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.on_style()

    def in_edit(self):
        return self.editing

    def on_style(self):
        f = QtGui.QFont()
        if self.font_family:
            f.setFamily(self.font_family)
        f.setBold(self.bold)
        f.setItalic(self.italic)
        f.setUnderline(self.underline)
        f.setPixelSize(int(self.font_size))
        self.setFont(f)
        self.setDefaultTextColor(QtGui.QColor(self.text_color()))

    def text_color(self):
        return contrast(self.color) if self.fill else self.color

    def extra_state(self):
        return {"text": self.toPlainText()}

    def apply_extra(self, s):
        if s["text"] != self.toPlainText():
            self.setPlainText(s["text"])

    def begin_edit(self, new=False):
        self.editing = True
        self._new = new
        self._edit_before = self.get_state()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        sc = self.scene()
        if sc is not None:
            sc.setFocusItem(self)
        cursor = self.textCursor()
        cursor.select(QtGui.QTextCursor.SelectionType.Document)
        self.setTextCursor(cursor)

    def mouseDoubleClickEvent(self, ev):
        if not self.editing:
            self.begin_edit(new=False)
            ev.accept()
        else:
            super().mouseDoubleClickEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.clearFocus()
            return
        super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if not self.editing:
            return
        self.editing = False
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        cursor = self.textCursor()
        cursor.clearSelection()
        self.setTextCursor(cursor)
        sc = self.scene()
        if sc is None:
            return
        empty = not self.toPlainText().strip()
        if self._new:
            if empty:
                sc._graveyard.append(self)  # don't let Python free us inside our own event handler
                sc.removeItem(self)
            else:
                sc.undo.push(AddCommand(sc, self))
                self.setSelected(True)
        elif empty:
            sc.undo.push(RemoveCommand(sc, [self]))
        else:
            after = self.get_state()
            if after != self._edit_before:
                sc.undo.push(StateCommand(self, self._edit_before, after))
        self.update()

    def paint(self, p, option, widget=None):
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = self.boundingRect()
        if self.fill:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(self.color))
            p.drawRoundedRect(rect, 8, 8)
        # Always use Qt's own text painting (same path as edit mode), so the colour can't diverge.
        super().paint(p, option, widget)


# ============================================================ scene
class Scene(QtWidgets.QGraphicsScene):
    tool_changed = Signal(str)
    base_changed = Signal()
    request_copy = Signal()

    def __init__(self, image):
        super().__init__()
        self.undo = QtGui.QUndoStack(self)
        self.defaults = Style()
        self.tool = "select"
        self.bg = None
        self.base = image
        self.raw = None  # the untouched picture, while an effect is on
        self.fx = None  # and that effect's settings
        self._draft = None
        self._start = QPointF()
        self._snap = {}
        self._z = 0
        self._graveyard = []  # keeps removed-but-still-referenced items alive until the event handler returns
        self.set_base(image)

    # ---- base image ---------------------------------------------------
    def set_base(self, image):
        self.base = image
        pm = QtGui.QPixmap.fromImage(image)
        if self.bg is None:
            self.bg = self.addPixmap(pm)
            self.bg.setZValue(-1000)
            self.bg.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        else:
            self.bg.setPixmap(pm)
        self.setSceneRect(QRectF(image.rect()))
        self.base_changed.emit()

    def annots(self):
        return [i for i in self.items() if isinstance(i, AnnotMixin)]

    def selected_annots(self):
        return [i for i in self.selectedItems() if isinstance(i, AnnotMixin)]

    def render_image(self):
        self.clearSelection()
        img = QtGui.QImage(self.base.size(), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QtGui.QPainter(img)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        self.render(p, QRectF(img.rect()), self.sceneRect())
        p.end()
        return img

    # ---- tools --------------------------------------------------------
    def set_tool(self, tool, keep_focus=False):
        if tool == self.tool:
            return
        fi = self.focusItem()
        if fi is not None and not keep_focus:
            fi.clearFocus()
        self.tool = tool
        self.tool_changed.emit(tool)

    def _register(self, item):
        if item.kind in ("highlight", "blur"):
            item.setZValue(-10)
        else:
            self._z += 1
            item.setZValue(self._z)
        if item.supports_shadow:
            # text starts shadow-free: a shadow smears whatever it sits on top of
            item.set_shadow(self.defaults.shadow and item.kind != "text")
        self.addItem(item)

    def _make_item(self, tool, pos):
        st = self.defaults
        if tool in ("arrow", "line"):
            item = LineItem(st, arrow=(tool == "arrow"))
        elif tool in ("rect", "ellipse", "highlight", "blur"):
            item = RectItem(st, tool)
        elif tool == "pen":
            item = PenItem(st)
        else:
            return None
        item.setPos(pos)
        self._register(item)
        return item

    def _update_draft(self, pos, shift):
        d, tool = self._draft, self.tool
        if tool in ("arrow", "line"):
            delta = pos - self._start
            if shift:
                ang = round(math.atan2(delta.y(), delta.x()) / (math.pi / 4)) * (math.pi / 4)
                length = math.hypot(delta.x(), delta.y())
                delta = QPointF(math.cos(ang) * length, math.sin(ang) * length)
            d.set_p2(delta)
        elif tool == "pen":
            d.add_point(pos - self._start)
        elif tool == "crop":
            d.setRect(QRectF(self._start, pos).normalized())
        else:
            r = QRectF(self._start, pos).normalized()
            if shift:
                side = max(r.width(), r.height())
                r = QRectF(
                    self._start.x() if pos.x() >= self._start.x() else self._start.x() - side,
                    self._start.y() if pos.y() >= self._start.y() else self._start.y() - side,
                    side, side,
                )
            d.setPos(r.topLeft())
            d.set_rect(QRectF(0, 0, r.width(), r.height()))

    @staticmethod
    def _too_small(it):
        if isinstance(it, LineItem):
            return math.hypot(it.p2.x() - it.p1.x(), it.p2.y() - it.p1.y()) < 6
        if isinstance(it, RectItem):
            return it.rect.width() < 6 or it.rect.height() < 6
        if isinstance(it, PenItem):
            return len(it.points) < 2
        return False

    # ---- mouse --------------------------------------------------------
    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.RightButton and self.tool != "select":
            self.set_tool("select")
            ev.accept()
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(ev)
            return
        if self.tool == "select":
            self._snap = {it: it.get_state() for it in self.annots()}
            super().mousePressEvent(ev)
            return

        fi = self.focusItem()
        if fi is not None:
            fi.clearFocus()
        self.clearSelection()
        pos = ev.scenePos()
        self._start = pos
        tool = self.tool

        if tool == "text":
            item = TextItem(self.defaults)
            item.setPos(pos)
            self._register(item)
            item.begin_edit(new=True)
            self.set_tool("select", keep_focus=True)
        elif tool == "step":
            n = 1 + sum(1 for i in self.annots() if isinstance(i, StepItem))
            item = StepItem(self.defaults, n)
            item.setPos(pos)
            self._register(item)
            self.undo.push(AddCommand(self, item))
            item.setSelected(True)
        elif tool == "crop":
            d = QtWidgets.QGraphicsRectItem()
            pen = QtGui.QPen(QtGui.QColor("white"), 1.5, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            d.setPen(pen)
            d.setBrush(QtGui.QColor(30, 136, 229, 50))
            d.setZValue(10_000)
            self.addItem(d)
            self._draft = d
        else:
            self._draft = self._make_item(tool, pos)
        ev.accept()

    def mouseMoveEvent(self, ev):
        if self._draft is not None:
            shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._update_draft(ev.scenePos(), shift)
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._draft is not None and ev.button() == Qt.MouseButton.LeftButton:
            it, tool = self._draft, self.tool
            self._draft = None
            if tool == "crop":
                r = it.rect()
                self.removeItem(it)
                if r.width() > 8 and r.height() > 8:
                    self.undo.push(CropCommand(self, r.toAlignedRect()))
                self.set_tool("select")
            else:
                if self._too_small(it):
                    self.removeItem(it)
                else:
                    self.undo.push(AddCommand(self, it))
                    it.setSelected(True)
                if tool not in ("pen",):
                    self.set_tool("select")
            ev.accept()
            return

        super().mouseReleaseEvent(ev)
        if self._snap:
            changed = []
            for it, before in self._snap.items():
                if it.scene() is self:
                    after = it.get_state()
                    if after != before:
                        changed.append((it, before, after))
            self._snap = {}
            if changed:
                self.undo.beginMacro("Edit")
                for it, before, after in changed:
                    self.undo.push(StateCommand(it, before, after))
                self.undo.endMacro()

    # ---- keyboard -----------------------------------------------------
    def keyPressEvent(self, ev):
        if self.focusItem() is not None:  # typing into a text object
            super().keyPressEvent(ev)
            return
        k, mods = ev.key(), ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)

        if ctrl and k == Qt.Key.Key_Z:
            self.undo.redo() if shift else self.undo.undo()
        elif ctrl and k == Qt.Key.Key_Y:
            self.undo.redo()
        elif ctrl and k == Qt.Key.Key_C:
            self.request_copy.emit()
        elif ctrl and k == Qt.Key.Key_A:
            for it in self.annots():
                it.setSelected(True)
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
        elif k == Qt.Key.Key_Escape:
            self.clearSelection()
            self.set_tool("select")
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._nudge(k, 10 if shift else 1)
        elif not ctrl and not alt and k in KEYMAP:
            self.set_tool(KEYMAP[k])
        else:
            super().keyPressEvent(ev)

    def _nudge(self, key, step):
        dx = {Qt.Key.Key_Left: -step, Qt.Key.Key_Right: step}.get(key, 0)
        dy = {Qt.Key.Key_Up: -step, Qt.Key.Key_Down: step}.get(key, 0)
        items = self.selected_annots()
        if not items:
            return
        self.undo.beginMacro("Nudge")
        for it in items:
            before = it.get_state()
            it.moveBy(dx, dy)
            self.undo.push(StateCommand(it, before, it.get_state()))
        self.undo.endMacro()

    def delete_selected(self):
        items = self.selected_annots()
        if items:
            self.undo.push(RemoveCommand(self, items))

    def apply_style(self, **kw):
        """Change the default style, and restyle whatever is selected (as one undo step)."""
        for k, v in kw.items():
            setattr(self.defaults, k, v)
        items = self.selected_annots()
        if not items:
            return
        self.undo.beginMacro("Style")
        for it in items:
            before = it.get_state()
            it.apply_style(**kw)
            after = it.get_state()
            if after != before:
                self.undo.push(StateCommand(it, before, after))
        self.undo.endMacro()


# ============================================================ view
class View(QtWidgets.QGraphicsView):
    zoom_changed = Signal(float)

    def __init__(self, scene):
        super().__init__(scene)
        self.setRenderHints(
            QtGui.QPainter.RenderHint.Antialiasing | QtGui.QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setBackgroundBrush(QtGui.QColor("#2b2d31"))
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QtWidgets.QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setDragMode(QtWidgets.QGraphicsView.DragMode.RubberBandDrag)
        # Repaint everything on every change. Partial repaints leave ghost trails behind moving
        # text/handles/shadows, and at screenshot sizes a full repaint is cheap.
        self.setViewportUpdateMode(QtWidgets.QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.fit_mode = True

    def zoom(self):
        return self.transform().m11()

    def _changed(self):
        self.scene().update()
        self.zoom_changed.emit(self.zoom())

    def set_zoom(self, z):
        z = max(0.05, min(16.0, z))
        self.resetTransform()
        self.scale(z, z)
        self.fit_mode = False
        self._changed()

    def fit_to_window(self):
        rect = self.scene().sceneRect()
        vp = self.viewport().size()
        if rect.isEmpty() or vp.width() < 50 or vp.height() < 50:
            return
        z = min((vp.width() - 24) / rect.width(), (vp.height() - 24) / rect.height(), 1.0)
        self.resetTransform()
        self.scale(z, z)
        self.fit_mode = True
        self._changed()

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self.zoom() * (1.15 if ev.angleDelta().y() > 0 else 1 / 1.15))
            ev.accept()
        else:
            super().wheelEvent(ev)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.fit_mode:
            self.fit_to_window()


# ============================================================ window
class EditorWindow(QtWidgets.QMainWindow):
    capture_image = Signal()
    capture_video = Signal()
    open_library = Signal()
    saved = Signal(str, str)  # path just written, path of the original it came from ("" if none)
    closed = Signal(object)

    def __init__(self, image, path=None):
        super().__init__()
        self.setWindowIcon(app_icon())
        self.src_path = path
        self.out_path = None
        image = image.convertToFormat(QtGui.QImage.Format.Format_ARGB32)
        self.canvas = Scene(image)
        self.canvas.defaults.font_family = self.font().family()  # start from the desktop's own font
        self.view = View(self.canvas)
        self.setCentralWidget(self.view)
        self.tool_actions = {}
        self.swatches = {}

        self._build_tools()
        self._build_top()
        self._build_status()

        c = self.canvas
        c.tool_changed.connect(self._on_tool)
        c.base_changed.connect(self._on_base)
        c.request_copy.connect(self.copy_image)
        c.selectionChanged.connect(self._sync_controls)
        c.undo.cleanChanged.connect(lambda _clean: self._update_title())
        self.view.zoom_changed.connect(lambda _z: self._update_status())

        self._add_shortcut("Ctrl+S", self.save)
        self._add_shortcut("Ctrl+Shift+S", self.save_as)
        self._add_shortcut("Ctrl+W", self.close)
        self._add_shortcut("Ctrl+0", self.view.fit_to_window)
        self._add_shortcut("Ctrl+1", lambda: self.view.set_zoom(1.0))
        self._add_shortcut("Ctrl+=", lambda: self.view.set_zoom(self.view.zoom() * 1.25))
        self._add_shortcut("Ctrl+-", lambda: self.view.set_zoom(self.view.zoom() / 1.25))

        avail = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        w = max(980, min(image.width() + 140, int(avail.width() * 0.9)))
        h = max(640, min(image.height() + 190, int(avail.height() * 0.9)))
        self.resize(w, h)
        self._on_base()
        self._update_title()
        self.view.setFocus()

    def _add_shortcut(self, seq, fn):
        act = QtGui.QAction(self)
        act.setShortcut(QtGui.QKeySequence(seq))
        act.triggered.connect(lambda _checked=False: fn())
        self.addAction(act)

    # ---- UI construction ----------------------------------------------
    def _build_tools(self):
        fg = self.palette().color(QtGui.QPalette.ColorRole.WindowText).name()
        tb = QtWidgets.QToolBar("Tools")
        tb.setOrientation(Qt.Orientation.Vertical)
        tb.setMovable(False)
        tb.setIconSize(QtCore.QSize(28, 28))
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, tb)
        group = QtGui.QActionGroup(self)
        group.setExclusive(True)
        for name, tip in TOOLS:
            act = QtGui.QAction(tool_icon(name, fg), tip, self)
            act.setCheckable(True)
            act.setToolTip(tip)
            act.triggered.connect(lambda _checked=False, n=name: self.canvas.set_tool(n))
            group.addAction(act)
            tb.addAction(act)
            self.tool_actions[name] = act
        self.tool_actions["select"].setChecked(True)

    def _build_top(self):
        tb = QtWidgets.QToolBar("Style")
        tb.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        tb.addAction(self.canvas.undo.createUndoAction(self, "Undo"))
        tb.addAction(self.canvas.undo.createRedoAction(self, "Redo"))
        tb.addSeparator()
        tb.addWidget(self._effects_button())
        tb.addSeparator()

        for hex_color in PALETTE:
            b = QtWidgets.QToolButton()
            b.setFixedSize(24, 24)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(hex_color)
            b.setStyleSheet(
                f"QToolButton {{ background: {hex_color}; border: 2px solid #8a8a8a; border-radius: 12px; }}"
                f"QToolButton:checked {{ border: 3px solid {SELECT_BLUE}; }}"
            )
            b.clicked.connect(lambda _checked=False, c=hex_color: self.set_color(c))
            tb.addWidget(b)
            self.swatches[hex_color] = b
        custom = QtWidgets.QToolButton()
        custom.setText("…")
        custom.setToolTip("Custom colour")
        custom.clicked.connect(lambda _checked=False: self._pick_color())
        tb.addWidget(custom)
        self.swatches[DEFAULT_RED].setChecked(True)
        tb.addSeparator()

        self.width_spin = self._spin(tb, "Size", 1, 60, self.canvas.defaults.width, "width")
        self.font_spin = self._spin(tb, "Text", 8, 160, self.canvas.defaults.font_size, "font_size")

        self.font_box = QtWidgets.QFontComboBox()
        self.font_box.setMaximumWidth(190)
        # only fonts that can draw Latin letters (hides Thai/Tifinagh/etc., and the Qt warnings they cause)
        self.font_box.setWritingSystem(QtGui.QFontDatabase.WritingSystem.Latin)
        self.font_box.setToolTip("Font for text")
        self.font_box.setCurrentFont(QtGui.QFont(self.canvas.defaults.font_family))
        self.font_box.currentFontChanged.connect(lambda f: self._apply(font_family=f.family()))
        tb.addWidget(self.font_box)
        self.style_btns = {}
        for key, label, tip, css in (
            ("bold", "B", "Bold", "font-weight: bold;"),
            ("italic", "I", "Italic", "font-style: italic;"),
            ("underline", "U", "Underline", "text-decoration: underline;"),
        ):
            b = QtWidgets.QToolButton()
            b.setText(label)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setChecked(getattr(self.canvas.defaults, key))
            b.setStyleSheet(f"QToolButton {{ {css} min-width: 18px; }}")
            b.toggled.connect(lambda on, k=key: self._apply(**{k: on}))
            tb.addWidget(b)
            self.style_btns[key] = b

        self.fill_check = QtWidgets.QCheckBox("Fill")
        self.fill_check.setToolTip("Callout style for text, tinted fill for boxes")
        self.shadow_check = QtWidgets.QCheckBox("Shadow")
        self.shadow_check.setChecked(self.canvas.defaults.shadow)
        self.fill_check.toggled.connect(lambda on: self._apply(fill=on))
        self.shadow_check.toggled.connect(lambda on: self._apply(shadow=on))
        for w in (self.fill_check, self.shadow_check):
            tb.addWidget(w)

        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)

        for text, tip, fn in (
            ("🗂 Library", "Browse everything you've captured", lambda: self.open_library.emit()),
            ("📷 Image", "Capture a new screenshot", lambda: self.capture_image.emit()),
            ("🎬 Video", "Record a region of the screen", lambda: self.capture_video.emit()),
            ("Copy", "Copy the finished image to the clipboard  (Ctrl+C)", self.copy_image),
            ("Save", "Save  (Ctrl+S)", self.save),
            ("Save as…", "Save as…  (Ctrl+Shift+S)", self.save_as),
        ):
            act = QtGui.QAction(text, self)
            act.setToolTip(tip)
            act.triggered.connect(lambda _checked=False, f=fn: f())
            tb.addAction(act)

    def _effects_button(self):
        b = QtWidgets.QToolButton()
        b.setText("✨ Effects")
        b.setToolTip("Show or hide the retro effects panel. Your arrows and text stay on top.")
        b.setCheckable(True)
        b.toggled.connect(self._show_effects)
        self.fx_dock = None
        self.canvas.base_changed.connect(self._sync_effect_panel)
        return b

    def _show_effects(self, on):
        if self.fx_dock is None:
            if not on:
                return
            self.fx_panel = LookPanel()
            self.fx_pending = None
            # wait for a slider to settle a moment, so dragging stays smooth
            self.fx_timer = QtCore.QTimer(self)
            self.fx_timer.setSingleShot(True)
            self.fx_timer.setInterval(80)
            self.fx_timer.timeout.connect(lambda: self.set_effect(self.fx_pending))
            self.fx_panel.changed.connect(self._queue_effect)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            scroll.setMinimumWidth(300)
            scroll.setWidget(self.fx_panel)
            self.fx_dock = QtWidgets.QDockWidget("Effects", self)
            self.fx_dock.setFeatures(QtWidgets.QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
            self.fx_dock.setWidget(scroll)
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.fx_dock)
            self.fx_panel.load(self.canvas.fx)
        self.fx_dock.setVisible(on)

    def _sync_effect_panel(self):
        """After undo or redo, make the panel show what the picture shows."""
        if self.fx_dock is not None and self.fx_panel.fx != self.canvas.fx and not self.fx_timer.isActive():
            self.fx_panel.load(self.canvas.fx)

    def _queue_effect(self, fx, _fps):
        self.fx_pending = fx
        self.fx_timer.start()

    def set_effect(self, preset):
        if preset is None and self.canvas.raw is None:
            return
        try:
            command = EffectCommand(self.canvas, preset)
        except ImportError:
            QtWidgets.QMessageBox.warning(self, "Grabbit", "Effects need NumPy:\n\nsudo apt install python3-numpy")
            self.fx_panel.load(self.canvas.fx)
            return
        self.canvas.undo.push(command)

    def _spin(self, tb, label, lo, hi, value, key):
        tb.addWidget(QtWidgets.QLabel(f" {label} "))
        sp = QtWidgets.QSpinBox()
        sp.setRange(lo, hi)
        sp.setValue(value)
        sp.valueChanged.connect(lambda v: self._apply(**{key: v}))
        tb.addWidget(sp)
        return sp

    def _build_status(self):
        self.size_label = QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.size_label)
        self.statusBar().showMessage("Pick a tool on the left. Esc goes back to Select.")

    # ---- style controls ------------------------------------------------
    def _apply(self, **kw):
        self.canvas.apply_style(**kw)
        if not self.canvas.selected_annots():
            self.statusBar().showMessage(
                "Nothing selected, so this applies to the next thing you draw. Click an object first to change it.",
                6000,
            )

    def set_color(self, hex_color):
        for c, b in self.swatches.items():
            b.setChecked(c == hex_color)
        self._apply(color=hex_color)

    def _pick_color(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(self.canvas.defaults.color), self, "Pick a colour")
        if c.isValid():
            self.set_color(c.name())

    def _sync_controls(self):
        items = self.canvas.selected_annots()
        if not items:
            return
        it = items[0]
        widgets = [self.width_spin, self.font_spin, self.fill_check, self.shadow_check, self.font_box]
        widgets += list(self.style_btns.values())
        for w in widgets:
            w.blockSignals(True)
        self.width_spin.setValue(int(it.width))
        self.font_spin.setValue(int(it.font_size))
        self.fill_check.setChecked(it.fill)
        self.shadow_check.setChecked(it.shadow)
        self.font_box.setCurrentFont(QtGui.QFont(it.font_family))
        for key, btn in self.style_btns.items():
            btn.setChecked(getattr(it, key))
        for w in widgets:
            w.blockSignals(False)
        for c, b in self.swatches.items():
            b.setChecked(c.lower() == it.color.lower())
        self.canvas.defaults.color = it.color  # new objects continue in the colour you just picked

    # ---- reacting to the scene -----------------------------------------
    def _on_tool(self, tool):
        self.tool_actions[tool].setChecked(True)
        drawing = tool != "select"
        self.view.setDragMode(
            QtWidgets.QGraphicsView.DragMode.NoDrag if drawing else QtWidgets.QGraphicsView.DragMode.RubberBandDrag
        )
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor if drawing else Qt.CursorShape.ArrowCursor)
        hints = {
            "text": "Click where the text goes, type, then click away or press Esc.",
            "step": "Click to drop numbered steps. Esc when done.",
            "pen": "Draw freehand. Esc when done.",
            "crop": "Drag the area you want to keep.",
            "blur": "Drag over anything private to pixelate it.",
        }
        self.statusBar().showMessage(hints.get(tool, "Drag to draw. Hold Shift to constrain."))
        self.view.setFocus()

    def _on_base(self):
        s = self.canvas.base.size()
        self.size_label.setText(f"{s.width()} × {s.height()}   ")
        if self.view.fit_mode:
            QtCore.QTimer.singleShot(0, self.view.fit_to_window)
        self._update_status()

    def _update_status(self):
        s = self.canvas.base.size()
        self.size_label.setText(f"{s.width()} × {s.height()}    {round(self.view.zoom() * 100)}%   ")

    def _update_title(self):
        name = os.path.basename(self.out_path or self.src_path or "Untitled")
        mark = "" if self.canvas.undo.isClean() else " •"
        self.setWindowTitle(f"{name}{mark} — Grabbit {__version__}")

    def showEvent(self, ev):
        super().showEvent(ev)
        QtCore.QTimer.singleShot(0, self.view.fit_to_window)

    # ---- output --------------------------------------------------------
    def copy_image(self):
        QtWidgets.QApplication.clipboard().setImage(self.canvas.render_image())
        self.statusBar().showMessage("Copied to clipboard.", 3000)

    def _default_out(self):
        if self.src_path:
            stem, _ext = os.path.splitext(self.src_path)
            return stem + "_edited.png"
        return str(config.lib_dir() / "untitled.png")

    def save(self):
        """Save the annotated image next to the original (never overwriting the untouched capture)."""
        if self.out_path is None and self.src_path is None:
            return self.save_as()
        return self._write(self.out_path or self._default_out())

    def save_as(self):
        start = self.out_path or self._default_out()
        os.makedirs(os.path.dirname(start), exist_ok=True)
        path, _flt = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save image", start, "PNG (*.png);;JPEG (*.jpg *.jpeg);;WebP (*.webp)"
        )
        if not path:
            return False
        if not os.path.splitext(path)[1]:
            path += ".png"
        return self._write(path)

    def _write(self, path):
        img = self.canvas.render_image()
        if not img.save(path):
            QtWidgets.QMessageBox.warning(self, "Grabbit", f"Couldn't save to:\n{path}")
            return False
        self.out_path = path
        self.canvas.undo.setClean()
        self._update_title()
        self.statusBar().showMessage(f"Saved {path}", 5000)
        self.saved.emit(path, self.src_path or "")
        return True

    def closeEvent(self, ev):
        if not self.canvas.undo.isClean():
            B = QtWidgets.QMessageBox.StandardButton
            answer = QtWidgets.QMessageBox.question(
                self, "Grabbit", "Save your changes before closing?", B.Save | B.Discard | B.Cancel, B.Save
            )
            if answer == B.Cancel or (answer == B.Save and not self.save()):
                ev.ignore()
                return
        ev.accept()
        self.closed.emit(self)
