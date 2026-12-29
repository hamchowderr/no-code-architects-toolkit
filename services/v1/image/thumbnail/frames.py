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

"""Picks the frames of a video that make good thumbnails.

The video is sampled (one frame a second, fewer for long videos, plus any times the caller
asks for). Each sample is scored on three things a person would look for:

- a face: found with YuNet (the same model as /v1/video/reframe), the bigger the better,
  up to a quarter of the frame's width;
- sharpness: how much fine detail the face (or the middle of the frame) has, measured as
  the spread of its Laplacian and compared with the video's own sharpest frames, so a
  frame caught mid-movement scores low;
- light: how close the face's brightness is to a well-lit middle grey;
- clear: how sure the face finder is that it sees a whole face. A hand, a mug or a
  microphone in front of the face lowers it, and the box it draws around face and hand
  together is bigger than the face, so face size is judged against the video's own usual
  face size: a bigger box earns nothing extra.

The best frames are then picked so they are spread through the video, and each is saved
as a full-size still. No AI service is called.
"""

import logging
import math
import os
import subprocess

import numpy as np

from services.cpu_limits import available_cpus
from services.v1.video.cutout import CutoutError, probe

logger = logging.getLogger(__name__)

MODEL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))),
    "models", "reframe", "face_detection_yunet_2023mar.onnx",
)
SAMPLE_WIDTH = 640
MAX_SAMPLES = 300
GOOD_FACE = 0.25  # a face this share of the frame's width scores full marks
WEIGHTS = {"face": 0.3, "sharp": 0.35, "light": 0.15, "clear": 0.2}
SURE = (0.7, 0.9)  # face finder confidence: 0.7 is its lowest find, 0.9 and up is a clear face
CLEAR_FACE = 0.85  # frames whose face is this clear are used first
ASKED_BONUS = 0.08  # times the caller asked for (best moments, storyboard) get a small lift
MAX_COUNT = 12


def sample_times(duration, extra=()):
    """When to look: about once a second (at most MAX_SAMPLES), plus the asked-for times."""
    rate = min(1.0, MAX_SAMPLES / max(duration, 1e-6))
    step = 1.0 / rate
    times = [round(min(duration - 0.05, (i + 0.5) * step), 3) for i in range(max(1, int(duration * rate)))]
    asked = sorted({round(float(t), 3) for t in extra if 0 <= float(t) < duration})
    return times, asked


def light_score(mean):
    """1 for a well-lit face (brightness near 140 of 255), falling to 0 at black or white."""
    return float(max(0.0, 1.0 - abs(mean - 140.0) / 140.0))


def face_score(width_share, full=GOOD_FACE):
    """Full marks at `full` of the frame's width: GOOD_FACE, or less when the video's faces
    are usually smaller, so an over-large box (a face with a hand over it) earns nothing extra."""
    return float(min(1.0, max(0.0, width_share) / full))


def clear_score(confidence):
    """1 for a face the finder is sure of, falling to 0 at its lowest find."""
    low, high = SURE
    return float(min(1.0, max(0.0, (confidence - low) / (high - low))))


def full_face_width(widths):
    """The face width that earns full marks in this video: a little over its usual face."""
    return min(GOOD_FACE, 1.15 * float(np.median(widths))) if widths else GOOD_FACE


def combine(parts, has_faces):
    """One score from the parts. A video with no faces at all is judged on sharpness and light."""
    if not has_faces:
        return round(0.65 * parts["sharp"] + 0.35 * parts["light"], 4)
    return round(sum(WEIGHTS[k] * parts.get(k, 1.0) for k in WEIGHTS), 4)


def spread_pick(samples, count, duration, keep=()):
    """The best `count` samples, no two closer than a share of the video (at least 2 s).
    Samples in `keep` are already chosen and stay."""
    gap = max(2.0, duration / (count * 3.0)) if duration > 4 else 0.0
    picked = list(keep)
    for s in sorted(samples, key=lambda s: -s["score"]):
        if len(picked) >= count:
            break
        if all(s is not p and abs(s["time"] - p["time"]) >= gap for p in picked):
            picked.append(s)
        if len(picked) == count:
            break
    return sorted(picked, key=lambda s: s["time"])


def _frame_at(src, at, width, height):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{at:.3f}", "-i", src, "-frames:v", "1",
         "-vf", f"scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        capture_output=True,
    ).stdout
    if len(raw) < width * height * 3:
        return None
    return np.frombuffer(raw[: width * height * 3], np.uint8).reshape(height, width, 3)


def _measure(frame, detector, cv2):
    h, w = frame.shape[:2]
    _, faces = detector.detect(frame)
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    face = None
    if faces is not None and len(faces):
        best = max(faces, key=lambda f: f[2] * f[3])
        x, y, fw, fh = (float(v) for v in best[:4])
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(w, int(x + fw)), min(h, int(y + fh))
        if x1 - x0 > 4 and y1 - y0 > 4:
            face = {"x": x0 / w, "y": y0 / h, "width": (x1 - x0) / w, "height": (y1 - y0) / h,
                    "sure": float(best[14])}
            region = grey[y0:y1, x0:x1]
    if face is None:
        region = grey[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    detail = float(cv2.Laplacian(region, cv2.CV_64F).var())
    return {"face": face, "detail": detail, "brightness": float(region.mean())}


def pick_frames(src, work_dir, count=6, times=()):
    """Scores the video's frames and saves the best `count` as JPEG stills in `work_dir`.

    Returns {"duration", "width", "height", "faces", "frames": [{time, score, parts, face, path}]},
    best frames in time order."""
    import cv2

    count = max(1, min(MAX_COUNT, int(count)))
    info = probe(src)
    width, height, duration = info["width"], info["height"], info["duration"]
    sw = min(SAMPLE_WIDTH, width) // 2 * 2
    sh = max(2, round(height * sw / width) // 2 * 2)
    cv2.setNumThreads(min(4, available_cpus()))
    detector = cv2.FaceDetectorYN.create(MODEL, "", (sw, sh), 0.7, 0.3, 20)

    regular, asked = sample_times(duration, times)
    rate = len(regular) / duration if duration else 1.0
    samples = []

    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", src, "-vf", f"fps={rate:.6f},scale={sw}:{sh}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    frame_bytes = sw * sh * 3
    i = 0
    try:
        while i < len(regular):
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frame = np.frombuffer(buf, np.uint8).reshape(sh, sw, 3)
            samples.append(dict(_measure(frame, detector, cv2), time=regular[i], asked=False))
            i += 1
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()
    for at in asked:
        frame = _frame_at(src, at, sw, sh)
        if frame is not None:
            samples.append(dict(_measure(frame, detector, cv2), time=at, asked=True))
    if not samples:
        raise CutoutError("No frames could be read from this video.")

    has_faces = any(s["face"] for s in samples)
    # Sharpness is compared like with like: faces with faces, other frames with other frames.
    # A smooth face on a plain backdrop has far less fine detail than a busy cut-away shot.
    sharpest = {
        kind: (float(np.percentile(group, 90)) or 1.0) if group else 1.0
        for kind, group in (
            (True, [s["detail"] for s in samples if s["face"]]),
            (False, [s["detail"] for s in samples if not s["face"]]),
        )
    }
    full = full_face_width([s["face"]["width"] for s in samples if s["face"]])
    for s in samples:
        parts = {
            "face": round(face_score(s["face"]["width"] if s["face"] else 0.0, full), 3),
            "sharp": round(min(1.0, math.sqrt(s["detail"] / sharpest[bool(s["face"])])), 3),
            "light": round(light_score(s["brightness"]), 3),
        }
        if s["face"]:
            parts["clear"] = round(clear_score(s["face"]["sure"]), 3)
        s["parts"] = parts
        s["score"] = min(1.0, combine(parts, has_faces) + (ASKED_BONUS if s["asked"] else 0.0))

    # When the video shows a person, thumbnails show them: frames with a clear face first,
    # then any face, and frames without a face only when there are not enough with one.
    picked = spread_pick([s for s in samples if s["face"] and s["face"]["sure"] >= CLEAR_FACE], count, duration)
    if len(picked) < count:
        picked = spread_pick([s for s in samples if s["face"]], count, duration, keep=picked)
    if len(picked) < count:
        picked = spread_pick(samples, count, duration, keep=picked)
    out = []
    for n, s in enumerate(picked):
        path = os.path.join(work_dir, f"frame_{n + 1}.jpg")
        result = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{s['time']:.3f}", "-i", src, "-frames:v", "1", "-q:v", "2", path],
            capture_output=True,
        )
        if result.returncode != 0 or not os.path.exists(path):
            continue
        face = s["face"] and {k: round(v, 4) for k, v in s["face"].items() if k != "sure"}
        out.append({"time": s["time"], "score": round(s["score"], 3), "parts": s["parts"], "face": face or None, "path": path})
    logger.info("Thumbnail frames: %d samples, %d picked, faces=%s", len(samples), len(out), has_faces)
    return {"duration": round(duration, 3), "width": width, "height": height, "faces": has_faces, "frames": out}


# Where a logo can sit along the top of the picture, as shares of its width.
TOP_SPOTS = {"left": (0.0, 0.22), "center": (0.39, 0.61), "right": (0.78, 1.0)}
TOP_BAND = 0.18  # the top share of the picture's height a logo sits in
LOGO_SAMPLES = 12
STILL = 0.8  # an edge in this share of the samples or more stays where it is
LOGO_MIN = 0.03  # a spot whose still edges cover this share of it or more may hold a logo
LOGO_OVER_USUAL = 3.0  # and must have this many times the picture's usual share of still edges


def logo_spots(src, samples=LOGO_SAMPLES):
    """The spots along the top ("left", "center", "right") where the video already shows a
    logo of its own, such as a show's corner logo.

    A logo laid over a video stays put while the people move and the cameras cut, and is
    drawn with sharp edges, so it is found as a patch of edges that stay in place through
    the video and are much denser than the picture's usual still edges (a plain studio
    wall has some, a logo many)."""
    import cv2

    info = probe(src)
    width, height, duration = info["width"], info["height"], info["duration"]
    sw = min(SAMPLE_WIDTH, width) // 2 * 2
    sh = max(2, round(height * sw / width) // 2 * 2)
    edges = []
    for n in range(samples):
        frame = _frame_at(src, duration * (n + 0.5) / samples, sw, sh)
        if frame is not None:
            edges.append(cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 80, 160) > 0)
    if len(edges) < 3:
        return set()
    still = np.mean(edges, axis=0) >= STILL
    return still_spots(still)


def still_spots(still):
    """The top spots holding a logo, from a map of the edges that stay in place (True where
    one stays): see logo_spots."""
    h, w = still.shape
    cells = [still[r * h // 5:(r + 1) * h // 5, c * w // 5:(c + 1) * w // 5].mean()
             for r in range(5) for c in range(5)]
    usual = float(np.median(cells))
    band = still[: max(1, int(h * TOP_BAND))]
    found = set()
    for name, (x0, x1) in TOP_SPOTS.items():
        share = float(band[:, int(w * x0):max(int(w * x0) + 1, int(w * x1))].mean())
        if share >= LOGO_MIN and share >= LOGO_OVER_USUAL * usual:
            found.add(name)
    return found

