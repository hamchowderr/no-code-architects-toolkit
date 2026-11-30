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

"""Speaker effects: short moments built from the speaker's mask (services/v1/video/cutout.py).

Each effect covers a window of the video ("start", "duration") and is drawn by FFmpeg alone:

- echo:   tinted copies of the speaker rise out of them, one after another, and stack above.
- focus:  a rack focus. The room goes soft while the speaker stays sharp ("target": "room",
          the default), or the speaker goes soft and the room comes into focus ("speaker").
- lineup: smaller copies of the speaker slide out to both sides, each a beat behind the
          last, so the row moves out of step like clones.
- layers: the shot comes apart into layers: the room drops back as a card, two glass copies
          of the speaker hang between, and the speaker stays in front. It folds back at the end.
- double: a double exposure: the speaker becomes a pale silhouette on a plain colour, with a
          picture ("image") showing through them. With no picture, their own room is used.

The window is cut out of the video, drawn as whole frames and laid back over the video at
its time, so the rest of the video is not touched. Every effect eases in and out.
"""

import os
import subprocess

STYLES = ("echo", "focus", "lineup", "layers", "double")
DEFAULT_SECONDS = {"echo": 2.5, "focus": 2.5, "lineup": 2.5, "layers": 3.0, "double": 3.0}
SHORTEST, LONGEST = 0.8, 12.0
MAX_EFFECTS = 50
EASE_IN, EASE_OUT = 0.45, 0.35  # seconds each effect takes to arrive and to leave


class SpeakerFxError(Exception):
    """A request that cannot be done as asked. The message is shown to the person."""


def _rgb(color):
    color = color or "#ffffff"
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def plan(raw_effects, duration):
    """Checks the effects and keeps them inside the video. Returns them sorted by start."""
    if len(raw_effects) > MAX_EFFECTS:
        raise SpeakerFxError(f"At most {MAX_EFFECTS} speaker effects can go on one video.")
    kept = []
    for raw in raw_effects:
        style = raw.get("style")
        if style not in STYLES:
            raise SpeakerFxError(f"There is no speaker effect called {style}. Pick one of: {', '.join(STYLES)}.")
        start = max(0.0, float(raw.get("start", 0)))
        if start >= duration:
            continue
        length = float(raw.get("duration") or DEFAULT_SECONDS[style])
        length = min(max(SHORTEST, min(LONGEST, length)), duration - start)
        if length < 0.3:
            continue
        fx = {"style": style, "start": round(start, 3), "end": round(start + length, 3)}
        if style == "echo":
            fx["count"] = max(1, min(5, int(raw.get("count", 3))))
            fx["color"] = raw.get("color") or "#7c5cff"
        elif style == "focus":
            fx["target"] = raw.get("target") if raw.get("target") in ("room", "speaker") else "room"
        elif style == "lineup":
            fx["count"] = max(2, min(6, int(raw.get("count", 4)) // 2 * 2))
        elif style == "layers":
            fx["color"] = raw.get("color") or "#14141c"
        elif style == "double":
            fx["color"] = raw.get("color") or "#efe9df"
            if raw.get("image"):
                fx["image"] = raw["image"]
        kept.append(fx)
    kept.sort(key=lambda f: f["start"])
    for earlier, later in zip(kept, kept[1:]):
        if later["start"] < earlier["end"]:
            raise SpeakerFxError("Two speaker effects overlap. Give each its own time.")
    return kept


def _ramp(length, t="T"):
    """0 -> 1 over EASE_IN (eased out), held, then back to 0 over EASE_OUT, as an FFmpeg expression of `t`."""
    up = f"(1-pow(1-min(1,{t}/{EASE_IN}),3))"
    down = f"(1-pow(1-min(1,max(0,{length:.3f}-{t})/{EASE_OUT}),3))"
    return f"min({up},{down})"


def _arrive(delay, t="t", over=0.4):
    """0 -> 1 starting at `delay` seconds, eased, as an FFmpeg expression of `t`."""
    return f"(1-pow(1-min(1,max(0,{t}-{delay:.3f})/{over}),3))"




GRAY = "colorchannelmixer=.3:.59:.11:0:.3:.59:.11:0:.3:.59:.11"


def _leave(length):
    """1 until EASE_OUT before the end, then eased to 0, as an FFmpeg expression of `t`."""
    return _arrive(0, f"({length:.3f}-t)", EASE_OUT)


def clone_delays(fx):
    """How many seconds behind the speaker each copy plays (lineup only)."""
    if fx["style"] != "lineup":
        return []
    return [0.12 * (i // 2 + 1) + 0.04 * (i % 2) for i in range(fx["count"])]


def _fade(length):
    """Fades a stream's alpha in over EASE_IN and out over EASE_OUT (cheap, unlike a blend expression)."""
    return (f"format=yuva420p,fade=t=in:st=0:d={EASE_IN}:alpha=1,"
            f"fade=t=out:st={max(0.0, length - EASE_OUT):.3f}:d={EASE_OUT}:alpha=1")


def effect_graph(fx, k, v, m, width, height, fps, picture=None, head=(50.0, 20.0), clones=()):
    """The filter for one effect, drawn as whole frames with time starting at 0.

    `v` and `m` are labels of the window's video and mask, `picture` a label of the picture
    shown through a double exposure, `head` where the top of the speaker's head is (percent
    of the frame) and `clones` (video, mask) label pairs that play a beat behind, one per
    lineup copy. Returns (filter parts, output label)."""
    W, H = width, height
    L = fx["end"] - fx["start"]
    ramp = _ramp(L)
    out = f"[fx{k}]"
    parts = []
    style = fx["style"]

    if style == "echo":
        n = fx["count"]
        r, g, b = _rgb(fx["color"])
        hx, hy = head[0] / 100 * W, head[1] / 100 * H
        # The copies are head and shoulders only: the mask fades out below the shoulders.
        cut = min(255.0, (head[1] / 100 + 0.42) * 255)
        fade = 0.14 * 255
        parts.append(f"{m}split=2[e{k}mm][e{k}mb]")
        parts.append(
            f"color=c=white:s=8x256:r={fps:.6f}:d={L:.3f},format=gray,geq=lum='255*clip(({cut:.1f}-Y)/{fade:.1f},0,1)',"
            f"scale={W}:{H}[e{k}grad]"
        )
        parts.append(f"[e{k}mb][e{k}grad]blend=all_mode=multiply,split={n}" + "".join(f"[e{k}m{i}]" for i in range(1, n + 1)))
        parts.append(f"[e{k}mm]null[e{k}m0]")
        parts.append(f"{v}split={n + 2}[e{k}v0]" + "".join(f"[e{k}p{i}]" for i in range(n + 1)))
        # The room dims while the copies show, so they read clearly.
        parts.append(f"[e{k}v0]eq=brightness='-0.16*{ramp.replace('T', 't')}':saturation='1-0.35*{ramp.replace('T', 't')}':eval=frame[e{k}v]")
        cur = f"[e{k}v]"
        # Duotone copies: shadows in a deep shade of the colour, lights in a light tint of it.
        tint = ":".join(
            f"{c}='{cv * 0.22:.1f}+val*{(255 * 0.45 + cv * 0.55 - cv * 0.22) / 255:.4f}'" for c, cv in (("r", r), ("g", g), ("b", b))
        )
        # Copies fan out to alternate sides, each ring a little higher and smaller, scaled
        # around the top of the head so they come straight out of the speaker. The farthest
        # are laid first, so nearer copies sit over them.
        for i in sorted(range(1, n + 1), key=lambda i: -((i + 1) // 2)):
            ring = (i + 1) // 2
            side = -1 if i % 2 else 1
            s = 0.9 ** ring
            sw, sh = int(W * s) // 2 * 2, int(H * s) // 2 * 2
            dx, dy = side * W * 0.25 * ring, -H * 0.045 * ring
            alpha = max(0.6, 0.95 - 0.12 * ring)
            parts.append(f"[e{k}p{i}]format=gbrp,{GRAY},lutrgb={tint}[e{k}t{i}]")
            parts.append(f"[e{k}m{i}]lut=c0='val*{alpha:.2f}'[e{k}a{i}]")
            parts.append(f"[e{k}t{i}][e{k}a{i}]alphamerge,scale={sw}:{sh}[e{k}c{i}]")
            go = f"{_arrive(0.09 * (i - 1), over=0.35)}*{_leave(L)}"
            x = f"{hx * (1 - s):.1f}+({dx:.1f})*{go}"
            y = f"{hy * (1 - s):.1f}+({dy:.1f})*{go}"
            nxt = f"[e{k}o{i}]"
            parts.append(
                f"{cur}[e{k}c{i}]overlay=x='{x}':y='{y}':eval=frame:format=auto:"
                f"enable='gt(t,{0.09 * (i - 1):.3f})*lt(t,{L - 0.04:.3f})'{nxt}"
            )
            cur = nxt
        parts.append(f"[e{k}p0][e{k}m0]alphamerge[e{k}me]")
        parts.append(f"{cur}[e{k}me]overlay=format=auto{out}")

    elif style == "focus":
        sigma = min(W, H) / 38
        parts.append(f"{v}split=3[f{k}a][f{k}b][f{k}c]")
        if fx["target"] == "room":
            # The room blurs and dims a little; the sharp speaker is laid back on top.
            parts.append(f"[f{k}b]gblur=sigma={sigma:.1f},eq=brightness=-0.05:saturation=0.9[f{k}bl]")
            parts.append(f"[f{k}c]{m}alphamerge[f{k}person]")
            parts.append(f"[f{k}bl][f{k}person]overlay=format=auto[f{k}x]")
        else:
            # The speaker blurs, edge and all, over the sharp room.
            parts.append(f"[f{k}b]gblur=sigma={sigma:.1f}[f{k}bl]")
            parts.append(f"{m}gblur=sigma={sigma / 2:.1f}[f{k}ms]")
            parts.append(f"[f{k}bl][f{k}ms]alphamerge[f{k}soft]")
            parts.append(f"[f{k}c][f{k}soft]overlay=format=auto[f{k}x]")
        parts.append(f"[f{k}x]{_fade(L)}[f{k}x2]")
        parts.append(f"[f{k}a][f{k}x2]overlay=format=auto{out}")

    elif style == "lineup":
        # Copies stand to both sides, a little smaller and lower, as if further back. Each is
        # scaled around the top of the head, so their heads line up with the speaker's.
        hx, hy = head[0] / 100 * W, head[1] / 100 * H
        parts.append(f"{v}split=2[l{k}base][l{k}front]")
        cur = f"[l{k}base]"
        # Outermost first, so inner copies overlap them.
        for i in sorted(range(len(clones)), key=lambda i: -(i // 2)):
            ring = i // 2 + 1
            side = -1 if i % 2 == 0 else 1
            s = 0.84 ** ring
            sw, sh = int(W * s) // 2 * 2, int(H * s) // 2 * 2
            dx, dy = side * W * 0.3 * ring * (0.9 ** (ring - 1)), H * 0.035 * ring
            cv, cm = clones[i]
            go = f"{_arrive(0.07 * ring + 0.03 * (i % 2), over=0.4)}*{_leave(L)}"
            x = f"{hx * (1 - s):.1f}+({dx:.1f})*{go}"
            y = f"{hy * (1 - s):.1f}+({dy:.1f})*{go}"
            parts.append(f"{cv}eq=brightness={-0.05 * ring:.2f}:saturation={1 - 0.1 * ring:.2f}[l{k}cv{i}]")
            parts.append(f"[l{k}cv{i}]{cm}alphamerge,scale={sw}:{sh}[l{k}c{i}]")
            nxt = f"[l{k}o{i}]"
            parts.append(f"{cur}[l{k}c{i}]overlay=x='{x}':y='{y}':eval=frame:format=auto{nxt}")
            cur = nxt
        parts.append(f"[l{k}front]{m}alphamerge[l{k}me]")
        parts.append(f"{cur}[l{k}me]overlay=format=auto{out}")

    elif style == "layers":
        r, g, b = _rgb(fx["color"])
        e = _ramp(L, "t")
        card = 0.8
        cw, ch = int(W * card) // 2 * 2, int(H * card) // 2 * 2
        edge = max(2, int(min(W, H) * 0.004))
        parts.append(f"{v}split=5[y{k}orig][y{k}room][y{k}p1][y{k}p2][y{k}p0]")
        parts.append(f"{m}split=3[y{k}m0][y{k}m1][y{k}m2]")
        parts.append(f"color=c=0x{r:02x}{g:02x}{b:02x}:s={W}x{H}:r={fps:.6f}:d={L:.3f}[y{k}bg]")
        # The room as a card, edged in light, that drifts back and up.
        parts.append(
            f"[y{k}room]eq=brightness=-0.1:saturation=0.85,scale={cw - 2 * edge}:{ch - 2 * edge},"
            f"pad={cw}:{ch}:{edge}:{edge}:color=0xf4f1ea[y{k}card]"
        )
        cx, cy = (W - cw) / 2, (H - ch) / 2
        parts.append(
            f"[y{k}bg][y{k}card]overlay=x='{cx:.1f}-{W * 0.09:.1f}*{e}':y='{cy:.1f}-{H * 0.06:.1f}*{e}':eval=frame[y{k}c1]"
        )
        cur = f"[y{k}c1]"
        # Two panes of glass between the room and the speaker, each holding a pale copy of
        # them, spread out like the layers of the shot pulled apart.
        line = max(2, int(min(W, H) * 0.003))
        for j, (alpha, dx, dy) in enumerate(((0.45, -0.06, -0.04), (0.62, -0.03, -0.02)), start=1):
            parts.append(
                f"color=c=0xffffff@0.07:s={cw}x{ch}:r={fps:.6f}:d={L:.3f},format=rgba,"
                f"drawbox=x=0:y=0:w={cw}:h={ch}:c=0xffffff@0.6:t={line}[y{k}pane{j}]"
            )
            nxt = f"[y{k}q{j}]"
            parts.append(
                f"{cur}[y{k}pane{j}]overlay=x='{cx:.1f}+{W * dx:.1f}*{e}':y='{cy:.1f}+{H * dy:.1f}*{e}':eval=frame:format=auto{nxt}"
            )
            cur = nxt
            parts.append(f"[y{k}p{j}]format=gbrp,{GRAY},lutrgb=r='90+val*0.6':g='115+val*0.55':b='160+val*0.4'[y{k}g{j}]")
            parts.append(f"[y{k}m{j}]lut=c0='val*{alpha}'[y{k}a{j}]")
            parts.append(f"[y{k}g{j}][y{k}a{j}]alphamerge[y{k}gl{j}]")
            nxt = f"[y{k}c{j + 1}]"
            parts.append(f"{cur}[y{k}gl{j}]overlay=x='{W * dx:.1f}*{e}':y='{H * dy:.1f}*{e}':eval=frame:format=auto{nxt}")
            cur = nxt
        parts.append(f"[y{k}p0][y{k}m0]alphamerge[y{k}me]")
        parts.append(f"{cur}[y{k}me]overlay=format=auto,{_fade(L)}[y{k}x]")
        parts.append(f"[y{k}orig][y{k}x]overlay=format=auto{out}")

    else:  # double
        r, g, b = _rgb(fx["color"])
        parts.append(f"{v}split=3[d{k}a][d{k}b][d{k}c]")
        # The speaker as a bright, high-contrast portrait.
        parts.append(f"[d{k}b]format=gbrp,{GRAY},eq=contrast=1.4:brightness=0.14,format=gbrp[d{k}gray]")
        if picture is None:
            # No picture given: their own room, closer in and softened.
            parts.append(f"[d{k}c]scale={int(W * 1.6) // 2 * 2}:-2,crop={W}:{H},gblur=sigma={min(W, H) / 60:.1f}[d{k}src]")
            pic = f"[d{k}src]"
        else:
            parts.append(f"[d{k}c]nullsink")
            pic = picture
        parts.append(
            f"{pic}scale={int(W * 1.08) // 2 * 2}:{int(H * 1.08) // 2 * 2}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:x='(iw-ow)*min(1,t/{L:.3f})':y='(ih-oh)/2',setsar=1,format=gbrp,"
            f"trim=duration={L:.3f},setpts=PTS-STARTPTS[d{k}pic]"
        )
        # The face stays the speaker's own; from the chin down, the picture takes over.
        y0, y1 = (head[1] / 100 + 0.2) * 255, (head[1] / 100 + 0.5) * 255
        parts.append(
            f"color=c=white:s=8x256:r={fps:.6f}:d={L:.3f},format=gray,geq=lum='225*clip((Y-{y0:.1f})/{y1 - y0:.1f},0,1)',"
            f"scale={W}:{H}[d{k}grad]"
        )
        parts.append(f"[d{k}pic][d{k}grad]alphamerge[d{k}pica]")
        parts.append(f"[d{k}gray][d{k}pica]overlay=format=auto[d{k}mix]")
        parts.append(f"{m}gblur=sigma=1.5[d{k}ms]")
        parts.append(f"[d{k}mix][d{k}ms]alphamerge[d{k}sil]")
        parts.append(f"color=c=0x{r:02x}{g:02x}{b:02x}:s={W}x{H}:r={fps:.6f}:d={L:.3f}[d{k}paper]")
        parts.append(f"[d{k}paper][d{k}sil]overlay=format=auto,{_fade(L)}[d{k}x]")
        parts.append(f"[d{k}a][d{k}x]overlay=format=auto{out}")
    return parts, out


def window_command(fx, src, mask, out, width, height, fps, picture=None, head=(50.0, 20.0)):
    """The FFmpeg command that draws one effect's window as its own short video (no sound).

    Each window (the speaker's, and one per lineup copy, started a beat earlier) is read
    straight from the files with a seek, so drawing an effect late in a long video never
    holds the frames before it in memory."""
    W, H = width, height
    a, b = fx["start"], fx["end"]
    L = b - a
    inputs, parts, clones = [], [], []
    for n, delay in enumerate([0.0] + clone_delays(fx)):
        lo = a - delay
        hold = max(0.0, -lo)
        # A copy that would start before the video begins holds its first frame.
        pad = f",tpad=start_duration={hold:.3f}:start_mode=clone" if hold > 0.001 else ""
        for kind, path in (("v", src), ("m", mask)):
            idx = inputs.count("-i")
            inputs += ["-ss", f"{max(0.0, lo):.3f}", "-t", f"{L - hold + 0.1:.3f}", "-i", path]
            if kind == "v":
                parts.append(f"[{idx}:v]crop=trunc(iw/2)*2:trunc(ih/2)*2:0:0,setsar=1,fps={fps:.6f},setpts=PTS-STARTPTS{pad}[w{n}v]")
            else:
                parts.append(f"[{idx}:v]format=gray,scale={W}:{H}:flags=bicubic,setsar=1,fps={fps:.6f},setpts=PTS-STARTPTS{pad}[w{n}m]")
        if n:
            clones.append((f"[w{n}v]", f"[w{n}m]"))
    pic = None
    if picture:
        pic = f"[{inputs.count('-i')}:v]"
        inputs += ["-loop", "1", "-framerate", f"{fps:.6f}", "-t", f"{L:.3f}", "-i", picture]
    fx_parts, label = effect_graph(fx, 0, "[w0v]", "[w0m]", W, H, fps, picture=pic, head=head, clones=clones)
    parts += fx_parts
    parts.append(f"{label}trim=duration={L:.3f},format=yuv420p[out]")
    return ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(parts), "-map", "[out]",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", out]


def overlay_graph(effects):
    """The filter that lays each drawn window (inputs 1, 2...) over the video (input 0) at its time."""
    parts = ["[0:v]crop=trunc(iw/2)*2:trunc(ih/2)*2:0:0,setsar=1[v0]"]
    video = "[v0]"
    for k, fx in enumerate(effects):
        a, b = fx["start"], fx["end"]
        parts.append(f"[{k + 1}:v]setpts=PTS-STARTPTS+{a:.3f}/TB[d{k}]")
        nxt = f"[v{k + 1}]"
        parts.append(f"{video}[d{k}]overlay=eof_action=pass:enable='between(t,{a:.3f},{b:.3f})'{nxt}")
        video = nxt
    parts.append(f"{video}format=yuv420p[vout]")
    return ";".join(parts), "[vout]"


def _run(cmd, what):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg could not draw {what}: " + result.stderr[-1500:])


def apply(src, mask, out, effects, info, work_dir, fetch_image=None, head_at=None):
    """Draws `effects` (from plan()) on `src` with the speaker's `mask` and writes `out`,
    keeping the video's sound. `info` is the video's probe, `head_at(seconds)` returns where
    the top of the head is (percent) or None.

    Each effect is drawn on its own first, then all are laid over the video in one pass."""
    W, H = info["width"] - info["width"] % 2, info["height"] - info["height"] % 2
    drawn = []
    for k, fx in enumerate(effects):
        picture = None
        if fx.get("image"):
            if fetch_image is None:
                raise SpeakerFxError("Pictures cannot be fetched here.")
            picture = fetch_image(fx["image"], work_dir)
        head = (50.0, 20.0)
        if fx["style"] in ("echo", "lineup", "double") and head_at is not None:
            head = head_at(fx["start"] + 0.2) or head
        path = os.path.join(work_dir, f"speaker_fx_{k}.mp4")
        _run(window_command(fx, src, mask, path, W, H, info["fps"], picture=picture, head=head), f"the {fx['style']} effect")
        drawn.append(path)
    graph, video = overlay_graph(effects)
    inputs = ["-i", src]
    for path in drawn:
        inputs += ["-i", path]
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", video,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p"]
    if info.get("has_audio"):
        cmd += ["-map", "0:a", "-c:a", "copy"]
    cmd += ["-t", f"{info['duration']:.3f}", out]
    _run(cmd, "the speaker effects")
    for path in drawn:
        os.remove(path)
    return out
