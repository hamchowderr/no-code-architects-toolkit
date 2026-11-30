"""
Transitions between videos when they are joined (/v1/video/concatenate).

Without a transition the videos are joined as they are, with no re-encode. With one, every
video is brought to the first one's size and frame rate (fitted inside it, padded with the
transition colour) and each join becomes an FFmpeg `xfade` of the asked kind, with the
sound crossfaded over the same stretch. "dip" is the exception: the picture and sound fade
out to a colour and back in, so nothing overlaps.

Each join can have its own transition: a video's `transition` is used for the join after
it, the request's `transition` everywhere else.
"""

import json
import re
import subprocess

# Our names for the transitions, and the xfade kind behind each. "cut" means no transition.
XFADE = {
    "crossfade": "fade",
    "dissolve": "dissolve",
    "dip": None,  # drawn with fade in and out, see dip_filters
    "slide_left": "slideleft",
    "slide_right": "slideright",
    "slide_up": "slideup",
    "slide_down": "slidedown",
    "push_left": "coverleft",
    "push_up": "coverup",
    "reveal_left": "revealleft",
    "wipe_left": "wipeleft",
    "wipe_right": "wiperight",
    "smooth_left": "smoothleft",
    "smooth_up": "smoothup",
    "whip": "hblur",
    "zoom_through": "zoomin",
    "circle_open": "circleopen",
    "circle_close": "circleclose",
    "radial": "radial",
    "pixelate": "pixelize",
    "squeeze": "squeezeh",
    "wind": "hlwind",
    "slice": "hlslice",
    "fade_grey": "fadegrays",
}

TRANSITIONS = ["cut", *XFADE]

DEFAULT_SECONDS = 0.5
MIN_SECONDS = 0.1
MAX_SECONDS = 2.0
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


class TransitionError(ValueError):
    """A transition that cannot be drawn, in words for whoever sent it."""


def transition_of(value, fallback=None):
    """A transition as {type, duration, color}, filled in and checked, or the fallback."""
    if value is None:
        return fallback or {"type": "cut", "duration": 0.0, "color": "#000000"}
    kind = value.get("type", "cut")
    if kind not in TRANSITIONS:
        raise TransitionError(f"Unknown transition '{kind}'. Use one of: {', '.join(TRANSITIONS)}.")
    seconds = float(value.get("duration", DEFAULT_SECONDS))
    seconds = min(MAX_SECONDS, max(MIN_SECONDS, seconds))
    color = value.get("color", "#000000")
    if not HEX.match(color):
        raise TransitionError("A transition colour is a hex value such as #1F3A2E.")
    return {"type": kind, "duration": 0.0 if kind == "cut" else seconds, "color": color}


def joins_of(items, default):
    """The transition for each join: len(items) - 1 of them."""
    base = transition_of(default)
    return [transition_of(item.get("transition"), base) for item in items[:-1]]


def probe(path):
    """Width, height, frame rate (as a string), duration and whether it has sound."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,width,height,r_frame_rate:format=duration", "-of", "json", path],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not video:
        raise TransitionError("One of the files has no picture, so it cannot be joined with a transition.")
    return {
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": video.get("r_frame_rate") or "30/1",
        "duration": float(data["format"]["duration"]),
        "audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
    }


def _fps_value(fps):
    num, _, den = fps.partition("/")
    return float(num) / float(den or 1)


def transition_graph(facts, joins):
    """
    The filter graph that joins the videos described by `facts` (one probe per video) with
    `joins` between them, ending in [v] and [a]. Plain Python, so it is tested without FFmpeg.
    """
    if len(joins) != len(facts) - 1:
        raise ValueError("one join between each two videos")
    first = facts[0]
    width, height = first["width"] - first["width"] % 2, first["height"] - first["height"] % 2
    fps = first["fps"]
    parts = []
    for i, fact in enumerate(facts):
        pad = "black"
        parts.append(
            f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={pad},setsar=1,fps={fps},"
            f"format=yuv420p,settb=AVTB[v{i}]"
        )
        if fact["audio"]:
            parts.append(f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,asettb=AVTB[a{i}]")
        else:
            parts.append(
                f"anullsrc=r=48000:cl=stereo,atrim=0:{fact['duration']:.3f},asettb=AVTB[a{i}]"
            )

    # Every clip's picture and sound run the clip's own length; `offset` is where the next
    # one starts on the joined timeline.
    video, audio = "v0", "a0"
    timeline = facts[0]["duration"]
    for i, join in enumerate(joins, start=1):
        nxt_v, nxt_a = f"v{i}", f"a{i}"
        out_v, out_a = f"vx{i}", f"ax{i}"
        seconds = min(join["duration"], facts[i - 1]["duration"] / 2, facts[i]["duration"] / 2)
        kind = join["type"]
        if kind == "cut" or seconds <= 0:
            parts.append(f"[{video}][{nxt_v}]concat=n=2:v=1:a=0[{out_v}]")
            parts.append(f"[{audio}][{nxt_a}]concat=n=2:v=0:a=1[{out_a}]")
            timeline += facts[i]["duration"]
        elif kind == "dip":
            half = seconds / 2
            color = "0x" + join["color"][1:]
            parts.append(
                f"[{video}]fade=t=out:st={timeline - half:.3f}:d={half:.3f}:color={color}[vo{i}]"
            )
            parts.append(f"[{nxt_v}]fade=t=in:st=0:d={half:.3f}:color={color}[vi{i}]")
            parts.append(f"[vo{i}][vi{i}]concat=n=2:v=1:a=0[{out_v}]")
            parts.append(f"[{audio}]afade=t=out:st={timeline - half:.3f}:d={half:.3f}[ao{i}]")
            parts.append(f"[{nxt_a}]afade=t=in:st=0:d={half:.3f}[ai{i}]")
            parts.append(f"[ao{i}][ai{i}]concat=n=2:v=0:a=1[{out_a}]")
            timeline += facts[i]["duration"]
        else:
            offset = timeline - seconds
            parts.append(
                f"[{video}][{nxt_v}]xfade=transition={XFADE[kind]}:duration={seconds:.3f}:"
                f"offset={offset:.3f}[{out_v}]"
            )
            parts.append(f"[{audio}][{nxt_a}]acrossfade=d={seconds:.3f}[{out_a}]")
            timeline += facts[i]["duration"] - seconds
        video, audio = out_v, out_a
    parts.append(f"[{video}]null[v]")
    parts.append(f"[{audio}]anull[a]")
    return ";".join(parts), timeline


def join_with_transitions(paths, joins, output_path):
    """Joins the files at `paths` with `joins` between them into `output_path` (H.264, AAC)."""
    facts = [probe(p) for p in paths]
    graph, _ = transition_graph(facts, joins)
    command = ["ffmpeg", "-y", "-v", "error"]
    for p in paths:
        command += ["-i", p]
    command += [
        "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", output_path,
    ]
    subprocess.run(command, check=True, capture_output=True)
    return output_path
