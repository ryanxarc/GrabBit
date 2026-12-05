"""Run an effect over every frame of a video, keeping its sound:

    python3 -m grabbit.effects.video in.mp4 out.mp4 --preset amber --fps 8
"""
import argparse
import json
import subprocess
import sys

import numpy as np

from . import PRESETS, apply, output_size, settings
from .tone import levels

CODECS = {
    "mp4": ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy",
            "-movflags", "+faststart"],
    "mkv": ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy"],
    "webm": ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-row-mt", "1", "-pix_fmt", "yuv420p", "-c:a", "copy"],
}


def probe(path):
    """(width, height, frames per second, seconds)"""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,avg_frame_rate:format=duration", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    st = data["streams"][0]
    top, _, bottom = st.get("avg_frame_rate", "30/1").partition("/")
    rate = float(top) / float(bottom or 1) if float(bottom or 1) else 0
    try:
        seconds = float(data["format"]["duration"])
    except (KeyError, ValueError):
        seconds = 0.0
    return st["width"], st["height"], rate if 0 < rate <= 120 else 30.0, seconds


def convert(src, dst, effect, fps=0, height=0, gif_width=960, progress=None):
    """`fps` 0 keeps the video's own rate; a low one gives the jerky old-game motion."""
    effect = settings(effect)
    width, tall, rate, _seconds = probe(src)
    rate = fps or rate
    w, h = output_size(width, tall, effect)
    kind = dst.rsplit(".", 1)[-1].lower()
    read = subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-an", "-vf",
                             f"fps={rate:.5f},scale={w}:{h}:flags=bilinear", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    write = None
    light = None
    count = 0
    try:
        while True:
            raw = read.stdout.read(w * h * 3)
            if len(raw) < w * h * 3:
                break
            small = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            seen = np.array(levels(small.astype(np.float32)))
            light = seen if light is None else light + (seen - light) * min(1.0, 3 / rate)  # ease, so no flicker
            picture = apply(small, effect, tuple(light))
            if write is None:
                oh, ow = picture.shape[:2]
                if kind == "gif":
                    shrink = f"scale='min({gif_width},iw)':-2:flags=neighbor,"
                    extra = ["-filter_complex", f"[0:v]{shrink}split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none"]
                else:
                    size = f"scale=-2:{height}:flags=neighbor" if height else "pad=ceil(iw/2)*2:ceil(ih/2)*2"
                    extra = ["-i", src, "-map", "0:v:0", "-map", "1:a?", "-vf", size, *CODECS.get(kind, CODECS["mp4"])]
                write = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                          "-s", f"{ow}x{oh}", "-r", f"{rate:.5f}", "-i", "-", *extra, dst],
                                         stdin=subprocess.PIPE)
            write.stdin.write(picture.tobytes())
            count += 1
            if progress and count % 5 == 0:
                progress(count / rate)
    finally:
        read.stdout.close()
        if write:
            try:
                write.stdin.close()
            except BrokenPipeError:
                pass
    failed = read.wait() != 0
    if write is None or write.wait() != 0 or failed:
        raise RuntimeError("ffmpeg couldn't make the effect video")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="grabbit.effects.video")
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="amber")
    parser.add_argument("--settings", help="effect settings as JSON (overrides --preset)")
    parser.add_argument("--fps", type=float, default=0)
    parser.add_argument("--height", type=int, default=0)
    parser.add_argument("--gif-width", type=int, default=960)
    a = parser.parse_args(argv)
    try:
        convert(a.source, a.output, json.loads(a.settings) if a.settings else a.preset, a.fps, a.height, a.gif_width,
                lambda sec: print(f"effect_time_us={int(sec * 1e6)}", flush=True))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as err:
        sys.exit(str(err))


if __name__ == "__main__":
    main()
