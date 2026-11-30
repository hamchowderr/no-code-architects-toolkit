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

"""
Whether an edit kept the voice on the lips: an edited video is checked against the
recording it was cut from, stretch by stretch, right after every join. No AI.

The caller says which stretches of the recording the edit kept, in order. For each one:

1. Sound: a second or so of the edit's sound just after the join is found in the
   recording's sound (GCC-PHAT, to well under a millisecond), near where it should be.
2. Picture: the same moment's frames, shrunk to small grey thumbnails, are matched
   against the recording's frames near where they should be, to the frame.
3. The difference between the two is how far the voice moved off the lips at that join.
   In the recording itself they were together, so any difference is the edit's doing.

Reading lips directly (mouth movement against loudness) was tried on real interview
footage first: over the two or three seconds after a join it was off by up to 300 ms,
so it could not tell a good join from a bad one. Matching against the recording is exact
to a frame, and works on any video, a face in it or not.

A "lead" (a J-cut: the next line's sound starting a few frames before its picture) is
skipped at the start of each stretch, since sound and picture differ there on purpose.
"""

import json
import logging
import subprocess

import numpy as np

logger = logging.getLogger(__name__)

DECODE_RATE = 16000
THUMB_W, THUMB_H = 64, 36
# How much after each join is compared, in seconds.
SOUND_SECONDS = 1.5
PICTURE_FRAMES = 12
# How far from where it should be the sound or picture is looked for, in seconds.
REACH = 0.4
# Below these the stretch is too short, too quiet or too still to check.
MIN_SECONDS = 0.4
MIN_SOUND = 1e-4
MIN_MOTION = 0.05
# The voice may be this far ahead of the lips or behind them before people notice it
# (ITU-R BT.1359: +45 ms early, -125 ms late).
EARLY_MS = 45
LATE_MS = 125


class SyncCheckError(ValueError):
    pass


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "json", path],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise SyncCheckError("Could not read the video.")
    info = json.loads(out.stdout or "{}")
    kinds = {s.get("codec_type") for s in info.get("streams", [])}
    return {
        "duration": float(info.get("format", {}).get("duration") or 0),
        "video": "video" in kinds,
        "audio": "audio" in kinds,
    }


def decode_sound(path, start, length):
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, start):.4f}", "-i", path,
         "-t", f"{length:.4f}", "-vn", "-ac", "1", "-ar", str(DECODE_RATE), "-f", "f32le", "-"],
        capture_output=True, check=False,
    )
    return np.frombuffer(out.stdout, dtype=np.float32).astype(np.float64)


def decode_frames(path, start, count, rate):
    """`count` frames from `start` seconds at `rate` frames a second, as small grey thumbnails."""
    size = THUMB_W * THUMB_H
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, start):.4f}", "-i", path,
         "-an", "-vf", f"setpts=PTS-STARTPTS,fps={rate},scale={THUMB_W}:{THUMB_H}:flags=area,format=gray",
         "-frames:v", str(count), "-f", "rawvideo", "-"],
        capture_output=True, check=False,
    )
    data = np.frombuffer(out.stdout, dtype=np.uint8)
    frames = data[: data.size // size * size].reshape(-1, THUMB_H, THUMB_W).astype(np.float64)
    return frames


def sound_shift(edit, recording, reach):
    """Where `edit` sits inside `recording` (seconds after the recording piece's start minus `reach`)."""
    size = 1 << int(np.ceil(np.log2(edit.size + recording.size)))
    spectrum = np.fft.rfft(recording, size) * np.conj(np.fft.rfft(edit, size))
    spectrum /= np.abs(spectrum) + 1e-12
    full = np.fft.irfft(spectrum, size)
    steps = int(2 * reach * DECODE_RATE)
    window = full[: steps + 1]
    best = int(np.argmax(window))
    if 0 < best < window.size - 1:
        left, mid, right = window[best - 1], window[best], window[best + 1]
        bend = left - 2 * mid + right
        nudge = 0.5 * (left - right) / bend if bend != 0 else 0.0
    else:
        nudge = 0.0
    sharp = float(window[best] / (np.median(np.abs(window)) + 1e-12))
    return (best + nudge) / DECODE_RATE - reach, sharp


def picture_shift(edit, recording, back, ahead):
    """
    How many frames off the edit's frames are from where they should be in `recording`,
    which starts `back` frames before that and runs `ahead` frames past it.
    """
    count = edit.shape[0]
    scores = []
    for shift in range(-back, ahead + 1):
        at = back + shift
        piece = recording[at: at + count]
        if piece.shape[0] < count:
            scores.append(np.inf)
            continue
        scores.append(float(np.mean(np.abs(piece - edit))))
    scores = np.array(scores)
    best = int(np.argmin(scores))
    if not np.isfinite(scores[best]):
        return None, 0.0
    # How much better the best frame match is than the frames either side of it, as a
    # share of the best: a still shot matches every frame alike and can't be checked, while
    # even a talking head that barely moves leaves a clear dip at the right frame.
    others = np.delete(scores, best)
    others = others[np.isfinite(others)]
    margin = float((np.min(others) - scores[best]) / (scores[best] + 0.05)) if others.size else 0.0
    return best - back, margin


def check_stretch(edit_path, recording_path, stretch, rate, lead):
    """One stretch: how far the edit's sound and picture sit from the recording's, after its join."""
    skip = lead / rate if stretch["index"] > 0 else 0.0
    usable = stretch["length"] - skip
    result = {
        "at": round(stretch["output"], 3),
        "source": round(stretch["source"], 3),
        "checked": False,
        "voice_late_ms": None,
        "in_sync": None,
    }
    if usable < MIN_SECONDS:
        result["reason"] = "too short"
        return result
    edit_at = stretch["output"] + skip
    source_at = stretch["source"] + skip
    seconds = min(SOUND_SECONDS, usable)

    edit_sound = decode_sound(edit_path, edit_at, seconds)
    piece_start = max(0.0, source_at - REACH)
    recording_sound = decode_sound(recording_path, piece_start, seconds + 2 * REACH)
    if edit_sound.size < DECODE_RATE * MIN_SECONDS * 0.5 or np.sqrt(np.mean(edit_sound ** 2)) < MIN_SOUND:
        result["reason"] = "no sound"
        return result
    reach_back = source_at - piece_start
    sound, sharp = sound_shift(edit_sound, recording_sound, REACH)
    sound += REACH - reach_back
    if sharp < 6:
        result["reason"] = "sound not found in the recording"
        return result

    frames = max(4, min(PICTURE_FRAMES, int(usable * rate)))
    reach_frames = int(round(REACH * rate))
    edit_frames = decode_frames(edit_path, edit_at, frames, rate)
    if edit_frames.shape[0] < 4:
        result["reason"] = "no picture"
        return result
    # Near the start of the recording there is less to look at before where it should be.
    back = min(reach_frames, int(round(source_at * rate)))
    recording_frames = decode_frames(
        recording_path, source_at - back / rate, edit_frames.shape[0] + back + reach_frames, rate
    )
    picture, margin = picture_shift(edit_frames, recording_frames, back, reach_frames)
    if picture is None or margin < MIN_MOTION:
        result["reason"] = "picture too still to check"
        return result

    late = (picture / rate - sound) * 1000
    result.update({
        "checked": True,
        "voice_late_ms": int(round(late)),
        "in_sync": bool(-EARLY_MS <= late <= LATE_MS),
    })
    return result


def stretches_of(segments):
    """The stretches as given, with where each starts in the edit filled in when left out."""
    out = []
    at = 0.0
    for index, segment in enumerate(segments):
        start = float(segment["start"])
        end = float(segment["end"])
        if end <= start:
            raise SyncCheckError("Each stretch must end after it starts.")
        output = float(segment["output"]) if segment.get("output") is not None else at
        out.append({"index": index, "source": start, "output": output, "length": end - start})
        at = output + end - start
    return out


def sync_check(edit_path, recording_path, segments, rate=30, lead_frames=0):
    """
    The edit checked against the recording at every join. `segments` are the stretches of
    the recording kept, in order: {start, end} in the recording's seconds, and optionally
    {output}, where it starts in the edit (otherwise straight after the one before).
    """
    edit = probe(edit_path)
    recording = probe(recording_path)
    if not edit["video"] or not recording["video"]:
        raise SyncCheckError("Both files need a picture to check lip sync.")
    if not edit["audio"] or not recording["audio"]:
        raise SyncCheckError("Both files need sound to check lip sync.")
    joins = [
        check_stretch(edit_path, recording_path, stretch, rate, lead_frames)
        for stretch in stretches_of(segments)
    ]
    checked = [join for join in joins if join["checked"]]
    off = [join for join in checked if not join["in_sync"]]
    worst = max(checked, key=lambda join: abs(join["voice_late_ms"]), default=None)
    return {
        "in_sync": len(off) == 0 if checked else None,
        "checked": len(checked),
        "off": len(off),
        "worst_ms": worst["voice_late_ms"] if worst else None,
        "joins": joins,
    }
