"""
/v1/video/motion "speaker" effects (services/v1/video/motion/speaker_fx.py): echoes, rack
focus, a lineup of copies, the shot pulled apart into layers, and a double exposure. All are
drawn by FFmpeg with the speaker's mask; the renders here run for real on a short clip.
"""

import os
import subprocess

import numpy as np
import pytest

from services.v1.video import cutout
from services.v1.video import motion as mo
from services.v1.video.motion import speaker_fx as sf

from conftest import API_KEY, ROOT
from test_motion import client, file_server  # noqa: F401  (the same request fixtures)

DATA = os.path.join(ROOT, "tests", "data")
CLIP = os.path.join(DATA, "reframe_cut.mp4")  # 640x360, 8 s, with sound


def frame(path, at, size=(160, 90)):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{at}", "-i", path, "-frames:v", "1", "-vf", f"scale={size[0]}:{size[1]}",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(size[1], size[0], 3).astype(np.int16)


def sharpness(img, where):
    gray = img.mean(axis=2)
    lap = np.abs(4 * gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1] - gray[1:-1, :-2] - gray[1:-1, 2:])
    return float(lap[where[1:-1, 1:-1]].mean())


@pytest.fixture(scope="module")
def mask(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("mask") / "mask.mp4")
    cutout.make_mask(CLIP, out)
    return out


def person(mask, at):
    return frame(mask, at).mean(axis=2) > 128


# --- The plan --------------------------------------------------------------------------------

def test_each_effect_gets_its_default_length_and_stays_inside_the_video():
    fx = sf.plan([{"style": "lineup", "start": 6}, {"style": "echo", "start": 1}], 7.5)
    assert [f["style"] for f in fx] == ["echo", "lineup"]
    assert fx[0]["end"] - fx[0]["start"] == pytest.approx(sf.DEFAULT_SECONDS["echo"])
    assert fx[1]["end"] == 7.5  # cut at the end of the video
    assert sf.plan([{"style": "focus", "start": 9}], 7.5) == []  # past the end
    long = sf.plan([{"style": "double", "start": 0, "duration": 60}], 30)[0]
    assert long["end"] == sf.LONGEST


def test_effects_keep_their_own_settings_with_safe_defaults():
    echo, focus, lineup, layers, double = sf.plan([
        {"style": "echo", "start": 0, "count": 9},
        {"style": "focus", "start": 3, "target": "nowhere"},
        {"style": "lineup", "start": 6, "count": 5},
        {"style": "layers", "start": 9},
        {"style": "double", "start": 12, "image": "https://x.example/p.jpg"},
    ], 20)
    assert echo["count"] == 5 and echo["color"].startswith("#")
    assert focus["target"] == "room"
    assert lineup["count"] == 4  # copies come in pairs, one each side
    assert layers["color"].startswith("#")
    assert double["image"] == "https://x.example/p.jpg"


def test_unknown_or_overlapping_effects_are_refused():
    with pytest.raises(sf.SpeakerFxError, match="no speaker effect called"):
        sf.plan([{"style": "melt", "start": 0}], 10)
    with pytest.raises(sf.SpeakerFxError, match="overlap"):
        sf.plan([{"style": "echo", "start": 0, "duration": 2}, {"style": "focus", "start": 1}], 10)
    with pytest.raises(sf.SpeakerFxError, match="At most"):
        sf.plan([{"style": "focus", "start": i} for i in range(sf.MAX_EFFECTS + 1)], 100)


def test_lineup_copies_play_a_beat_behind_and_each_window_is_read_with_its_own_seek():
    fx = sf.plan([{"style": "lineup", "start": 2, "count": 4}], 8)[0]
    delays = sf.clone_delays(fx)
    assert len(delays) == 4 and all(d > 0 for d in delays) and sorted(set(delays)) == sorted(delays)
    cmd = sf.window_command(fx, "v.mp4", "m.mp4", "o.mp4", 640, 360, 30)
    assert cmd.count("-i") == 2 * 5  # video and mask, for the speaker and 4 copies
    seeks = [float(cmd[i + 1]) for i, x in enumerate(cmd) if x == "-ss"]
    assert seeks[0] == 2.0 and all(x < 2.0 for x in seeks[2:])


def test_a_copy_that_would_start_before_the_video_holds_its_first_frame():
    fx = sf.plan([{"style": "lineup", "start": 0, "count": 2}], 8)[0]
    graph = sf.window_command(fx, "v.mp4", "m.mp4", "o.mp4", 640, 360, 30)
    assert "tpad=start_duration=" in " ".join(graph)


def test_drawn_windows_are_laid_over_the_video_at_their_times():
    fx = sf.plan([{"style": "focus", "start": 1, "duration": 2}, {"style": "echo", "start": 5, "duration": 2}], 8)
    graph, label = sf.overlay_graph(fx)
    assert label == "[vout]"
    assert "PTS-STARTPTS+5.000/TB" in graph and "between(t,1.000,3.000)" in graph


# --- Drawn for real --------------------------------------------------------------------------

def render(tmp_path, mask, effects):
    out = str(tmp_path / "out.mp4")
    result = mo.render_motion(CLIP, out, str(tmp_path), {"speaker": effects}, mask=mask, fetch_image=lambda url, d: url)
    assert result["speaker"] == len(effects)
    assert abs(mo.probe(out)["duration"] - mo.probe(CLIP)["duration"]) < 0.15
    assert mo.probe(out)["has_audio"]
    return out


def test_effects_change_only_their_own_window(tmp_path, mask):
    out = render(tmp_path, mask, [{"style": "echo", "start": 1, "duration": 2, "color": "#ff00ff"}])
    assert np.abs(frame(out, 2.0) - frame(CLIP, 2.0)).mean() > 2
    assert np.abs(frame(out, 5.0) - frame(CLIP, 5.0)).mean() < 3


def test_echo_copies_appear_beside_the_speaker_in_the_colour(tmp_path, mask):
    out = render(tmp_path, mask, [{"style": "echo", "start": 1, "duration": 3, "color": "#ff00ff", "count": 4}])
    img, src = frame(out, 2.5), frame(CLIP, 2.5)
    outside = ~person(mask, 2.5)
    magenta = (img[..., 0] - img[..., 1] > 40) & (img[..., 2] - img[..., 1] > 40)
    was = (src[..., 0] - src[..., 1] > 40) & (src[..., 2] - src[..., 1] > 40)
    assert (magenta & outside & ~was).sum() > 50


def test_focus_softens_the_room_and_keeps_the_speaker_sharp(tmp_path, mask):
    out = render(tmp_path, mask, [{"style": "focus", "start": 1, "duration": 3}])
    room, body = ~person(mask, 2.5), person(mask, 2.5)
    img, src = frame(out, 2.5), frame(CLIP, 2.5)
    assert sharpness(img, room) < sharpness(src, room) * 0.7
    assert sharpness(img, body) > sharpness(src, body) * 0.7


def test_focus_on_the_room_softens_the_speaker_instead(tmp_path, mask):
    out = render(tmp_path, mask, [{"style": "focus", "start": 1, "duration": 3, "target": "speaker"}])
    body = person(mask, 2.5)
    assert sharpness(frame(out, 2.5), body) < sharpness(frame(CLIP, 2.5), body) * 0.8


def test_lineup_adds_copies_of_the_speaker_outside_them(tmp_path, mask):
    out = render(tmp_path, mask, [{"style": "lineup", "start": 2, "duration": 3}])
    outside = ~person(mask, 3.5)
    changed = np.abs(frame(out, 3.5) - frame(CLIP, 3.5)).sum(axis=2) > 60
    assert (changed & outside).sum() > 150


def test_layers_put_the_room_on_a_card_over_the_colour(tmp_path, mask):
    out = render(tmp_path, mask, [{"style": "layers", "start": 2, "duration": 3, "color": "#102030"}])
    img = frame(out, 3.5)
    corner = img[:4, -8:].reshape(-1, 3).mean(axis=0)  # top right sits outside the card
    assert np.abs(corner - np.array([16, 32, 48])).max() < 25


def test_double_exposure_puts_the_speaker_on_plain_colour_with_the_picture_in_them(tmp_path, mask):
    pic = str(tmp_path / "pic.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x00ff00:s=320x180", "-frames:v", "1", pic], check=True)
    out = render(tmp_path, mask, [{"style": "double", "start": 2, "duration": 3, "color": "#f0e8dc", "image": pic}])
    at = 3.5
    img, body = frame(out, at), person(mask, at)
    room = ~body & ~np.roll(body, 3, 0) & ~np.roll(body, -3, 0) & ~np.roll(body, 3, 1) & ~np.roll(body, -3, 1)
    assert np.abs(img[room].mean(axis=0) - np.array([240, 232, 220])).max() < 20
    lower = body.copy()
    lower[: body.shape[0] * 2 // 3] = False
    if lower.sum() > 20:
        g = img[lower]
        assert (g[:, 1] - g[:, 0]).mean() > 30  # the green picture shows in the lower body


def test_speaker_effects_need_the_mask(tmp_path):
    with pytest.raises(mo.MotionError, match="cut out"):
        mo.render_motion(CLIP, str(tmp_path / "o.mp4"), str(tmp_path), {"speaker": [{"style": "echo", "start": 1}]})


def test_needs_mask_counts_speaker_effects():
    assert mo.needs_mask({"speaker": [{"style": "focus", "start": 1}]})


# --- The route -------------------------------------------------------------------------------

def test_request_with_speaker_effects_cuts_the_speaker_out(client, file_server):
    res = client.post(
        "/v1/video/motion",
        json={"video_url": f"{file_server}/reframe_cut.mp4", "speaker": [{"style": "focus", "start": 1, "duration": 2}]},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()["response"]
    assert body["speaker"] == 1 and body["mask_url"].endswith("_mask.mp4")


def test_request_checks_speaker_fields(client):
    headers = {"X-API-Key": API_KEY}
    url = "https://x.example/a.mp4"
    bad = [
        {"video_url": url, "speaker": [{"style": "melt", "start": 1}]},
        {"video_url": url, "speaker": [{"style": "echo"}]},
        {"video_url": url, "speaker": [{"style": "echo", "start": 1, "count": 9}]},
        {"video_url": url, "speaker": [{"style": "echo", "start": 1, "color": "pink"}]},
        {"video_url": url, "speaker": [{"style": "focus", "start": 1, "target": "sky"}]},
    ]
    for payload in bad:
        assert client.post("/v1/video/motion", json=payload, headers=headers).status_code == 400, payload


def test_catalog_lists_speaker_effects(client):
    body = client.get("/v1/video/motion/catalog", headers={"X-API-Key": API_KEY}).get_json()
    assert set(body["speaker"]) == set(sf.STYLES)
