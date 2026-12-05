"""Video editor: drag text boxes and a logo onto a video, trim, change format/size, save a new copy.

`build_edit_args` (the ffmpeg arguments) has no Qt in it so it can be tested on its own.
Each element is drawn with Qt into a transparent PNG and laid over the video with ffmpeg's overlay filter.
"""
import html
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from . import config
from .looks import MENU
from .icons import app_icon
from .libraryui import probe_video
from .qt import QtCore, QtGui, QtWidgets, Qt, Signal
from .recorder import encode_args, scale_filter

FORMATS = ("mp4", "mkv", "webm", "gif")
PLAY_FPS = 15
PLAY_W = 640


@dataclass
class Item:
    kind: str = "text"      # text | image
    text: str = "Your text"
    font: str = ""
    size: int = 32          # pixels, at the video's own resolution
    bold: bool = True
    italic: bool = False
    color: str = "#ffffff"
    bg: str = "#000000"
    bg_opacity: int = 70    # percent
    pad: int = 14
    align: str = "center"   # left | center | right
    path: str = ""          # image file (logo)
    width_pct: int = 100    # box / logo width as % of the video width
    x: int = 0              # top-left, in video pixels (the canvas includes any strip below the video)
    y: int = 0
    timed: bool = False
    start: float = 0.0
    end: float = 0.0


@dataclass
class Sound:
    path: str = ""
    start: float = 0.0      # seconds, on the original video's timeline
    volume: int = 100       # percent
    loop: bool = False      # repeat until the end of the video (good for background tracks)
    length: float = 0.0     # length of the file, for drawing the timeline
    name: str = ""          # your own label (defaults to the file name)

    @property
    def label(self):
        return self.name or os.path.basename(self.path)


# ====================================================================== ffmpeg (no Qt)
def build_edit_args(src, dst, width, height, container="mp4", quality="medium", out_height=0,
                    trim_start=0.0, trim_end=0.0, overlays=(), strip=0, gif_fps=15, gif_width=960,
                    sounds=(), has_audio=True, duration=0.0, amix_norm=True):
    """Arguments for ffmpeg. `trim_end` of 0 means 'to the end'. Times are seconds of the original.

    `overlays` is a list of (png_path, x, y, timed, start, end); `strip` adds that many pixels below the video.
    `sounds` is a list of (path, start, volume_percent, loop) mixed over the original audio.
    """
    args = ["-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1"]
    if trim_start > 0:
        args += ["-ss", f"{trim_start:.3f}"]
    if trim_end and trim_end > trim_start:
        args += ["-to", f"{trim_end:.3f}"]
    args += ["-i", src]
    for png, *_rest in overlays:
        args += ["-loop", "1", "-framerate", "30", "-i", png]
    use_sounds = container != "gif" and bool(sounds)
    first_snd = 1 + len(overlays)
    if use_sounds:
        span = max(0.1, (trim_end if trim_end > trim_start else duration) - trim_start)
        args += sound_inputs(sounds, has_audio, span)

    chain = ["[0:v]crop=trunc(iw/2)*2:trunc(ih/2)*2[base]"]
    last = "base"
    strip -= strip % 2
    if strip > 0:
        chain.append(f"[{last}]pad=iw:ih+{strip}:0:0:color=black[padded]")
        last = "padded"
    for i, (_png, x, y, timed, a0, b0) in enumerate(overlays):
        enable = ""
        if timed:  # input seeking resets timestamps to 0, so shift by the trim start
            a = max(0.0, a0 - trim_start)
            b = max(a, b0 - trim_start) if b0 > a0 else 1e9
            enable = f":enable='between(t,{a:.3f},{b:.3f})'"
        chain.append(f"[{last}][{i + 1}:v]overlay={int(x)}:{int(y)}:shortest=1{enable}[o{i}]")
        last = f"o{i}"
    if container == "gif":
        chain.append(f"[{last}]fps={int(gif_fps)},scale='min({int(gif_width)},iw)':-1:flags=lanczos,"
                     f"split[a][b];[a]palettegen[p];[b][p]paletteuse[v]")
        return args + ["-filter_complex", ";".join(chain), "-map", "[v]", "-an", dst]
    sf = scale_filter(out_height) or "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    chain.append(f"[{last}]{sf}[v]")
    amap = ["-map", "0:a?"]
    if use_sounds:
        chain += sound_chain(first_snd, sounds, trim_start, has_audio, amix_norm, span)
        amap = ["-map", "[aout]"]
    args += ["-filter_complex", ";".join(chain), "-map", "[v]"] + amap
    args += encode_args(container, quality, audio=True)
    args.append(dst)
    return args


def sound_inputs(sounds, has_audio, span):
    """ffmpeg input arguments for the sound clips (plus a silent base when the video has no audio of its own)."""
    args = []
    for path, _st, _vol, loop in sounds:
        if loop:
            args += ["-stream_loop", "-1"]
        args += ["-i", path]
    if not has_audio:
        args += ["-f", "lavfi", "-t", f"{span:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    return args


def sound_chain(first_snd, sounds, trim_start, has_audio, amix_norm, span):
    """Filter-graph lines that mix every clip onto the base audio, ending in the label [aout]."""
    fmt = "aresample=48000,aformat=channel_layouts=stereo"
    # pad the video's own audio with silence out to the full length, so a track that ends early doesn't end the mix
    base = f"[0:a]{fmt},apad,atrim=duration={span:.3f}[ba]" if has_audio else f"[{first_snd + len(sounds)}:a]{fmt}[ba]"
    chain = [base]
    labels = ["[ba]"]
    for i, (_path, st, vol, _loop) in enumerate(sounds):
        shift = st - trim_start  # seconds after the start of the output
        f = [fmt, f"volume={max(0, vol) / 100.0:.3f}"]
        if shift < 0:  # starts before the trim point: cut off the part that's already gone
            f.append(f"atrim=start={-shift:.3f}")
            f.append("asetpts=PTS-STARTPTS")
            shift = 0
        ms = int(shift * 1000)
        f.append(f"adelay={ms}|{ms}")
        chain.append(f"[{first_snd + i}:a]{','.join(f)}[s{i}]")
        labels.append(f"[s{i}]")
    if amix_norm:
        chain.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0[aout]")
    else:  # older ffmpeg (before 4.4) can't turn normalising off: undo its volume drop instead
        chain.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first,volume={len(labels)}[aout]")
    return chain


def build_preview_audio_args(src, t0, duration, sounds=(), has_audio=True, amix_norm=True,
                             sink=("-f", "pulse", "-ac", "2", "Grabbit preview")):
    """ffmpeg arguments that play the video's sound plus the added clips from `t0`, or None if there's nothing to hear."""
    if not sounds and not has_audio:
        return None
    args = ["-v", "error", "-ss", f"{t0:.3f}", "-i", src]
    if sounds:
        span = max(0.1, duration - t0)
        args += sound_inputs(sounds, has_audio, span)
        args += ["-filter_complex", ";".join(sound_chain(1, sounds, t0, has_audio, amix_norm, span)), "-map", "[aout]"]
    else:
        args += ["-map", "0:a:0"]
    return args + ["-vn"] + list(sink)


_AMIX_NORM = None


def amix_has_normalize():
    """Does this ffmpeg's amix filter have the `normalize` option (ffmpeg 4.4+)?"""
    global _AMIX_NORM
    if _AMIX_NORM is None:
        try:
            out = subprocess.run(["ffmpeg", "-hide_banner", "-h", "filter=amix"], capture_output=True, text=True,
                                 timeout=10).stdout
            _AMIX_NORM = "normalize" in out
        except (OSError, subprocess.SubprocessError):
            _AMIX_NORM = False
    return _AMIX_NORM


def has_audio_stream(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                              "-of", "csv=p=0", path], capture_output=True, text=True, timeout=15).stdout
        return bool(out.strip())
    except (OSError, subprocess.SubprocessError):
        return True


def ffmpeg_time(sec):
    sec = max(0.0, sec)
    return f"{int(sec // 60):02d}:{sec % 60:04.1f}"


# ====================================================================== drawing (Qt)
def render_item(it, video_w):
    """The element as a transparent image at the video's own resolution, or None."""
    width = max(10, int(video_w * it.width_pct / 100.0))
    if it.kind == "image":
        img = QtGui.QImage(it.path)
        if img.isNull():
            return None
        return img.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation).convertToFormat(
            QtGui.QImage.Format.Format_ARGB32)
    if not it.text.strip():
        return None
    font = QtGui.QFont(it.font) if it.font else QtGui.QFont()
    font.setPixelSize(max(6, int(it.size)))
    font.setBold(it.bold)
    font.setItalic(it.italic)
    doc = QtGui.QTextDocument()
    doc.setDefaultFont(font)
    doc.setDocumentMargin(0)
    doc.setTextWidth(max(10, width - 2 * it.pad))
    body = html.escape(it.text).replace("\n", "<br>")
    doc.setHtml(f'<div align="{it.align}" style="color:{it.color};">{body}</div>')
    h = int(doc.size().height()) + 2 * it.pad
    h += h % 2
    img = QtGui.QImage(width, h, QtGui.QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing)
    bg = QtGui.QColor(it.bg)
    bg.setAlpha(int(255 * it.bg_opacity / 100))
    p.fillRect(QtCore.QRectF(0, 0, width, h), bg)
    p.translate(it.pad, it.pad)
    doc.drawContents(p)
    p.end()
    return img


class PreviewLabel(QtWidgets.QLabel):
    pressed = Signal(object)
    moved = Signal(object)

    def mousePressEvent(self, ev):
        self.pressed.emit(ev.position())

    def mouseMoveEvent(self, ev):
        self.moved.emit(ev.position())


class Timeline(QtWidgets.QWidget):
    """One lane per sound file; each copy of it is a bar. Drag a bar to move it, double-click a lane to add a copy."""
    picked = Signal(int)
    moved = Signal(int, float)
    duplicate = Signal(int, float)   # (a sound in that lane, time to put the copy at)
    LANE = 18

    def __init__(self, duration, sounds):
        super().__init__()
        self.dur, self.sounds, self.sel, self.t = duration, sounds, -1, 0.0
        self.trim_a, self.trim_b = 0.0, 0.0
        self.va, self.vb = 0.0, duration   # the stretch of the video currently shown
        self._grab = 0.0
        self.lanes = []
        self.sync()

    def sync(self):
        self.lanes = []
        for s in self.sounds:
            if s.path not in self.lanes:
                self.lanes.append(s.path)
        self.setFixedHeight(6 + self.LANE * max(1, len(self.lanes)))
        self.update()

    def _x(self, t):
        return (t - self.va) / max(0.001, self.vb - self.va) * max(1, self.width())

    def _bar(self, s):
        x0 = self._x(s.start)
        end = self.vb if (s.loop or s.length <= 0) else min(self.vb, s.start + s.length)
        return x0, max(6.0, self._x(end) - x0)

    def paintEvent(self, _ev):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor("#1b1b1b"))
        if not self.sounds:
            p.setPen(QtGui.QColor("#777"))
            p.drawText(self.rect().adjusted(8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Sounds show up here")
        for i, s in enumerate(self.sounds):
            x, w = self._bar(s)
            r = QtCore.QRectF(x, 3 + self.lanes.index(s.path) * self.LANE, w, self.LANE - 3)
            p.fillRect(r, QtGui.QColor("#3aa0ff" if i == self.sel else "#2f6f9f"))
            p.setPen(QtGui.QColor("white"))
            p.drawText(r.adjusted(4, 0, -2, 0), Qt.AlignmentFlag.AlignVCenter, s.label)
        # the parts that will be cut out when you export
        cut = QtGui.QColor(0, 0, 0, 170)
        w = self.width()
        if self.trim_a > 0:
            p.fillRect(QtCore.QRectF(0, 0, self._x(self.trim_a), self.height()), cut)
        if self.trim_b > 0:
            xb = self._x(self.trim_b)
            p.fillRect(QtCore.QRectF(xb, 0, w - xb, self.height()), cut)
        p.setPen(QtGui.QPen(QtGui.QColor("#ffcc33"), 2))
        for t in (self.trim_a, self.trim_b):
            if t > 0:
                p.drawLine(int(self._x(t)), 0, int(self._x(t)), self.height())
        x = self._x(self.t)
        p.setPen(QtGui.QPen(QtGui.QColor("#ff5555"), 1))
        p.drawLine(int(x), 0, int(x), self.height())
        p.end()

    def _time(self, x):
        return self.va + x / max(1, self.width()) * (self.vb - self.va)

    def _hit(self, pos):
        lane = int((pos.y() - 3) // self.LANE)
        if not 0 <= lane < len(self.lanes):
            return -1, None
        path = self.lanes[lane]
        hit = -1
        for i, s in enumerate(self.sounds):  # later bars are drawn on top, so the last match wins
            if s.path == path:
                x, w = self._bar(s)
                if x <= pos.x() <= x + w:
                    hit = i
        return hit, path

    def mousePressEvent(self, ev):
        i, _path = self._hit(ev.position())
        if i >= 0:
            self.sel = i
            self._grab = self._time(ev.position().x()) - self.sounds[i].start
            self.picked.emit(i)
            self.update()

    def mouseMoveEvent(self, ev):
        if 0 <= self.sel < len(self.sounds):
            t = self._time(ev.position().x()) - self._grab
            self.moved.emit(self.sel, max(0.0, min(t, self.dur - 0.1)))

    def mouseDoubleClickEvent(self, ev):
        _i, path = self._hit(ev.position())
        if path is not None:
            last = max(i for i, s in enumerate(self.sounds) if s.path == path)
            self.duplicate.emit(last, max(0.0, min(self._time(ev.position().x()), self.dur - 0.1)))


# ====================================================================== window
class VideoEditor(QtWidgets.QWidget):
    saved = Signal(str, str)   # new path, original path
    closed = Signal(object)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.setWindowTitle(f"Edit video — {os.path.basename(path)}")
        self.setWindowIcon(app_icon())
        self.resize(1280, 760)
        self.w, self.h, self.dur = probe_video(path)
        self.w = self.w or 1280
        self.h = self.h or 720
        self.dur = max(self.dur, 0.1)
        self.items = []
        self.sel = None
        self.sounds = []
        self.snd_sel = -1
        self.has_audio = has_audio_stream(path)
        self._img = {}              # id(item) -> rendered QImage at video resolution
        self._loading = False
        self.trim_a, self.trim_b = 0.0, 0.0
        self._frame = None
        self._frame_t = 0.0
        self._req = 0
        self._proc = None
        self._play = None           # playback ffmpeg (picture)
        self._aplay = None          # the sound player
        self._arender = None        # ffmpeg mixing the preview sound to a temp file
        self._wav = ""
        self._spreview = None       # previewing a single sound file
        self._sperr = ""
        self._spquit = False
        self._aerr = ""
        self._aquit = False
        self._play_buf = bytearray()
        self._play_n = 0
        self._play_t0 = 0.0
        self._disp = QtCore.QRect()
        self._drag = None
        self._export = None
        self._export_dst = None
        self._exporting = False
        self._tmp = []
        self._cancelled = False
        self.fx = None  # retro effect settings, or None
        self._stage2 = None  # arguments of the effect pass that follows the normal export
        self._play_fps = PLAY_FPS
        self._build_ui()
        if not self.has_audio:
            self.status.setText("This video has no sound of its own; added sounds will play over silence.")
        self._debounce = QtCore.QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._fetch_frame)
        self._select(None)
        self._seek(0.0)

    # ------------------------------------------------------------ UI
    def _build_ui(self):
        root = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        root.addLayout(left, 1)
        self.view = PreviewLabel("Loading preview…")
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setMinimumSize(480, 270)
        self.view.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Ignored)
        self.view.setStyleSheet("background:#111; color:#888;")
        self.view.pressed.connect(self._mouse_press)
        self.view.moved.connect(self._mouse_move)
        left.addWidget(self.view, 1)

        row0 = QtWidgets.QHBoxLayout()
        self.play_btn = QtWidgets.QPushButton("▶  Play")
        self.play_btn.setFixedWidth(90)
        self.play_btn.clicked.connect(self._toggle_play)
        self.slider = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, int(self.dur * 1000))
        self.slider.valueChanged.connect(self._slider_moved)
        row0.addWidget(self.play_btn)
        row0.addWidget(self.slider, 1)
        left.addLayout(row0)
        trow = QtWidgets.QHBoxLayout()
        spacer = QtWidgets.QWidget()
        spacer.setFixedWidth(90)
        self.timeline = Timeline(self.dur, self.sounds)
        self.timeline.picked.connect(self._snd_select)
        self.timeline.moved.connect(self._snd_moved)
        self.timeline.duplicate.connect(self._snd_copy)
        trow.addWidget(spacer)
        trow.addWidget(self.timeline, 1)
        left.addLayout(trow)

        row = QtWidgets.QHBoxLayout()
        self.time_lbl = QtWidgets.QLabel()
        row.addWidget(self.time_lbl)
        row.addStretch(1)
        self.trim_lbl = QtWidgets.QLabel()
        row.addWidget(self.trim_lbl)
        for label, fn in (("[ Start here", lambda: self._set_trim(a=self.slider.value() / 1000.0)),
                          ("End here ]", lambda: self._set_trim(b=self.slider.value() / 1000.0)),
                          ("Clear trim", lambda: self._set_trim(a=0.0, b=0.0))):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)
        self.clip_only = QtWidgets.QCheckBox("Show only the clip I'm keeping (slider and timeline shrink to the trim)")
        self.clip_only.setChecked(True)
        self.clip_only.toggled.connect(lambda _on: self._apply_view())
        left.addWidget(self.clip_only)
        hint = QtWidgets.QLabel("Tip: click a box or logo in the preview and drag it where you want it.")
        hint.setStyleSheet("color: gray;")
        left.addWidget(hint)

        side_w = QtWidgets.QWidget()
        side = QtWidgets.QVBoxLayout(side_w)
        side.setContentsMargins(0, 0, 8, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(370)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(side_w)
        root.addWidget(scroll)

        # ---- retro effects
        fbox = QtWidgets.QGroupBox("Retro effect")
        fv = QtWidgets.QVBoxLayout(fbox)
        self.fx_pick = QtWidgets.QComboBox()
        self.fx_pick.setToolTip("Pick a look. Scrub or play to preview it; Export bakes it in and keeps the sound.")
        self.fx_pick.addItem("None", None)
        for label, key in MENU:
            self.fx_pick.addItem(label, key)
        fv.addWidget(self.fx_pick)
        self.fx_more = QtWidgets.QWidget()
        mv = QtWidgets.QVBoxLayout(self.fx_more)
        mv.setContentsMargins(0, 0, 0, 0)
        rate = QtWidgets.QFormLayout()
        self.fx_rate = QtWidgets.QComboBox()
        self.fx_rate.setToolTip("Lower numbers give the jerky motion of an old game.")
        for label, value in (("smooth", 0), ("15", 15), ("12", 12), ("8 (old game)", 8),
                             ("5 (struggling PC)", 5), ("3 (slideshow)", 3)):
            self.fx_rate.addItem(label, value)
        self.fx_rate.currentIndexChanged.connect(lambda _i: self._fx_rate_changed())
        rate.addRow("Frame rate", self.fx_rate)
        mv.addLayout(rate)
        self.fx_controls = None  # built the first time a look is picked
        fv.addWidget(self.fx_more)
        self.fx_more.hide()
        self.fx_pick.currentIndexChanged.connect(lambda _i: self._fx_picked())
        side.addWidget(fbox)

        # ---- element list
        box = QtWidgets.QGroupBox("Elements on the video")
        v = QtWidgets.QVBoxLayout(box)
        self.list = QtWidgets.QListWidget()
        self.list.setFixedHeight(100)
        self.list.currentRowChanged.connect(self._list_row)
        v.addWidget(self.list)
        r = QtWidgets.QHBoxLayout()
        for label, fn in (("+ Text box", self._add_text), ("+ Logo…", self._add_logo), ("Delete", self._delete)):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(lambda _c=False, f=fn: f())
            r.addWidget(b)
        v.addLayout(r)
        side.addWidget(box)

        # ---- properties
        self.props = QtWidgets.QGroupBox("Selected element")
        pv = QtWidgets.QVBoxLayout(self.props)
        self.text_props = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(self.text_props)
        f.setContentsMargins(0, 0, 0, 0)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setFixedHeight(64)
        self.text.textChanged.connect(self._changed)
        f.addRow(self.text)
        self.font_box = QtWidgets.QFontComboBox()
        self.font_box.setWritingSystem(QtGui.QFontDatabase.WritingSystem.Latin)
        self.font_box.currentFontChanged.connect(lambda _f: self._changed())
        f.addRow("Font", self.font_box)
        line = QtWidgets.QHBoxLayout()
        self.size = QtWidgets.QSpinBox()
        self.size.setRange(8, 600)
        self.size.setSuffix(" px")
        self.size.valueChanged.connect(lambda _v: self._changed())
        self.bold = QtWidgets.QCheckBox("B")
        self.italic = QtWidgets.QCheckBox("I")
        for c in (self.bold, self.italic):
            c.toggled.connect(lambda _on: self._changed())
        line.addWidget(self.size)
        line.addWidget(self.bold)
        line.addWidget(self.italic)
        f.addRow("Size", line)
        colors = QtWidgets.QHBoxLayout()
        self.color_btn = QtWidgets.QPushButton("Text")
        self.bg_btn = QtWidgets.QPushButton("Background")
        self.color_btn.clicked.connect(lambda: self._pick("color"))
        self.bg_btn.clicked.connect(lambda: self._pick("bg"))
        colors.addWidget(self.color_btn)
        colors.addWidget(self.bg_btn)
        f.addRow("Colours", colors)
        self.opacity = QtWidgets.QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix(" %")
        self.opacity.valueChanged.connect(lambda _v: self._changed())
        f.addRow("Background opacity", self.opacity)
        self.align = QtWidgets.QComboBox()
        for key, label in (("left", "Left"), ("center", "Centre"), ("right", "Right")):
            self.align.addItem(label, key)
        self.align.currentIndexChanged.connect(lambda _i: self._changed())
        f.addRow("Align text", self.align)
        self.pad = QtWidgets.QSpinBox()
        self.pad.setRange(0, 200)
        self.pad.setSuffix(" px")
        self.pad.valueChanged.connect(lambda _v: self._changed())
        f.addRow("Padding", self.pad)
        pv.addWidget(self.text_props)

        g = QtWidgets.QFormLayout()
        self.width = QtWidgets.QSpinBox()
        self.width.setRange(3, 100)
        self.width.setSuffix(" % of video width")
        self.width.valueChanged.connect(lambda _v: self._changed())
        g.addRow("Width", self.width)
        self.timed = QtWidgets.QCheckBox("Only show between (seconds)")
        self.timed.toggled.connect(lambda _on: self._changed())
        g.addRow(self.timed)
        tr = QtWidgets.QHBoxLayout()
        self.t_from = QtWidgets.QDoubleSpinBox()
        self.t_to = QtWidgets.QDoubleSpinBox()
        for sp in (self.t_from, self.t_to):
            sp.setRange(0.0, self.dur)
            sp.setDecimals(1)
            sp.valueChanged.connect(lambda _v: self._changed())
        now_a = QtWidgets.QPushButton("now")
        now_b = QtWidgets.QPushButton("now")
        now_a.clicked.connect(lambda: self.t_from.setValue(self.slider.value() / 1000.0))
        now_b.clicked.connect(lambda: self.t_to.setValue(self.slider.value() / 1000.0))
        for wdg in (self.t_from, now_a, QtWidgets.QLabel("to"), self.t_to, now_b):
            tr.addWidget(wdg)
        g.addRow(tr)
        pv.addLayout(g)
        side.addWidget(self.props)

        # ---- sounds
        sbox = QtWidgets.QGroupBox("Sounds (mixed over the original audio)")
        sv = QtWidgets.QVBoxLayout(sbox)
        self.snd_list = QtWidgets.QListWidget()
        self.snd_list.setFixedHeight(100)
        self.snd_list.currentRowChanged.connect(lambda r: self._snd_select(r, from_list=True))
        sv.addWidget(self.snd_list)
        sr = QtWidgets.QHBoxLayout()
        for label, fn in (("+ Sound…", self._add_sound), ("Add another copy", self._copy_here), ("Delete", self._delete_sound)):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(lambda _c=False, f=fn: f())
            sr.addWidget(b)
        sv.addLayout(sr)
        sr2 = QtWidgets.QHBoxLayout()
        self.snd_play_btn = QtWidgets.QPushButton("▶  Preview sound")
        self.snd_play_btn.clicked.connect(self._preview_sound)
        rn = QtWidgets.QPushButton("Rename…")
        rn.clicked.connect(self._rename_sound)
        sr2.addWidget(self.snd_play_btn)
        sr2.addWidget(rn)
        sv.addLayout(sr2)
        tip = QtWidgets.QLabel("Double-click a sound's row on the timeline to drop another copy there; drag a bar to move it.")
        tip.setWordWrap(True)
        tip.setStyleSheet("color: gray;")
        sv.addWidget(tip)
        self.snd_props = QtWidgets.QWidget()
        sf = QtWidgets.QFormLayout(self.snd_props)
        sf.setContentsMargins(0, 0, 0, 0)
        st = QtWidgets.QHBoxLayout()
        self.snd_start = QtWidgets.QDoubleSpinBox()
        self.snd_start.setRange(0.0, self.dur)
        self.snd_start.setDecimals(1)
        self.snd_start.setSuffix(" s")
        self.snd_start.valueChanged.connect(lambda _v: self._snd_changed())
        snow = QtWidgets.QPushButton("now")
        snow.clicked.connect(lambda: self.snd_start.setValue(self.slider.value() / 1000.0))
        st.addWidget(self.snd_start)
        st.addWidget(snow)
        sf.addRow("Starts at", st)
        self.snd_vol = QtWidgets.QSpinBox()
        self.snd_vol.setRange(0, 300)
        self.snd_vol.setSuffix(" %")
        self.snd_vol.valueChanged.connect(lambda _v: self._snd_changed())
        sf.addRow("Volume", self.snd_vol)
        self.snd_loop = QtWidgets.QCheckBox("Repeat until the end (background tracks)")
        self.snd_loop.toggled.connect(lambda _on: self._snd_changed())
        sf.addRow(self.snd_loop)
        sv.addWidget(self.snd_props)
        self.snd_props.setEnabled(False)
        side.addWidget(sbox)

        # ---- export
        out = QtWidgets.QGroupBox("Export")
        o = QtWidgets.QFormLayout(out)
        self.strip = QtWidgets.QSpinBox()
        self.strip.setRange(0, 2000)
        self.strip.setSuffix(" px")
        self.strip.setToolTip("Adds a black bar under the video so boxes and logos can sit below the picture.")
        self.strip.valueChanged.connect(lambda _v: self._strip_changed())
        o.addRow("Black strip below video", self.strip)
        self.fmt = QtWidgets.QComboBox()
        for x in FORMATS:
            self.fmt.addItem(x.upper() if x != "gif" else "GIF (animated)", x)
        cur = config.get("video_format")
        self.fmt.setCurrentIndex(FORMATS.index(cur) if cur in FORMATS else 0)
        o.addRow("Format", self.fmt)
        self.res = QtWidgets.QComboBox()
        for label, hgt in (("Original", 0), ("1080p", 1080), ("720p", 720), ("480p", 480)):
            self.res.addItem(label, hgt)
        for i in range(self.res.count()):
            if self.res.itemData(i) == config.get("video_height"):
                self.res.setCurrentIndex(i)
        o.addRow("Resolution", self.res)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.hide()
        o.addRow(self.progress)
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        o.addRow(self.status)
        btns = QtWidgets.QHBoxLayout()
        self.go = QtWidgets.QPushButton("Export new copy")
        self.go.setDefault(True)
        self.go.clicked.connect(self.export)
        self.cancel = QtWidgets.QPushButton("Cancel")
        self.cancel.clicked.connect(self._cancel_export)
        self.cancel.hide()
        btns.addWidget(self.go)
        btns.addWidget(self.cancel)
        o.addRow(btns)
        side.addWidget(out)
        side.addStretch(1)
        self._update_labels()

    # ------------------------------------------------------------ retro effect
    def _fx_picked(self):
        key = self.fx_pick.currentData()
        if key:
            try:
                from .effects import settings
                from .effects.panel import EffectControls
            except ImportError:
                self.fx_pick.setCurrentIndex(0)
                self._warn("Effects need NumPy:\n\nsudo apt install python3-numpy")
                return
            self.fx = settings(key)
            if self.fx_controls is None:
                self.fx_controls = EffectControls()
                self.fx_controls.changed.connect(self._fx_tweaked)
                self.fx_more.layout().addWidget(self.fx_controls)
            self.fx_controls.load(self.fx)
        else:
            self.fx = None
        self.fx_more.setVisible(self.fx is not None)
        self._redraw()

    def _fx_tweaked(self, values):
        self.fx = values
        self._redraw()

    def _fx_rate_changed(self):
        if self._play is not None:
            self._stop_play()

    # ------------------------------------------------------------ elements
    def _canvas_h(self):
        return self.h - self.h % 2 + (self.strip.value() - self.strip.value() % 2)

    def _render(self, it):
        img = render_item(it, self.w)
        if img is None:
            self._img.pop(id(it), None)
        else:
            self._img[id(it)] = img
        return img

    def _label(self, it):
        if it.kind == "image":
            return "Logo: " + os.path.basename(it.path)
        first = it.text.strip().splitlines()[0] if it.text.strip() else "(empty)"
        return "Text: " + first[:28]

    def _refresh_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for it in self.items:
            self.list.addItem(self._label(it))
        if self.sel is not None:
            self.list.setCurrentRow(self.items.index(self.sel))
        self.list.blockSignals(False)

    def _add_text(self):
        it = Item(kind="text", font=QtGui.QFont().family(), size=max(18, self.h // 18))
        img = self._render(it)
        it.x = 0
        it.y = max(0, self._canvas_h() - (img.height() if img else 0))
        self.items.append(it)
        self._select(it)

    def _add_logo(self):
        path, _f = QtWidgets.QFileDialog.getOpenFileName(
            self, "Choose a logo", os.path.expanduser("~"), "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if not path:
            return
        it = Item(kind="image", path=path, width_pct=15)
        img = self._render(it)
        if img is None:
            QtWidgets.QMessageBox.warning(self, "Grabbit", "Couldn't read that image.")
            return
        margin = int(self.w * 0.02)
        it.x = max(0, self.w - img.width() - margin)
        it.y = margin
        self.items.append(it)
        self._select(it)

    def _delete(self):
        if self.sel is not None:
            self._img.pop(id(self.sel), None)
            self.items.remove(self.sel)
            self._select(self.items[-1] if self.items else None)

    def _list_row(self, row):
        self._select(self.items[row] if 0 <= row < len(self.items) else None, from_list=True)

    def _select(self, it, from_list=False):
        self.sel = it
        if not from_list:
            self._refresh_list()
        self.props.setEnabled(it is not None)
        self.text_props.setVisible(it is not None and it.kind == "text")
        if it is not None:
            self._loading = True
            self.text.setPlainText(it.text)
            self.font_box.setCurrentFont(QtGui.QFont(it.font or QtGui.QFont().family()))
            self.size.setValue(it.size)
            self.bold.setChecked(it.bold)
            self.italic.setChecked(it.italic)
            self.opacity.setValue(it.bg_opacity)
            self.pad.setValue(it.pad)
            self.align.setCurrentIndex(max(0, self.align.findData(it.align)))
            self.width.setValue(it.width_pct)
            self.timed.setChecked(it.timed)
            self.t_from.setValue(it.start)
            self.t_to.setValue(it.end if it.end else self.dur)
            self._paint_buttons()
            self._loading = False
        self._redraw()

    def _paint_buttons(self):
        if self.sel is None:
            return
        for btn, col in ((self.color_btn, self.sel.color), (self.bg_btn, self.sel.bg)):
            c = QtGui.QColor(col)
            btn.setStyleSheet(f"background:{col}; color:{'#000' if c.lightness() > 128 else '#fff'};")

    def _pick(self, which):
        if self.sel is None:
            return
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(getattr(self.sel, which)), self, "Pick a colour")
        if c.isValid():
            setattr(self.sel, which, c.name())
            self._paint_buttons()
            self._changed()

    def _changed(self):
        it = self.sel
        if it is None or self._loading:
            return
        if it.kind == "text":
            it.text = self.text.toPlainText()
            it.font = self.font_box.currentFont().family()
            it.size = self.size.value()
            it.bold = self.bold.isChecked()
            it.italic = self.italic.isChecked()
            it.bg_opacity = self.opacity.value()
            it.pad = self.pad.value()
            it.align = self.align.currentData()
        it.width_pct = self.width.value()
        it.timed = self.timed.isChecked()
        it.start, it.end = self.t_from.value(), self.t_to.value()
        self._render(it)
        row = self.items.index(it)
        if self.list.item(row) is not None and self.list.item(row).text() != self._label(it):
            self.list.item(row).setText(self._label(it))
        self._redraw()

    def _strip_changed(self):
        self._redraw()

    # ------------------------------------------------------------ sounds
    def _add_sound(self):
        path, _f = QtWidgets.QFileDialog.getOpenFileName(
            self, "Choose a sound", os.path.expanduser("~"), "Audio (*.mp3 *.wav *.ogg *.flac *.m4a *.aac *.opus)")
        if not path:
            return
        _w, _h, length = probe_video(path)
        if length <= 0:
            QtWidgets.QMessageBox.warning(self, "Grabbit", "Couldn't read that audio file.")
            return
        sd = Sound(path=path, start=self.slider.value() / 1000.0, length=length)
        self.sounds.append(sd)
        self._snd_refresh()
        self._snd_select(len(self.sounds) - 1)

    def _snd_copy(self, idx, t):
        """Another instance of the same sound at time `t` (same volume and repeat settings)."""
        if not 0 <= idx < len(self.sounds):
            return
        src = self.sounds[idx]
        self.sounds.append(Sound(path=src.path, start=round(t, 1), volume=src.volume, loop=src.loop, length=src.length, name=src.name))
        self._snd_refresh()
        self._snd_select(len(self.sounds) - 1)

    def _copy_here(self):
        """The button: copy the selected sound to wherever the slider is now."""
        if 0 <= self.snd_sel < len(self.sounds):
            self._snd_copy(self.snd_sel, self.slider.value() / 1000.0)
        else:
            self.status.setText("Pick a sound in the list first.")

    def _preview_sound(self):
        """Play just this sound file through the speakers; click again to stop."""
        if self._spreview is not None:
            self._kill_spreview()
            return
        if not 0 <= self.snd_sel < len(self.sounds):
            self.status.setText("Pick a sound in the list first.")
            return
        sd = self.sounds[self.snd_sel]
        p = QtCore.QProcess(self)
        self._spreview = p
        self._sperr = ""
        p.readyReadStandardError.connect(lambda: setattr(self, "_sperr", self._sperr + bytes(p.readAllStandardError()).decode(errors="replace")))
        p.finished.connect(lambda code, _s, pr=p: self._spreview_done(pr, code))
        prog, argv = self._player_cmd(sd.path, max(0, sd.volume) / 100.0)
        p.start(prog, argv)
        self.snd_play_btn.setText("■  Stop preview")

    def _spreview_done(self, proc, code):
        proc.deleteLater()
        if proc is self._spreview:
            self._spreview = None
            self.snd_play_btn.setText("▶  Preview sound")
            if code != 0 and not self._spquit:
                self._warn("Couldn't play that sound:\n\n" + self._sperr.strip()[-300:])
        self._spquit = False

    def _kill_spreview(self):  # also used when starting the video preview
        p = self._spreview
        if p is not None:
            self._spquit = True
            p.kill()

    def _rename_sound(self):
        if not 0 <= self.snd_sel < len(self.sounds):
            self.status.setText("Pick a sound in the list first.")
            return
        sd = self.sounds[self.snd_sel]
        text, ok = QtWidgets.QInputDialog.getText(self, "Rename sound", "Name shown on the timeline:", text=sd.label)
        if ok and text.strip():
            sd.name = text.strip()
            self._snd_refresh()

    def _delete_sound(self):
        if 0 <= self.snd_sel < len(self.sounds):
            del self.sounds[self.snd_sel]
            self._snd_refresh()
            self._snd_select(len(self.sounds) - 1)

    def _snd_refresh(self):
        self.snd_list.blockSignals(True)
        self.snd_list.clear()
        for sd in self.sounds:
            self.snd_list.addItem(f"{sd.label}  @ {ffmpeg_time(sd.start)}{'  (repeats)' if sd.loop else ''}")
        if 0 <= self.snd_sel < len(self.sounds):
            self.snd_list.setCurrentRow(self.snd_sel)
        self.snd_list.blockSignals(False)
        self.timeline.sel = self.snd_sel
        self.timeline.sync()

    def _snd_select(self, row, from_list=False):
        self.snd_sel = row if 0 <= row < len(self.sounds) else -1
        self.snd_props.setEnabled(self.snd_sel >= 0)
        if self.snd_sel >= 0:
            sd = self.sounds[self.snd_sel]
            self._loading = True
            self.snd_start.setValue(sd.start)
            self.snd_vol.setValue(sd.volume)
            self.snd_loop.setChecked(sd.loop)
            self._loading = False
        if not from_list:
            self._snd_refresh()
        self.timeline.sel = self.snd_sel
        self.timeline.update()

    def _snd_changed(self):
        if self._loading or not 0 <= self.snd_sel < len(self.sounds):
            return
        sd = self.sounds[self.snd_sel]
        sd.start, sd.volume, sd.loop = self.snd_start.value(), self.snd_vol.value(), self.snd_loop.isChecked()
        self._snd_refresh()

    def _snd_moved(self, row, start):
        if 0 <= row < len(self.sounds):
            self.sounds[row].start = round(start, 1)
            self._loading = True
            self.snd_start.setValue(self.sounds[row].start)
            self._loading = False
            self._snd_refresh()

    # ------------------------------------------------------------ dragging
    def _to_canvas(self, pos):
        r = self._disp
        if r.width() <= 0:
            return None
        cw, ch = self.w - self.w % 2, self._canvas_h()
        return ((pos.x() - r.x()) * cw / r.width(), (pos.y() - r.y()) * ch / r.height())

    def _item_at(self, cx, cy):
        for it in reversed(self.items):
            img = self._img.get(id(it))
            if img is not None and it.x <= cx <= it.x + img.width() and it.y <= cy <= it.y + img.height():
                return it
        return None

    def _mouse_press(self, pos):
        pt = self._to_canvas(pos)
        if pt is None:
            return
        it = self._item_at(*pt)
        if it is not None:
            if it is not self.sel:
                self._select(it)
            self._drag = (pt[0] - it.x, pt[1] - it.y)
        else:
            self._drag = None

    def _mouse_move(self, pos):
        if self._drag is None or self.sel is None:
            return
        pt = self._to_canvas(pos)
        img = self._img.get(id(self.sel))
        if pt is None or img is None:
            return
        cw, ch = self.w - self.w % 2, self._canvas_h()
        self.sel.x = int(max(0, min(pt[0] - self._drag[0], cw - img.width())))
        self.sel.y = int(max(0, min(pt[1] - self._drag[1], ch - img.height())))
        self._redraw()

    # ------------------------------------------------------------ time / trim
    def _view_range(self):
        if self.clip_only.isChecked() and (self.trim_a > 0 or self.trim_b > 0):
            return self.trim_a, (self.trim_b if self.trim_b else self.dur)
        return 0.0, self.dur

    def _apply_view(self):
        """Shrink the slider and timeline to the kept clip (or show the whole video again)."""
        va, vb = self._view_range()
        t = min(max(self.slider.value() / 1000.0, va), vb)
        self.slider.blockSignals(True)
        self.slider.setRange(int(va * 1000), int(vb * 1000))
        self.slider.setValue(int(t * 1000))
        self.slider.blockSignals(False)
        self.timeline.va, self.timeline.vb = va, max(vb, va + 0.1)
        self._seek(t)

    def _update_labels(self):
        t = self.slider.value() / 1000.0
        va, vb = self._view_range()
        self.timeline.t = t
        clip_view = (va, vb) != (0.0, self.dur)
        self.timeline.trim_a, self.timeline.trim_b = (0.0, 0.0) if clip_view else (self.trim_a, self.trim_b)
        self.timeline.update()
        self.time_lbl.setText(f"{ffmpeg_time(t - va)} / {ffmpeg_time(vb - va)}" if clip_view
                              else f"{ffmpeg_time(t)} / {ffmpeg_time(self.dur)}")
        a, b = self.trim_a, self.trim_b
        self.trim_lbl.setText("Trim: whole video" if not a and not b else
                              f"Keeping {ffmpeg_time(a)} → {ffmpeg_time(b) if b else 'end'} of the original")

    def _set_trim(self, a=None, b=None):
        if a is not None:
            self.trim_a = a
        if b is not None:
            self.trim_b = b
        if self.trim_b and self.trim_b <= self.trim_a:
            self.trim_b = 0.0
        self._apply_view()

    # ------------------------------------------------------------ preview frames
    def _slider_moved(self, v):
        if self._play is not None:
            return  # the slider is being driven by playback
        self._seek(v / 1000.0)

    def _seek(self, t):
        self._update_labels()
        self._frame_t = t
        self._debounce.start()
        self._redraw()

    def _fetch_frame(self):
        if self._proc is not None:
            self._proc.kill()
        self._req += 1
        req = self._req
        proc = QtCore.QProcess(self)
        self._proc = proc
        proc.finished.connect(lambda _c, _s, p=proc, r=req: self._frame_ready(p, r))
        proc.start("ffmpeg", ["-v", "error", "-ss", f"{self._frame_t:.3f}", "-i", self.path, "-frames:v", "1",
                              "-vf", "scale='min(1280,iw)':-2", "-f", "image2pipe", "-vcodec", "png", "-"])

    def _frame_ready(self, proc, req):
        data = proc.readAllStandardOutput()
        if proc is self._proc:
            self._proc = None
        proc.deleteLater()
        if req != self._req or self._play is not None:
            return
        img = QtGui.QImage()
        if img.loadFromData(bytes(data)):
            self._frame = img
            self._redraw()
        elif self._frame is None:
            self.view.setText("Couldn't read a frame from this video.")

    # ------------------------------------------------------------ playback (silent preview)
    def _toggle_play(self):
        if self._play is not None or self._arender is not None:
            self._stop_play()
        else:
            self._start_play()

    def _warn(self, text):
        QtWidgets.QMessageBox.warning(self, "Grabbit", text)

    def _player_cmd(self, path, volume=None):
        """How to play an audio file out loud: ffplay if it's installed, else ffmpeg straight to PulseAudio."""
        af = ["-af", f"volume={volume:.3f}"] if volume is not None else []
        ffplay = QtCore.QStandardPaths.findExecutable("ffplay")
        if ffplay:
            return ffplay, ["-nodisp", "-autoexit", "-loglevel", "error"] + af + [path]
        return "ffmpeg", ["-v", "error", "-i", path] + af + ["-vn", "-f", "pulse", "-ac", "2", "Grabbit preview"]

    def _start_play(self):
        if self._proc is not None:
            self._proc.kill()
        self._req += 1
        t0 = self.slider.value() / 1000.0
        end = self.trim_b if self.trim_b else self.dur
        if t0 < self.trim_a:
            t0 = self.trim_a  # preview only plays the part you're keeping
        if t0 >= end - 0.2:
            t0 = self.trim_a  # at the end: play again from the start
        self._kill_audio()
        self._kill_spreview()
        fd, self._wav = tempfile.mkstemp(prefix="grabbit_preview_", suffix=".wav")
        os.close(fd)
        args = build_preview_audio_args(
            self.path, t0, self.dur, [(sd.path, sd.start, sd.volume, sd.loop) for sd in self.sounds],
            self.has_audio, amix_has_normalize(), sink=("-y", "-f", "wav", self._wav))
        if args is None:  # nothing to hear
            self._cleanup_wav()
            self._launch_video(t0)
            return
        # Mix the sound to a temporary file first (takes a moment), then start picture and sound together.
        r = QtCore.QProcess(self)
        self._arender = r
        self._aerr = ""
        r.readyReadStandardError.connect(lambda: setattr(self, "_aerr", self._aerr + bytes(r.readAllStandardError()).decode(errors="replace")))
        r.finished.connect(lambda code, _s, pr=r, t=t0: self._render_done(pr, code, t))
        r.start("ffmpeg", args)
        self.play_btn.setText("…  Getting ready")

    def _render_done(self, proc, code, t0):
        proc.deleteLater()
        if proc is not self._arender:
            return  # cancelled
        self._arender = None
        ok = code == 0 and os.path.exists(self._wav) and os.path.getsize(self._wav) > 100
        self._launch_video(t0)
        if not ok:
            self._cleanup_wav()
            self._warn("Couldn't mix the preview sound, so it's playing without it:\n\n" + self._aerr.strip()[-300:])
            return
        prog, argv = self._player_cmd(self._wav)
        a = QtCore.QProcess(self)
        self._aplay = a
        self._aquit = False
        self._aerr = ""
        a.readyReadStandardError.connect(lambda: setattr(self, "_aerr", self._aerr + bytes(a.readAllStandardError()).decode(errors="replace")))
        a.finished.connect(lambda code, _s, pr=a: self._audio_finished(pr, code))
        a.start(prog, argv)

    def _launch_video(self, t0):
        pw = max(2, min(PLAY_W, self.w) // 2 * 2)
        ph = max(2, int(round(pw * self.h / self.w)) // 2 * 2)
        self._pw, self._ph = pw, ph
        self._play_t0, self._play_n = t0, 0
        self._play_fps = (self.fx is not None and self.fx_rate.currentData()) or PLAY_FPS
        self._play_buf = bytearray()
        p = QtCore.QProcess(self)
        self._play = p
        p.readyReadStandardOutput.connect(self._play_data)
        p.finished.connect(lambda _c, _s, pr=p: self._play_finished(pr))
        p.start("ffmpeg", ["-v", "error", "-re", "-ss", f"{t0:.3f}", "-i", self.path, "-an",
                           "-vf", f"fps={self._play_fps},scale={pw}:{ph}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        self.play_btn.setText("⏸  Pause")

    def _audio_finished(self, proc, code):
        proc.deleteLater()
        if proc is self._aplay:
            self._aplay = None
            self._cleanup_wav()
            if code != 0 and not self._aquit:
                self._warn("Couldn't play the preview sound:\n\n" + self._aerr.strip()[-300:])

    def _kill_audio(self):
        r, self._arender = self._arender, None
        if r is not None:
            r.kill()
        a, self._aplay = self._aplay, None
        if a is not None:
            self._aquit = True
            a.kill()
        self._cleanup_wav()

    def _cleanup_wav(self):
        w, self._wav = self._wav, ""
        if w:
            try:
                os.remove(w)
            except OSError:
                pass

    def _play_data(self):
        p = self._play
        if p is None:
            return
        self._play_buf += bytes(p.readAllStandardOutput())
        size = self._pw * self._ph * 3
        last = None
        while len(self._play_buf) >= size:
            last = bytes(self._play_buf[:size])
            del self._play_buf[:size]
            self._play_n += 1
        if last is not None:
            self._frame = QtGui.QImage(last, self._pw, self._ph, self._pw * 3, QtGui.QImage.Format.Format_RGB888).copy()
            self._frame_t = min(self.dur, self._play_t0 + self._play_n / float(self._play_fps))
            if self.trim_b and self._frame_t >= self.trim_b:
                self._stop_play()
                return
            self.slider.blockSignals(True)
            self.slider.setValue(int(self._frame_t * 1000))
            self.slider.blockSignals(False)
            self._update_labels()
            self._redraw()

    def _stop_play(self):
        p, self._play = self._play, None
        self._kill_audio()
        if p is not None:
            p.kill()
        self.play_btn.setText("▶  Play")
        self._seek(self.slider.value() / 1000.0)  # re-fetch a sharp frame

    def _play_finished(self, proc):
        proc.deleteLater()
        if proc is self._play:
            self._play = None  # the sound (if any) is left to finish by itself
            self.play_btn.setText("▶  Play")
            self._seek(self.slider.value() / 1000.0)

    # ------------------------------------------------------------ compose preview
    def _composed(self):
        if self._frame is None:
            return None
        fr = self._frame
        f = fr.width() / float(self.w - self.w % 2)
        strip = int(round((self.strip.value() - self.strip.value() % 2) * f))
        out = QtGui.QImage(fr.width(), fr.height() + strip, QtGui.QImage.Format.Format_ARGB32)
        out.fill(QtGui.QColor("black"))
        p = QtGui.QPainter(out)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(0, 0, fr)
        t = self._frame_t
        for it in self.items:
            img = self._img.get(id(it))
            if img is None:
                continue
            if it.timed and not (it.start <= t <= (it.end if it.end > it.start else 1e9)):
                continue
            small = img.scaledToWidth(max(1, int(round(img.width() * f))), Qt.TransformationMode.SmoothTransformation)
            p.drawImage(int(round(it.x * f)), int(round(it.y * f)), small)
        if self.fx is not None:
            from .effects.qimage import apply_to_image

            p.end()
            out = apply_to_image(out, self.fx)
            p = QtGui.QPainter(out)
        if self.sel is not None and id(self.sel) in self._img:
            img = self._img[id(self.sel)]
            pen = QtGui.QPen(QtGui.QColor("#33aaff"), max(2.0, fr.width() / 400.0), Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QtCore.QRectF(self.sel.x * f, self.sel.y * f, img.width() * f, img.height() * f))
        p.end()
        return out

    def _redraw(self):
        img = self._composed()
        if img is None:
            return
        pm = QtGui.QPixmap.fromImage(img).scaled(
            self.view.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.view.setPixmap(pm)
        self._disp = QtCore.QRect((self.view.width() - pm.width()) // 2, (self.view.height() - pm.height()) // 2,
                                  pm.width(), pm.height())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._redraw()

    # ------------------------------------------------------------ export
    def export(self):
        if self._exporting:
            return
        if self._play is not None:
            self._stop_play()
        fmt = self.fmt.currentData()
        dst = config.new_path("video", fmt, "_edited")
        overlays = []
        self._tmp = []
        for it in self.items:
            img = self._render(it)
            if img is None:
                continue
            fd, png = tempfile.mkstemp(prefix="grabbit_ov_", suffix=".png")
            os.close(fd)
            img.save(png, "PNG")
            self._tmp.append(png)
            overlays.append((png, it.x, it.y, it.timed, it.start, it.end))
        first, first_fmt, quality, out_height = dst, fmt, config.get("video_quality"), self.res.currentData()
        self._stage2 = None
        if self.fx is not None:  # normal edit into a temporary file, then the effect over that
            first_fmt = "mp4" if fmt == "gif" else fmt
            fd, first = tempfile.mkstemp(prefix="grabbit_fx_", suffix="." + first_fmt)
            os.close(fd)
            self._tmp.append(first)
            self._stage2 = ["-m", "grabbit.effects.video", first, dst, "--settings", json.dumps(self.fx),
                            "--fps", str(self.fx_rate.currentData()), "--height", str(out_height),
                            "--gif-width", str(config.get("gif_width"))]
            quality, out_height = "high", 0
        args = build_edit_args(
            self.path, first, self.w, self.h, container=first_fmt, quality=quality,
            out_height=out_height, trim_start=self.trim_a, trim_end=self.trim_b,
            overlays=overlays, strip=self.strip.value(), gif_fps=config.get("gif_fps"),
            gif_width=config.get("gif_width"),
            sounds=[(sd.path, sd.start, sd.volume, sd.loop) for sd in self.sounds],
            has_audio=self.has_audio, duration=self.dur, amix_norm=amix_has_normalize(),
        )
        end = self.trim_b if self.trim_b else self.dur
        self._span = max(0.1, end - self.trim_a)
        self._export_dst = dst
        self._buf = ""
        self._err = ""
        self._exporting = True
        self.go.setEnabled(False)
        self.cancel.show()
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("Exporting…")
        self._run_export("ffmpeg", args)

    def _run_export(self, program, args):
        p = QtCore.QProcess(self)
        if program != "ffmpeg":
            env = QtCore.QProcessEnvironment.systemEnvironment()
            env.insert("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
            p.setProcessEnvironment(env)
        self._export = p
        p.readyReadStandardOutput.connect(self._on_progress)
        p.readyReadStandardError.connect(lambda: setattr(self, "_err", self._err + bytes(p.readAllStandardError()).decode(errors="replace")))
        p.finished.connect(self._export_done)
        p.start(program, args)

    def _on_progress(self):
        self._buf += bytes(self._export.readAllStandardOutput()).decode(errors="replace")
        lines = self._buf.split("\n")
        self._buf = lines.pop()
        for ln in lines:
            if ln.startswith(("out_time_us=", "out_time_ms=", "effect_time_us=")):
                try:
                    sec = int(ln.split("=")[1]) / 1e6
                except ValueError:
                    continue
                done = min(1.0, sec / self._span)
                if ln.startswith("effect_"):
                    done = 0.4 + 0.6 * done
                elif self._stage2:
                    done *= 0.4
                self.progress.setValue(int(done * 1000))

    def _cancel_export(self):
        if self._export is not None:
            self._cancelled = True
            self._export.kill()

    def _export_done(self, code, _status):
        if self._stage2 and code == 0 and not self._cancelled:
            args, self._stage2 = self._stage2, None
            self.status.setText("Adding the effect…")
            self._buf = ""
            self._run_export(sys.executable, args)
            return
        self._stage2 = None
        cancelled, self._cancelled = self._cancelled, False
        self._exporting = False
        self.go.setEnabled(True)
        self.cancel.hide()
        self.progress.hide()
        for f in self._tmp:
            try:
                os.remove(f)
            except OSError:
                pass
        self._tmp = []
        dst = self._export_dst
        ok = code == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0
        if cancelled or not ok:
            if os.path.exists(dst):
                try:
                    os.remove(dst)
                except OSError:
                    pass
            self.status.setText("Cancelled." if cancelled else f"Export failed.\n{self._err.strip()[-300:]}")
            return
        self.status.setText(f"Saved: {os.path.basename(dst)} (it's in your library)")
        self.saved.emit(dst, self.path)

    def closeEvent(self, ev):
        if self._exporting:
            ans = QtWidgets.QMessageBox.question(self, "Grabbit", "Still exporting. Cancel it and close?")
            if ans != QtWidgets.QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
            self._cancel_export()
        if self._play is not None:
            self._play.kill()
            self._play = None
        self._kill_audio()
        self._kill_spreview()
        if self._proc is not None:
            self._proc.kill()
        ev.accept()
        self.closed.emit(self)
