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

"""Lay motion pieces (lower thirds, titles, stat cards...) and sound effects over a video.

1. Every piece is laid end to end on one see-through "sheet" (pieces.py), rendered once
   with HyperFrames (Apache-2.0, open source) to a ProRes 4444 file with alpha.
2. FFmpeg cuts each piece back out of the sheet, shifts it to its time in the video and
   lays it on top. Only the seconds that have a piece are drawn in the browser, so a long
   video costs no more than a short one with the same pieces.
3. Sound effects (sounds/, CC0) are mixed under the video's own sound at their times.

A request with no pieces only mixes in sounds, and a request with no sounds keeps the
video's sound untouched.

Behind the speaker: a piece with "layer": "behind" is drawn between the background and
the person. The person is cut back out with their mask (services/v1/video/cutout.py) and
laid over it, so words, graphs and doodles sit behind their head. The same mask draws
outlines around the person: "sketch" (a thin hand-drawn line that redraws itself, see
sketch.py) or "sticker" (a solid ring hugging them). "zooms" punch in on the picture last. "speaker" effects (speaker_fx.py: echoes, rack focus,
a lineup of copies, the shot pulled into layers, a double exposure) are drawn first, so
every piece, outline and move goes on top of them.
"""

import glob
import json
import logging
import os
import shutil
import subprocess
import time

from ..cutout import CutoutError, head_top
from ..cutout import probe as probe_video
from . import blocks, sketch, speaker_fx
from .pieces import DESIGNS, IMAGE_PIECES, NEEDS_TITLE, PIECES, big_text_size, sheet_html

logger = logging.getLogger(__name__)

SOUND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
SOUNDS = {
    os.path.splitext(name)[0]: os.path.join(SOUND_DIR, name)
    for name in sorted(os.listdir(SOUND_DIR))
    if name.endswith((".mp3", ".wav", ".ogg"))
}
# Where each sound hits, in seconds from the start of its file (SoundKit's hit points), so
# the hit lands at the time asked for. A sound not listed hits at its start.
with open(os.path.join(SOUND_DIR, "sync.json")) as _f:
    SYNC = {name: float(at) for name, at in json.load(_f).items() if name in SOUNDS}

HYPERFRAMES = os.environ.get("HYPERFRAMES_BIN", "hyperframes")
RENDER_TIMEOUT = int(os.environ.get("MOTION_RENDER_TIMEOUT", "1800"))
MAX_PIECES = 120
BLOCK_SECONDS, BLOCK_SHORTEST, BLOCK_LONGEST = 3.0, 0.3, 600.0  # a block's default, shortest, longest length
MAX_SOUNDS = 400
MAX_OWN_SOUNDS = 20  # different sound files of your own (sound_url) on one video
SOUND_FADE = 0.08  # seconds a sound cut short by its `duration` takes to fade out
MAX_ZOOMS = 200
MAX_OUTLINES = 50
FPS = 30
ZOOM_RAMP = 0.12  # seconds a punch-in takes to reach its size
# Camera moves in "zooms": punch (a quick push in), through (an accelerating push into the
# face with a blur, for a cut), dolly (the room moves in while the speaker stays the same
# size) and pop (the video shrinks to a card and the speaker pops out over its top edge).
# inset (the speaker, smaller, standing in front of a picture such as an app screen), paper
# (a paper collage: the speaker as a cut-out sticker on paper) and pullout (the camera pulls
# back to show the video as a card on a picture, no mask needed).
ZOOM_STYLES = ("punch", "through", "dolly", "pop", "inset", "paper", "pullout")
MASK_ZOOMS = ("dolly", "pop", "inset", "paper")
IMAGE_ZOOMS = ("inset", "pullout")
STAGES = {"pop": 1, "inset": 1, "paper": 2}  # moves that redraw the speaker, and the masks each uses
PAPER = "0xefe8dc"
PULL_CARD = 0.62  # the video's size at the end of a pull-out
POP_CARD = 0.72  # the card's size in a frame pop
POP_TOP = 0.15  # where the card's top sits, as a share of the frame's height
POP_OVER = 0.05  # how far the head rises over the card's top edge


class MotionError(Exception):
    """A request that cannot be done as asked. The message is shown to the person."""


def probe(path):
    """Upright size (phone videos are turned the right way up), length, frame rate and sound."""
    try:
        info = probe_video(path)
    except CutoutError as e:
        raise MotionError(str(e).replace("cut the speaker out of", "put motion graphics on"))
    return info


def plan(pieces, sounds, duration, sound_volume=1.0, piece_sounds=True):
    """Checks and tidies the request. Returns (pieces, sound cues), both sorted by time.

    A piece keeps inside the video, gets its type's default length when none is given and is
    clamped to that type's shortest and longest. A piece brings its default sound unless it
    says otherwise ("sound": null for none).
    """
    if len(pieces) > MAX_PIECES:
        raise MotionError(f"At most {MAX_PIECES} motion pieces can go on one video.")
    if len(sounds) > MAX_SOUNDS:
        raise MotionError(f"At most {MAX_SOUNDS} sound effects can go on one video.")

    placed = []
    cues = []
    for raw in pieces:
        kind = raw["type"]
        if kind == "block":
            if not raw.get("block"):
                raise MotionError("A block piece needs its block (its HTML and fields).")
            try:
                vals = blocks.values(raw["block"], raw.get("fields"), label=raw["block"].get("name") or "block")
            except blocks.BlockError as e:
                raise MotionError(str(e))
            raw = dict(raw, _values=vals)
            default = float(raw["block"].get("seconds") or BLOCK_SECONDS)
            default_sound, shortest, longest = raw["block"].get("sound"), BLOCK_SHORTEST, BLOCK_LONGEST
        else:
            default, default_sound, shortest, longest = PIECES[kind]
        start = max(0.0, float(raw.get("start", 0)))
        if start >= duration:
            continue  # past the end of the video
        length = float(raw.get("duration") or default)
        length = min(max(shortest, min(longest, length)), duration - start)
        if length < 0.2:
            continue
        if kind == "logo" and not raw.get("image"):
            raise MotionError("A logo piece needs the logo's link.")
        if kind in NEEDS_TITLE and not str(raw.get("title") or "").strip():
            raise MotionError(f"A {kind.replace('_', ' ')} piece needs its words.")
        if kind == "checklist" and not (raw.get("items") or str(raw.get("title") or "").strip()):
            raise MotionError("A checklist piece needs its items.")
        if kind == "cards" and not (raw.get("items") or str(raw.get("title") or "").strip()):
            raise MotionError("A cards piece needs the words for its cards.")
        if kind in IMAGE_PIECES and not raw.get("images"):
            raise MotionError(f"A {kind} piece needs its pictures.")
        if kind in IMAGE_PIECES and len(raw["images"]) > IMAGE_PIECES[kind]:
            raise MotionError(f"A {kind} piece takes at most {IMAGE_PIECES[kind]} pictures.")
        if raw.get("design") and raw["design"] not in DESIGNS.get(kind, ()):
            names = ", ".join(DESIGNS.get(kind, ())) or "none"
            raise MotionError(f"A {kind.replace('_', ' ')} piece's design is one of: {names}.")
        piece = dict(raw, start=round(start, 3), duration=round(length, 3), layer=raw.get("layer") or "front")
        placed.append(piece)
        if kind == "orbit":
            # Laid twice: the cards behind the speaker and the cards in front.
            piece["layer"] = "behind"
            placed.append(dict(piece, layer="front", sound=None))
        if raw.get("sound_url"):
            # Your own sound (a brand's whoosh or sound logo) in place of the built-in one.
            cues.append({"url": raw["sound_url"], "at": start, "volume": 1.0})
        else:
            sound = raw.get("sound", default_sound) if piece_sounds else raw.get("sound")
            if sound:
                cues.append({"sound": sound, "at": start, "volume": 1.0})

    for raw in sounds:
        at = float(raw.get("at", 0))
        if not 0 <= at < duration:
            continue
        if bool(raw.get("sound")) == bool(raw.get("sound_url")):
            raise MotionError("Each sound effect needs either a sound's name or a sound_url, not both.")
        cue = {"at": at, "volume": float(raw.get("volume", 1.0))}
        if raw.get("sound_url"):
            cue["url"] = raw["sound_url"]
        else:
            cue["sound"] = raw["sound"]
        if raw.get("duration") is not None:
            cue["duration"] = max(0.1, float(raw["duration"]))
        cues.append(cue)

    for cue in cues:
        if "url" not in cue and cue["sound"] not in SOUNDS:
            raise MotionError(f"There is no sound called {cue['sound']}. Pick one of: {', '.join(SOUNDS)}, or send your own as sound_url.")
        if "sound" in cue and SYNC.get(cue["sound"]):
            cue["at"] = round(max(0.0, cue["at"] - SYNC[cue["sound"]]), 3)
        cue["volume"] = max(0.0, min(2.0, cue["volume"] * sound_volume))
    cues = [c for c in cues if c["volume"] > 0]
    if len({c["url"] for c in cues if "url" in c}) > MAX_OWN_SOUNDS:
        raise MotionError(f"At most {MAX_OWN_SOUNDS} different sounds of your own can go on one video.")

    placed.sort(key=lambda p: p["start"])
    cues.sort(key=lambda c: c["at"])
    return placed, cues


def plan_effects(outlines, zooms, duration):
    """Checks the sticker outlines and punch-ins. Returns both, sorted and kept inside the video."""
    if len(outlines) > MAX_OUTLINES:
        raise MotionError(f"At most {MAX_OUTLINES} sticker outlines can go on one video.")
    if len(zooms) > MAX_ZOOMS:
        raise MotionError(f"At most {MAX_ZOOMS} punch-ins can go on one video.")

    def window(raw):
        start = max(0.0, float(raw.get("start", 0)))
        length = raw.get("duration")
        end = duration if length is None else min(duration, start + float(length))
        return round(start, 3), round(end, 3)

    kept_outlines = []
    for raw in outlines:
        start, end = window(raw)
        if end - start >= 0.1:
            style = raw.get("style") if raw.get("style") in ("sketch", "sticker") else "sketch"
            kept_outlines.append({
                "start": start, "end": end, "style": style,
                "color": raw.get("color") or "#ffffff",
                "width": max(0.3, min(4.0, float(raw.get("width", 0.45 if style == "sketch" else 1.4)))),
            })
    kept_zooms = []
    for raw in zooms:
        start, end = window(raw)
        if end - start >= 0.1:
            style = raw.get("style") if raw.get("style") in ZOOM_STYLES else "punch"
            default = {"punch": 1.3, "through": 2.4, "dolly": 1.3, "pop": 1.0, "inset": 0.55, "paper": 1.0, "pullout": 1.0}[style]
            if style in IMAGE_ZOOMS and not raw.get("image"):
                raise MotionError(f"A {style} move needs the link of the picture it shows.")
            kept_zooms.append({
                "start": start, "end": end, "style": style,
                "scale": (max(0.25, min(1.0, float(raw.get("scale", default)))) if style == "inset"
                          else max(1.0 if style in ("pop", "paper", "pullout") else 1.02, min(2.5, float(raw.get("scale", default))))),
                "focus_y": max(0.0, min(1.0, float(raw.get("focus_y", 0.35)))),
                **({"image": raw["image"]} if style in IMAGE_ZOOMS else {}),
            })
    for earlier, later in zip(sorted(kept_zooms, key=lambda z: z["start"]), sorted(kept_zooms, key=lambda z: z["start"])[1:]):
        if later["start"] < earlier["end"]:
            raise MotionError("Two camera moves (punch-ins, dolly zooms or frame pops) overlap. Give each its own time.")
    kept_outlines.sort(key=lambda o: o["start"])
    kept_zooms.sort(key=lambda z: z["start"])
    return kept_outlines, kept_zooms


def zoom_filter(zooms, width, height, fps):
    """A zoompan filter that punches in for each zoom (eased over ZOOM_RAMP) and back out."""
    z = "1"
    y = "ih/2-(ih/zoom/2)"
    for zm in zooms:
        a, b, gain = zm["start"], zm["end"], zm["scale"] - 1
        if zm.get("style") == "through":
            # Speeds up all the way, like being pulled into the face.
            z += f"+{gain:.4f}*between(it,{a:.3f},{b:.3f})*pow((it-{a:.3f})/{b - a:.3f},2.2)"
        else:
            z += f"+{gain:.4f}*between(it,{a:.3f},{b:.3f})*min(1,(it-{a:.3f})/{ZOOM_RAMP})"
    if zooms:
        # One focus height for the whole video keeps the expression short; the first zoom's wins.
        fy = zooms[0]["focus_y"]
        y = f"(ih-ih/zoom)*{fy:.3f}"
    return f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='{y}':d=1:s={width}x{height}:fps={fps:.6f}"


def outline_px(width_percent, width, height):
    return max(1.0, width_percent / 100.0 * min(width, height))


def _hex_rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def filter_graph(pieces, cues, has_audio, video_duration, mask_input=None, outlines=(), zooms=(), size=None, fps=FPS):
    """The FFmpeg filter that lays the pieces from the sheet (input 1) over the video (input 0)
    and mixes the sound cues (inputs 2...). With behind pieces or outlines, the speaker's mask
    is input `mask_input`. Returns (graph, video label, audio label or None)."""
    parts = []
    video = "[0:v]"
    width, height = size or (0, 0)
    behind = [i for i, p in enumerate(pieces) if p.get("layer") == "behind"]
    moves = [z for z in zooms if z.get("style") in MASK_ZOOMS]
    pulls = [z for z in zooms if z.get("style") == "pullout"]
    zooms = [z for z in zooms if z.get("style") not in MASK_ZOOMS and z.get("style") != "pullout"]
    layered = mask_input is not None and (behind or outlines or moves)
    if mask_input is None:
        moves = []
    if pieces or outlines or zooms or moves or pulls:
        # Even sides, so the result can be H.264.
        crop = "[0:v]crop=trunc(iw/2)*2:trunc(ih/2)*2:0:0,setsar=1"
        copies = ["[base]"] + (["[keep]"] if layered else []) + [f"[pu{k}]" for k in range(len(pulls))]
        parts.append(crop + (f",split={len(copies)}{''.join(copies)}" if len(copies) > 1 else "[base]"))
        video = "[base]"
        stages = [m for m in moves if m["style"] in STAGES]
        if layered:
            stickers = [o for o in outlines if o["style"] == "sticker"]
            next_mask = 1 + len(stickers)
            for mv in stages:  # each stage move takes its own copies of the mask
                mv["_masks"] = list(range(next_mask, next_mask + STAGES[mv["style"]]))
                next_mask += STAGES[mv["style"]]
            masks = next_mask
            labels = "".join(f"[m{i}]" for i in range(masks))
            parts.append(
                f"[{mask_input}:v]format=gray,scale={width}:{height}:flags=bicubic,setsar=1"
                + (f",split={masks}{labels}" if masks > 1 else "[m0]")
            )
            if stages:
                parts.append(f"[keep]split={1 + len(stages)}[keep0]" + "".join(f"[keep{k + 1}]" for k in range(len(stages))))
                parts.append("[keep0][m0]alphamerge[person]")
            else:
                parts.append("[keep][m0]alphamerge[person]")

        # A behind piece showing during a paper or inset move is laid again on that move's
        # background, so it stays behind the speaker there too.
        backdrops = [m for m in moves if m["style"] in ("paper", "inset")] if layered else []
        again = {
            i: [m for m in backdrops if pieces[i]["start"] < m["end"] and m["start"] < pieces[i]["start"] + pieces[i]["duration"]]
            for i in behind
        }
        if pieces:
            labels = []
            for i in range(len(pieces)):
                labels.append(f"[s{i}]")
                labels += [f"[s{i}r{n}]" for n in range(len(again.get(i, [])))]
            parts.append(f"[1:v]split={len(labels)}" + "".join(labels) if len(labels) > 1 else "[1:v]null[s0]")
        offsets = []
        offset = 0.0
        for piece in pieces:
            offsets.append(offset)
            offset += piece["duration"]

        step = [0]

        def lay(i):
            nonlocal video
            piece, start, off = pieces[i], pieces[i]["start"], offsets[i]
            parts.append(f"[s{i}]trim=start={off:.3f}:end={off + piece['duration']:.3f},setpts=PTS-STARTPTS+{start:.3f}/TB[p{i}]")
            out = f"[v{step[0]}]"
            step[0] += 1
            parts.append(
                f"{video}[p{i}]overlay=eof_action=pass:format=auto:enable='between(t,{start:.3f},{start + piece['duration']:.3f})'{out}"
            )
            video = out

        front = [i for i in range(len(pieces)) if i not in behind] if layered else list(range(len(pieces)))
        def relay(mv, a, b):
            nonlocal video
            for i in behind:
                if mv in again.get(i, []):
                    n = again[i].index(mv)
                    piece, off = pieces[i], offsets[i]
                    parts.append(
                        f"[s{i}r{n}]trim=start={off:.3f}:end={off + piece['duration']:.3f},setpts=PTS-STARTPTS+{piece['start']:.3f}/TB[q{i}r{n}]"
                    )
                    lo, hi = max(a, piece["start"]), min(b, piece["start"] + piece["duration"])
                    over(f"[q{i}r{n}]", lo, hi)

        def over(label, start, end, extra=""):
            nonlocal video
            out = f"[v{step[0]}]"
            step[0] += 1
            parts.append(f"{video}{label}overlay=eof_action=pass:format=auto{extra}:enable='between(t,{start:.3f},{end:.3f})'{out}")
            video = out

        if layered:
            # Dolly zooms: the room without the speaker (a still, painted in where they
            # stand) pushes in behind them while they stay the same size.
            for k, mv in enumerate(m for m in moves if m["style"] == "dolly"):
                a, b, gain = mv["start"], mv["end"], mv["scale"] - 1
                ln = b - a
                parts.append(
                    f"[{mv['_input']}:v]scale={width}:{height},setsar=1,"
                    f"zoompan=z='1+{gain:.4f}*min(1,it/{ln:.3f})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={width}x{height}:fps={fps:.6f},"
                    f"setpts=PTS-STARTPTS+{a:.3f}/TB[dl{k}]"
                )
                over(f"[dl{k}]", a, b)
            for i in behind:
                lay(i)
            for j, ol in enumerate(outlines):
                if ol["style"] == "sketch":
                    # Drawn ahead of time (sketch.py) as its own see-through video.
                    out = f"[v{step[0]}]"
                    step[0] += 1
                    parts.append(f"[{ol['_input']}:v]setpts=PTS-STARTPTS+{ol['start']:.3f}/TB[sk{j}]")
                    parts.append(
                        f"{video}[sk{j}]overlay=eof_action=pass:format=auto:enable='between(t,{ol['start']:.3f},{ol['end']:.3f})'{out}"
                    )
                    video = out
                    continue
                j = stickers.index(ol)
                # The mask, spread out by the outline's width, filled with its colour.
                px = outline_px(ol["width"], width, height)
                r, g, b = _hex_rgb(ol["color"])
                parts.append(
                    f"[m{j + 1}]gblur=sigma={px / 2:.2f},lut=c0='if(gt(val,6),255,0)',gblur=sigma=1,split=2[oa{j}][ob{j}]"
                )
                parts.append(f"[oa{j}]format=rgb24,lutrgb=r={r}:g={g}:b={b}[oc{j}]")
                parts.append(f"[oc{j}][ob{j}]alphamerge[ring{j}]")
                out = f"[v{step[0]}]"
                step[0] += 1
                parts.append(f"{video}[ring{j}]overlay=format=auto:enable='between(t,{ol['start']:.3f},{ol['end']:.3f})'{out}")
                video = out
            out = f"[v{step[0]}]"
            step[0] += 1
            parts.append(f"{video}[person]overlay=format=auto{out}")
            video = out
            for k, mv in enumerate(stages):
                a, b, ln = mv["start"], mv["end"], mv["end"] - mv["start"]
                keep = f"[keep{k + 1}]"
                if mv["style"] == "pop":
                    # A dark, blurred room; the room as a smaller card; the speaker, bigger
                    # than the card, standing on the frame's bottom so they break out of it.
                    cw, ch = int(width * POP_CARD) // 2 * 2, int(height * POP_CARD) // 2 * 2
                    edge = max(2, int(min(width, height) * 0.006))
                    cx, cy = (width - cw) // 2, int(height * POP_TOP)
                    head = mv.get("_head", 0.2)
                    grow = max(1.0, (1 - POP_TOP + POP_OVER) / max(0.3, 1 - head))
                    pw, ph = int(width * grow) // 2 * 2, int(height * grow) // 2 * 2
                    parts.append(f"[{mv['_input']}:v]scale={width}:{height},setsar=1,setpts=PTS-STARTPTS+{a:.3f}/TB,split=2[pb{k}][pc{k}]")
                    parts.append(f"[pb{k}]gblur=sigma={min(width, height) / 30:.1f},eq=brightness=-0.28:saturation=0.8[pbg{k}]")
                    parts.append(f"[pc{k}]scale={cw - 2 * edge}:{ch - 2 * edge},pad={cw}:{ch}:{edge}:{edge}:color=0x1c1d21[pcard{k}]")
                    parts.append(f"{keep}[m{mv['_masks'][0]}]alphamerge,scale={pw}:{ph}[pp{k}]")
                    over(f"[pbg{k}]", a, b)
                    over(f"[pcard{k}]", a, b, f":x={cx}:y={cy}")
                    over(f"[pp{k}]", a, b, f":x={(width - pw) // 2}:y={height - ph}")
                elif mv["style"] == "inset":
                    # A picture (such as an app screen) fills the frame; the speaker, smaller,
                    # stands at its bottom.
                    pw, ph = int(width * mv["scale"]) // 2 * 2, int(height * mv["scale"]) // 2 * 2
                    parts.append(
                        f"[{mv['_input']}:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
                        f"setsar=1,setpts=PTS-STARTPTS+{a:.3f}/TB[ib{k}]"
                    )
                    parts.append(f"{keep}[m{mv['_masks'][0]}]alphamerge,scale={pw}:{ph}[ip{k}]")
                    over(f"[ib{k}]", a, b)
                    relay(mv, a, b)
                    over(f"[ip{k}]", a, b, f":x={(width - pw) // 2}:y={height - ph}")
                else:  # paper
                    # Paper, the behind pieces, the speaker's sticker edge and its shadow, then the speaker.
                    px = outline_px(2.4, width, height)
                    parts.append(
                        f"color=c={PAPER}:s={width}x{height}:r={fps:.6f}:d={ln:.3f},noise=alls=9:allf=u,"
                        f"setpts=PTS-STARTPTS+{a:.3f}/TB[pa{k}]"
                    )
                    parts.append(
                        f"[m{mv['_masks'][0]}]gblur=sigma={px / 2:.2f},lut=c0='if(gt(val,6),255,0)',gblur=sigma=1.2,split=2[ra{k}][rs{k}]"
                    )
                    parts.append(f"color=c=white:s={width}x{height}:r={fps:.6f}[rw{k}];[rw{k}][ra{k}]alphamerge[ring{k}x]")
                    parts.append(
                        f"[rs{k}]gblur=sigma={px * 1.5:.1f},lut=c0='val*0.45'[rsa{k}];color=c=black:s={width}x{height}:r={fps:.6f}[rk{k}];"
                        f"[rk{k}][rsa{k}]alphamerge[shadow{k}]"
                    )
                    parts.append(f"{keep}[m{mv['_masks'][1]}]alphamerge[pperson{k}]")
                    over(f"[pa{k}]", a, b)
                    relay(mv, a, b)
                    over(f"[shadow{k}]", a, b, f":x={int(px * 0.6)}:y={int(px * 1.1)}")
                    over(f"[ring{k}x]", a, b)
                    over(f"[pperson{k}]", a, b)
        # Pull-outs: the camera pulls back from the video to show it as a card on a picture.
        for k, mv in enumerate(pulls):
            a, b = mv["start"], mv["end"]
            cw, ch = int(width * PULL_CARD) // 2 * 2, int(height * PULL_CARD) // 2 * 2
            edge = max(2, int(min(width, height) * 0.006))
            cx, cy = int(width * 0.3), int(height * 0.12)
            cx = min(cx, width - cw)
            z0 = width / cw
            ease = f"(1-pow(1-min(1,it/0.7),3))"
            parts.append(f"[pu{k}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,scale={cw - 2 * edge}:{ch - 2 * edge},pad={cw}:{ch}:{edge}:{edge}:color=0xffffff[puc{k}]")
            parts.append(
                f"[{mv['_input']}:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1[pub{k}]"
            )
            parts.append(
                f"[pub{k}][puc{k}]overlay=x={cx}:y={cy}:eof_action=pass,"
                f"zoompan=z='{z0:.4f}-{z0 - 1:.4f}*{ease}':x='{cx}*(zoom-1)/{z0 - 1:.4f}':y='{cy}*(zoom-1)/{z0 - 1:.4f}':d=1:s={width}x{height}:fps={fps:.6f},"
                f"setpts=PTS-STARTPTS+{a:.3f}/TB[pz{k}]"
            )
            over(f"[pz{k}]", a, b)
        for i in front:
            lay(i)
        if zooms:
            out = f"[v{step[0]}]"
            step[0] += 1
            blur = "".join(
                f",gblur=sigma={min(width, height) / 40:.1f}:enable='between(t,{z['end'] - min(0.15, (z['end'] - z['start']) / 2):.3f},{z['end']:.3f})'"
                for z in zooms if z.get("style") == "through"
            )
            parts.append(f"{video}{zoom_filter(zooms, width, height, fps)}{blur}{out}")
            video = out
        parts.append(f"{video}format=yuv420p[vout]")
        video = "[vout]"

    audio = None
    if cues:
        mix = []
        if has_audio:
            mix.append("[0:a]")
        for i, cue in enumerate(cues):
            delay = int(round(cue["at"] * 1000))
            cut = ""
            if cue.get("duration"):
                # Cut short, with a quick fade so it does not click.
                fade = min(SOUND_FADE, cue["duration"] / 2)
                cut = f",atrim=0:{cue['duration']:.3f},afade=t=out:st={cue['duration'] - fade:.3f}:d={fade:.3f}"
            parts.append(
                f"[{i + 2}:a]aformat=sample_rates=48000:channel_layouts=stereo{cut},volume={cue['volume']:.3f},adelay={delay}|{delay}[a{i}]"
            )
            mix.append(f"[a{i}]")
        if not has_audio:
            parts.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={video_duration:.3f}[base]")
            mix.insert(0, "[base]")
        # duration=first keeps the video's own length; normalize=0 keeps its loudness.
        parts.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:dropout_transition=0:normalize=0[aout]")
        audio = "[aout]"
    return ";".join(parts), video, audio


def clean_plate(src, mask_path, at, out):
    """A still of the room at `at` seconds with the speaker painted out (OpenCV inpainting),
    for camera moves that show what is behind them."""
    import cv2
    import numpy as np

    def grab(path, gray):
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, at):.3f}", "-i", path, "-frames:v", "1",
             "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True,
        ).stdout
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("Could not read a frame for the camera move.")
        return img

    frame = grab(src, False)
    h, w = frame.shape[:2]
    m = cv2.resize(grab(mask_path, True), (w, h)) > 100
    # Painted at a quarter size (fast, and soft is better here), then put back at full size.
    small = cv2.resize(frame, (max(2, w // 4), max(2, h // 4)), interpolation=cv2.INTER_AREA)
    sm = cv2.resize(m.astype(np.uint8) * 255, (small.shape[1], small.shape[0]))
    k = max(3, int(min(small.shape[:2]) * 0.06)) | 1
    sm = cv2.dilate(sm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    filled = cv2.inpaint(small, sm, 9, cv2.INPAINT_TELEA)
    filled = cv2.GaussianBlur(filled, (0, 0), 3)
    big = cv2.resize(filled, (w, h), interpolation=cv2.INTER_CUBIC)
    region = cv2.resize(sm, (w, h)) > 0
    frame[region] = big[region]
    cv2.imwrite(out, frame)
    return out


def needs_mask(request):
    """True when the request draws something that needs the speaker cut out."""
    return (
        bool(request.get("outlines"))
        or any((p.get("layer") == "behind") for p in request.get("pieces") or [])
        or any((z.get("style") in MASK_ZOOMS) for z in request.get("zooms") or [])
        or bool(request.get("speaker"))
    )


def find_browser():
    """Chromium for HyperFrames: an explicit path, else the one Playwright installed."""
    for name in ("HYPERFRAMES_BROWSER_PATH", "PUPPETEER_EXECUTABLE_PATH"):
        if os.environ.get(name) and os.path.exists(os.environ[name]):
            return os.environ[name]
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "", os.path.expanduser("~/.cache/ms-playwright")]
    for root in roots:
        for pattern in ("chromium_headless_shell-*/chrome-*/headless_shell", "chromium-*/chrome-linux*/chrome"):
            found = sorted(glob.glob(os.path.join(root, pattern)))
            if found:
                return found[-1]
    return None


def render_sheet(pieces, width, height, style, work_dir, image_files):
    """Renders every piece end to end into one see-through MOV. Returns its path."""
    project = os.path.join(work_dir, "sheet")
    os.makedirs(project, exist_ok=True)
    for source, name in image_files.items():
        shutil.copy(source, os.path.join(project, name))
    total = sum(p["duration"] for p in pieces)
    with open(os.path.join(project, "index.html"), "w", encoding="utf-8") as f:
        f.write(sheet_html(pieces, width, height, style, total))
    with open(os.path.join(project, "hyperframes.json"), "w") as f:
        f.write("{}")
    out = os.path.join(work_dir, "sheet.mov")
    env = dict(os.environ, HYPERFRAMES_NO_TELEMETRY="1", HYPERFRAMES_TELEMETRY_DISABLED="1", DO_NOT_TRACK="1", HYPERFRAMES_SKIP_SKILLS="1")
    browser = find_browser()
    if browser:
        env["HYPERFRAMES_BROWSER_PATH"] = browser
        env["PUPPETEER_EXECUTABLE_PATH"] = browser
    cmd = [HYPERFRAMES, "render", project, "--format", "mov", "--fps", str(FPS), "-o", out, "--quiet"]
    started = time.time()
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=RENDER_TIMEOUT)
    except FileNotFoundError:
        raise MotionError("This toolkit cannot draw motion graphics yet: HyperFrames is not installed on it.")
    except subprocess.TimeoutExpired:
        raise MotionError("Drawing the motion graphics took too long.")
    if result.returncode != 0 or not os.path.exists(out):
        logger.error("hyperframes render failed: %s\n%s", result.stdout[-3000:], result.stderr[-3000:])
        raise RuntimeError("HyperFrames could not draw the motion graphics.")
    logger.info("Motion sheet: %d pieces, %.1f s of graphics, drawn in %.1f s", len(pieces), total, time.time() - started)
    return out


def sound_file(url, work_dir, fetch, cache):
    """Your own sound at `url`, fetched once and checked to hold sound."""
    if url in cache:
        return cache[url]
    if fetch is None:
        raise MotionError("Sounds of your own cannot be fetched here.")
    local = fetch(url, work_dir)
    streams = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", local],
        capture_output=True, text=True,
    )
    if streams.returncode != 0 or "audio" not in streams.stdout:
        raise MotionError(f"The file at {url} has no sound in it.")
    cache[url] = local
    return local


def render_motion(src, out, work_dir, request, fetch_image=None, mask=None, fetch_sound=None):
    """Lays the request's pieces and sounds over `src` and writes `out`. Returns a summary.

    `mask` is the speaker's mask video (cutout.make_mask), needed for behind pieces and outlines.
    `fetch_sound` downloads sounds of your own (sound_url); it falls back to `fetch_image`."""
    started = time.time()
    info = probe(src)
    width, height = info["width"] - info["width"] % 2, info["height"] - info["height"] % 2
    try:
        effects = speaker_fx.plan(request.get("speaker") or [], info["duration"])
    except speaker_fx.SpeakerFxError as e:
        raise MotionError(str(e))
    if effects:
        if not mask:
            raise MotionError("Speaker effects need the speaker cut out first.")
        # Drawn first, into a new copy of the video that everything else then goes on.
        drawn = os.path.join(work_dir, "speaker_fx.mp4")
        try:
            speaker_fx.apply(src, mask, drawn, effects, info, work_dir, fetch_image=fetch_image,
                             head_at=lambda at: head_top(mask, at, width, height))
        except speaker_fx.SpeakerFxError as e:
            raise MotionError(str(e))
        src = drawn
    pieces, cues = plan(
        request.get("pieces") or [],
        request.get("sounds") or [],
        info["duration"],
        sound_volume=float(request.get("sound_volume", 1.0)),
        piece_sounds=request.get("piece_sounds", True),
    )
    outlines, zooms = plan_effects(request.get("outlines") or [], request.get("zooms") or [], info["duration"])
    if not pieces and not cues and not outlines and not zooms:
        if effects:
            shutil.copy(src, out)
            return {"pieces": 0, "behind": 0, "outlines": 0, "zooms": 0, "sounds": 0, "speaker": len(effects),
                    "duration": round(info["duration"], 3), "width": width, "height": height,
                    "seconds": round(time.time() - started, 1)}
        raise MotionError("Nothing to add: no motion pieces, speaker effects, sound effects, outlines or punch-ins fall inside the video.")
    moves = [z for z in zooms if z["style"] in MASK_ZOOMS]
    layered = any(p["layer"] == "behind" for p in pieces) or outlines or moves
    if layered and not mask:
        raise MotionError("Pieces behind the speaker, outlines, dolly zooms and frame pops need the speaker cut out first.")

    # With the speaker's mask, a doodle with no place given goes just above their head, and
    # big words behind them drop so the head covers the bottom of the letters.
    short = min(width, height)
    for piece in pieces:
        if not mask or piece.get("x") is not None or piece.get("y") is not None:
            continue
        if piece["type"] == "doodle":
            spot = head_top(mask, piece["start"] + 0.2, width, height)
            if spot:
                piece["x"], piece["y"] = spot[0], max(6.0, spot[1] - 9.0)
        elif piece["type"] == "big_text" and piece["layer"] == "behind":
            spot = head_top(mask, piece["start"] + 0.2, width, height)
            if spot:
                # Capital height: Playfair caps ~0.7em stretched 1.45x; glass letters are smaller.
                stretch = 0.84 * 0.72 if piece.get("look") == "glass" else 0.7 * 1.45
                letters = big_text_size(piece.get("title") or "", width / short) * short / 100 * stretch / height * 100
                piece["y"] = max(3.0, min(60.0, spot[1] - letters * 0.62))

    # Logos are fetched once and handed to the sheet as local files.
    image_files = {}
    fetched = {}

    def local_image(url, name):
        if url not in fetched:
            if fetch_image is None:
                raise MotionError("Pictures cannot be fetched here.")
            local = fetch_image(url, work_dir)
            fetched[url] = f"{name}{os.path.splitext(local)[1] or '.png'}"
            image_files[local] = fetched[url]
        return fetched[url]

    for i, piece in enumerate(pieces):
        if piece.get("images"):
            piece["images"] = [local_image(u, f"image_{i}_{k}") for k, u in enumerate(piece["images"])]
        if piece["type"] == "block":
            # A block's pictures are fetched like any other and handed to it as local files.
            vals = dict(piece["_values"])
            for name in blocks.pictures(piece["block"]):
                if vals.get(name):
                    vals[name] = local_image(vals[name], f"image_{i}_{name}")
            piece["_values"] = vals
        if piece["type"] == "logo":
            if fetch_image is None:
                raise MotionError("Logos cannot be fetched here.")
            local = fetch_image(piece["image"], work_dir)
            name = f"image_{i}{os.path.splitext(local)[1] or '.png'}"
            image_files[local] = name
            piece["image"] = name

    inputs = ["-i", src]
    if pieces:
        sheet = render_sheet(pieces, width, height, request.get("style") or {}, work_dir, image_files)
        inputs += ["-i", sheet]
    else:
        # Keep input numbering the same: sounds always start at input 2.
        inputs += ["-f", "lavfi", "-t", "0.1", "-i", "color=c=black@0:s=16x16"]
    own_sounds = {}
    for cue in cues:
        if "url" in cue:
            inputs += ["-i", sound_file(cue["url"], work_dir, fetch_sound or fetch_image, own_sounds)]
        else:
            inputs += ["-i", SOUNDS[cue["sound"]]]
    mask_input = None
    if layered:
        mask_input = 2 + len(cues)
        inputs += ["-i", mask]
        for k, ol in enumerate(o for o in outlines if o["style"] == "sketch"):
            drawn = os.path.join(work_dir, f"sketch_{k}.mov")
            sketch.render(mask, drawn, ol["start"], ol["end"], width, height, info["fps"],
                          color=_hex_rgb(ol["color"]), line=ol["width"])
            ol["_input"] = mask_input + 1 + k
            inputs += ["-i", drawn]
    # Camera moves that play over a still: the room without the speaker, or a picture.
    for mv in zooms:
        if mv["style"] in ("dolly", "pop"):
            still = os.path.join(work_dir, f"room_{len(inputs)}.png")
            clean_plate(src, mask, mv["start"], still)
            spot = head_top(mask, mv["start"] + 0.2, width, height)
            mv["_head"] = spot[1] / 100 if spot else 0.2
        elif mv["style"] in IMAGE_ZOOMS:
            if fetch_image is None:
                raise MotionError("Pictures cannot be fetched here.")
            still = fetch_image(mv["image"], work_dir)
        else:
            continue
        mv["_input"] = inputs.count("-i")
        inputs += ["-loop", "1", "-framerate", f"{info['fps']:.6f}", "-t", f"{mv['end'] - mv['start']:.3f}", "-i", still]

    graph, video, audio = filter_graph(
        pieces, cues, info["has_audio"], info["duration"],
        mask_input=mask_input, outlines=outlines, zooms=zooms, size=(width, height), fps=info["fps"],
    )
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs]
    if graph:
        cmd += ["-filter_complex", graph]
    if pieces or outlines or zooms or moves:
        cmd += ["-map", video, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-map", "0:v", "-c:v", "copy"]
    if audio:
        cmd += ["-map", audio, "-c:a", "aac", "-b:a", "192k"]
    elif info["has_audio"]:
        cmd += ["-map", "0:a", "-c:a", "copy"]
    cmd += ["-movflags", "+faststart", "-t", f"{info['duration']:.3f}", out]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error("ffmpeg motion compose failed: %s", result.stderr[-3000:])
        raise RuntimeError("FFmpeg could not lay the motion graphics over the video.")

    return {
        "pieces": len(pieces),
        "behind": sum(1 for p in pieces if p["layer"] == "behind"),
        "outlines": len(outlines),
        "zooms": len(zooms),
        "speaker": len(effects),
        "sounds": len(cues),
        "duration": round(info["duration"], 3),
        "width": width,
        "height": height,
        "seconds": round(time.time() - started, 1),
    }
