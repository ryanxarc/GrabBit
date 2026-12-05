"""Try an effect on a picture, or on one frame of a video:

    python3 -m grabbit.effects shot.png green.png --preset green
    python3 -m grabbit.effects clip.mp4 amber.png --preset amber --at 38
"""
import argparse
import subprocess
import sys

import numpy as np

from . import PRESETS, apply, output_size


def run(args, data=None):
    done = subprocess.run(args, input=data, capture_output=True)
    if done.returncode:
        sys.exit(done.stderr.decode("utf-8", "replace").strip() or f"{args[0]} failed")
    return done.stdout


def main(argv=None):
    parser = argparse.ArgumentParser(prog="grabbit.effects")
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("--preset", choices=sorted(PRESETS), default="green")
    parser.add_argument("--at", type=float, default=0, help="seconds into a video")
    a = parser.parse_args(argv)

    size = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                "-of", "csv=p=0:s=x", a.source]).decode().split()[0]
    width, height = (int(n) for n in size.split("x")[:2])
    w, h = output_size(width, height, PRESETS[a.preset]["columns"])
    seek = ["-ss", str(a.at)] if a.at else []
    raw = run(["ffmpeg", "-v", "error", *seek, "-i", a.source, "-frames:v", "1",
               "-vf", f"scale={w}:{h}:flags=bilinear", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    if len(raw) < w * h * 3:
        sys.exit("No picture there (is --at past the end?)")
    out = apply(np.frombuffer(raw, np.uint8, w * h * 3).reshape(h, w, 3), a.preset)
    run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s",
         f"{out.shape[1]}x{out.shape[0]}", "-i", "-", "-frames:v", "1", a.output], out.tobytes())
    print(f"Saved {a.output}")


if __name__ == "__main__":
    main()
