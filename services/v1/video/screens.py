# Copyright (c) 2026 Otaku Solutions
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.

"""Tell slides and shared screens apart from camera shots, and crowded slides from simple ones.

Each sampled frame gets one of three kinds:

- camera: a person filmed by a camera. Camera pictures have grain and texture almost
  everywhere, so little of the frame is flat; a face that fills part of the frame also counts.
- slide: a slide or shared screen whose text is big enough to read when the whole frame is
  shown on a phone.
- busy_slide: a slide crowded with small text (ten-bullet lists, tables) that cannot be read
  on a phone once the frame is shrunk to fit.

How: the frame is read 960 pixels wide in one FFmpeg pass. "Flat" is the share of the
picture with almost no change from one pixel to the next (slides are mostly flat background).
Text is found as small marks in the picture's outlines: a mark between 0.6% and 8% of the
frame's height is a letter or a word; it is small when under 2.2% (about 13 pixels of a
607-pixel-tall slide on a 1080-wide phone video). A slide is busy when most of its marks are
small. Measured on recorded lessons: every slide was over 55% flat and every camera shot under
30%; crowded slides had 65 to 85% small marks, simple ones 17 to 30%.
"""

import json
import subprocess

import numpy as np

from services.v1.media.look import face_share

WIDTH = 960
DEFAULT_EVERY = 2.0
MAX_FRAMES = 3600  # a longer video is sampled less often
FLAT_STEP = 8  # Sobel change (on a 320-wide copy) under which a pixel counts as flat
FLAT_SCREEN = 0.45  # a frame this flat or flatter is a screen, unless a face fills it
FACE_CAMERA = 0.015  # a face covering this share of the frame makes it a camera shot
MARK_MIN, MARK_SMALL, MARK_MAX = 0.006, 0.022, 0.08  # mark heights, as a share of the frame
BUSY_SHARE = 0.6  # a slide is busy when this share of its marks are small...
BUSY_MARKS = 40  # ...and it has at least this many


class ScreensError(Exception):
    pass


def frame_signals(bgr):
    """What one frame shows: flat share, text marks (all and small) and the largest face."""
    import cv2

    h0, w0 = bgr.shape[:2]
    height = max(2, round(h0 * WIDTH / w0))
    img = bgr if w0 == WIDTH else cv2.resize(bgr, (WIDTH, height), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (320, max(2, round(height * 320 / WIDTH))), interpolation=cv2.INTER_AREA)
    change = np.abs(cv2.Sobel(small, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(small, cv2.CV_32F, 0, 1))
    flat = float((change < FLAT_STEP).mean())

    outline = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((2, 2), np.uint8))
    _, marks = cv2.threshold(outline, 40, 255, cv2.THRESH_BINARY)
    _, _, stats, _ = cv2.connectedComponentsWithStats(marks, connectivity=8)
    heights = stats[1:, 3] / height
    widths = stats[1:, 2] / WIDTH
    text = (heights > MARK_MIN) & (heights < MARK_MAX) & (widths < MARK_MAX)
    return {
        "flat": round(flat, 3),
        "marks": int(text.sum()),
        "small_marks": int((text & (heights < MARK_SMALL)).sum()),
        "face": face_share(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)),
    }


def kind_of(signals):
    """camera, slide or busy_slide, from frame_signals."""
    if signals["flat"] < FLAT_SCREEN or signals["face"] >= FACE_CAMERA:
        return "camera"
    marks = signals["marks"]
    if marks >= BUSY_MARKS and signals["small_marks"] >= BUSY_SHARE * marks:
        return "busy_slide"
    return "slide"


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", path],
        capture_output=True, text=True,
    )
    info = json.loads(out.stdout or "{}") if out.returncode == 0 else {}
    streams = info.get("streams") or []
    if not streams or not streams[0].get("width"):
        raise ScreensError("The file has no picture in it.")
    return {
        "width": int(streams[0]["width"]),
        "height": int(streams[0]["height"]),
        "duration": float(info.get("format", {}).get("duration") or 0),
    }


def screen_map(path, every=None, start=None, end=None):
    """A frame every `every` seconds (from `start` to `end`), each with its kind and signals."""
    info = probe(path)
    start = max(0.0, float(start or 0))
    end = info["duration"] if end is None else min(float(end), info["duration"] or float(end))
    length = max(0.0, end - start)
    every = float(every or DEFAULT_EVERY)
    if length and length / every > MAX_FRAMES:
        every = length / MAX_FRAMES
    height = max(2, round(info["height"] * WIDTH / info["width"] / 2) * 2)
    seek = ["-ss", f"{start:.3f}"] + (["-t", f"{length:.3f}"] if length else [])
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", *seek, "-i", path, "-an",
         "-vf", f"fps=1/{every:.4f},scale={WIDTH}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    size = WIDTH * height * 3
    frames = []
    try:
        while len(frames) < MAX_FRAMES:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            signals = frame_signals(np.frombuffer(buf, np.uint8).reshape(height, WIDTH, 3))
            at = round(start + every * len(frames), 2)
            frames.append({"time": min(at, round(end, 2)), "kind": kind_of(signals), **signals})
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()
    if not frames:
        raise ScreensError("No frame could be read from the file.")
    return {
        "duration": round(info["duration"], 3),
        "width": info["width"],
        "height": info["height"],
        "every": round(every, 3),
        "frames": frames,
    }


def mostly_screen(frames):
    """True when at least half the frames are slides or shared screens."""
    screens = sum(1 for f in frames if f["kind"] != "camera")
    return bool(frames) and screens * 2 >= len(frames)
