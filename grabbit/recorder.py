"""ffmpeg-backed screen recording (X11) and GIF conversion."""
import os
import shutil
import subprocess

from .qt import QtCore, Signal

FPS = 30
PRESET = "veryfast"  # fast enough to keep up live; ultrafast makes much bigger files
H264_CRF = {"low": "28", "medium": "23", "high": "18"}
VP9_CRF = {"low": "38", "medium": "33", "high": "27"}
CONTAINERS = ("mp4", "mkv", "webm")


def encode_args(container="mp4", quality="medium", audio=False, realtime=False):
    """Codec arguments for a container: mp4/mkv -> H.264 + AAC, webm -> VP9 + Opus."""
    if container == "webm":
        args = ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", VP9_CRF.get(quality, "33"), "-pix_fmt", "yuv420p"]
        if realtime:  # VP9 is slow; this keeps it fast enough for live capture
            args += ["-deadline", "realtime", "-cpu-used", "8", "-row-mt", "1"]
        if audio:
            args += ["-c:a", "libopus", "-b:a", "128k"]
        return args
    args = ["-c:v", "libx264", "-preset", PRESET, "-crf", H264_CRF.get(quality, "23"), "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-b:a", "160k"]
    if container == "mp4":
        args += ["-movflags", "+faststart"]
    return args


def scale_filter(height):
    """Scale down to `height` (never up), keeping the width even."""
    return f"scale=-2:'min({int(height)},ih)'" if height and int(height) > 0 else ""


def has_ffmpeg():
    return shutil.which("ffmpeg") is not None


def pulse_sources(system_audio=False, microphone=False):
    """PulseAudio/PipeWire source names to record from."""
    sources = []
    if system_audio:
        try:
            sink = subprocess.run(
                ["pactl", "get-default-sink"], capture_output=True, text=True, timeout=3
            ).stdout.strip()
            if sink:
                sources.append(sink + ".monitor")
        except (OSError, subprocess.SubprocessError):
            pass
    if microphone:
        sources.append("default")
    return sources


def x11_display():
    display = os.environ.get("DISPLAY", ":0")
    if "." not in display.split(":")[-1]:
        display += ".0"
    return display


def build_ffmpeg_args(x, y, w, h, out_path, fps=FPS, audio_sources=(), cursor=True, display=None,
                      container="mp4", quality="medium", height=0):
    """ffmpeg arguments to record a region of the X11 desktop (physical pixels)."""
    w -= w % 2  # libx264 + yuv420p needs even dimensions
    h -= h % 2
    display = display or x11_display()
    args = [
        "-y", "-hide_banner", "-loglevel", "error",
        "-thread_queue_size", "512", "-f", "x11grab", "-framerate", str(fps),
        "-draw_mouse", "1" if cursor else "0",
        "-video_size", f"{w}x{h}", "-i", f"{display}+{x},{y}",
    ]
    for src in audio_sources:
        args += ["-thread_queue_size", "512", "-f", "pulse", "-i", src]
    if len(audio_sources) == 2:
        args += ["-filter_complex", "[1:a][2:a]amix=inputs=2:duration=longest[a]", "-map", "0:v", "-map", "[a]"]
    vf = scale_filter(height)
    if vf:
        args += ["-vf", vf]
    args += encode_args(container, quality, audio=bool(audio_sources), realtime=True)
    args.append(out_path)
    return args


def build_gif_args(src, dst, fps=15, max_width=960):
    vf = (
        f"fps={fps},scale='min({max_width},iw)':-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
    )
    return ["-y", "-hide_banner", "-loglevel", "error", "-i", src, "-vf", vf, "-loop", "0", dst]


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


class Recorder(QtCore.QObject):
    finished = Signal(str, bool, str)  # path, ok, error message

    def __init__(self, rect, out_path, fps=FPS, audio_sources=(), cursor=True, parent=None,
                 container="mp4", quality="medium", height=0):
        super().__init__(parent)
        self.out_path = out_path
        self._cancelled = False
        self._args = build_ffmpeg_args(
            rect.x(), rect.y(), rect.width(), rect.height(), out_path, fps, audio_sources, cursor,
            container=container, quality=quality, height=height,
        )
        self.proc = QtCore.QProcess(self)
        self.proc.finished.connect(self._on_finished)
        self.proc.errorOccurred.connect(self._on_error)

    def start(self):
        self.proc.start("ffmpeg", self._args)

    def is_running(self):
        return self.proc.state() != QtCore.QProcess.ProcessState.NotRunning

    def stop(self):
        """Ask ffmpeg to finish cleanly (it writes the file index on 'q')."""
        if not self.is_running():
            return
        self.proc.write(b"q")
        self.proc.closeWriteChannel()
        QtCore.QTimer.singleShot(8000, self._force)

    def cancel(self):
        self._cancelled = True
        self.stop()

    def _force(self):
        if self.is_running():
            self.proc.terminate()

    def _on_error(self, err):
        if err == QtCore.QProcess.ProcessError.FailedToStart:
            self.finished.emit(self.out_path, False, "Couldn't start ffmpeg. Install it with: sudo apt install ffmpeg")

    def _on_finished(self, code, _status):
        msg = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip()
        if self._cancelled:
            _remove(self.out_path)
            self.finished.emit(self.out_path, False, "")
            return
        ok = code == 0 and os.path.exists(self.out_path) and os.path.getsize(self.out_path) > 0
        self.finished.emit(self.out_path, ok, "" if ok else (msg or "ffmpeg stopped unexpectedly."))


class GifMaker(QtCore.QObject):
    finished = Signal(str, bool, str)  # gif path, ok, error message

    def __init__(self, src, parent=None, fps=15, max_width=960):
        super().__init__(parent)
        self.dst = os.path.splitext(src)[0] + ".gif"
        self._args = build_gif_args(src, self.dst, fps, max_width)
        self.proc = QtCore.QProcess(self)
        self.proc.finished.connect(self._on_finished)

    def start(self):
        self.proc.start("ffmpeg", self._args)

    def _on_finished(self, code, _status):
        msg = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip()
        ok = code == 0 and os.path.exists(self.dst)
        self.finished.emit(self.dst, ok, "" if ok else msg)
