"""
/v1/video/motion with sounds of your own: a sound effect or a piece can bring a sound_url in
place of a built-in sound (a brand's whoosh, its sound logo), and any sound can be cut short
with `duration`.
"""

import os
import shutil
import subprocess

import numpy as np
import pytest

from services.v1.video import motion as mo

from conftest import API_KEY
from test_motion import CLIP, DATA, client, file_server, length_of, loudness  # noqa: F401 (fixtures)

VOICE = os.path.join(DATA, "jfk.ogg")


def copy_fetch(calls):
    """A fetch that copies local files, keeping a list of what was asked for."""
    def fetch(url, work_dir):
        calls.append(url)
        local = os.path.join(work_dir, f"own_{len(calls)}{os.path.splitext(url)[1]}")
        shutil.copy(url, local)
        return local
    return fetch


# --- The plan --------------------------------------------------------------------------------

def test_a_sound_effect_can_be_your_own_and_cut_short():
    _, cues = mo.plan([], [{"sound_url": "https://x.example/logo.mp3", "at": 0.5, "volume": 0.8, "duration": 1.5}], 30)
    assert cues == [{"url": "https://x.example/logo.mp3", "at": 0.5, "volume": 0.8, "duration": 1.5}]


def test_a_piece_can_bring_your_own_sound_in_place_of_its_default():
    _, cues = mo.plan([{"type": "lower_third", "start": 2, "title": "Ana", "sound_url": "https://x.example/w.wav"}], [], 30)
    assert cues == [{"url": "https://x.example/w.wav", "at": 2.0, "volume": 1.0}]


def test_your_own_sound_plays_even_with_piece_sounds_off_and_volume_still_scales():
    _, cues = mo.plan(
        [{"type": "title", "start": 1, "title": "A", "sound_url": "https://x.example/w.wav"}],
        [{"sound_url": "https://x.example/w.wav", "at": 3, "volume": 2}], 30, sound_volume=0.5, piece_sounds=False,
    )
    assert [(c["url"], c["volume"]) for c in cues] == [("https://x.example/w.wav", 0.5), ("https://x.example/w.wav", 1.0)]


def test_a_sound_needs_a_name_or_a_url_but_not_both():
    with pytest.raises(mo.MotionError, match="either"):
        mo.plan([], [{"sound": "pop", "sound_url": "https://x.example/w.wav", "at": 1}], 30)
    with pytest.raises(mo.MotionError, match="either"):
        mo.plan([], [{"at": 1}], 30)


def test_too_many_different_sounds_of_your_own_are_refused():
    many = [{"sound_url": f"https://x.example/{i}.wav", "at": i} for i in range(mo.MAX_OWN_SOUNDS + 1)]
    with pytest.raises(mo.MotionError, match="sounds of your own"):
        mo.plan([], many, 60)
    same = [{"sound_url": "https://x.example/w.wav", "at": i} for i in range(mo.MAX_OWN_SOUNDS + 1)]
    assert len(mo.plan([], same, 60)[1]) == mo.MAX_OWN_SOUNDS + 1


def test_graph_cuts_a_sound_short_with_a_fade():
    graph, _, audio = mo.filter_graph([], [{"url": "u", "at": 1.0, "volume": 1.0, "duration": 0.5}], True, 8)
    assert "atrim=0:0.500,afade=t=out:st=0.420:d=0.080" in graph and audio == "[aout]"
    plain, _, _ = mo.filter_graph([], [{"sound": "pop", "at": 1.0, "volume": 1.0}], True, 8)
    assert "atrim" not in plain


# --- For real ------------------------------------------------------------------------------------

def test_your_own_sound_is_fetched_once_and_mixed_in(tmp_path):
    calls = []
    out = str(tmp_path / "out.mp4")
    result = mo.render_motion(
        CLIP, out, str(tmp_path),
        {"sounds": [{"sound_url": VOICE, "at": 2.0, "volume": 2, "duration": 1.0}, {"sound_url": VOICE, "at": 5.0, "volume": 2, "duration": 1.0}]},
        fetch_sound=copy_fetch(calls),
    )
    assert result["sounds"] == 2 and calls == [VOICE]
    assert abs(length_of(out) - length_of(CLIP)) < 0.1
    assert loudness(out, 2.2, 0.5) > loudness(CLIP, 2.2, 0.5) * 1.2
    # Cut short at a second: back to the video's own sound after it.
    assert abs(loudness(out, 3.4, 0.4) - loudness(CLIP, 3.4, 0.4)) < loudness(CLIP, 3.4, 0.4) * 0.1 + 50


def test_a_file_with_no_sound_is_refused(tmp_path):
    silent = str(tmp_path / "silent.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", silent], check=True)
    with pytest.raises(mo.MotionError, match="no sound in it"):
        mo.render_motion(CLIP, str(tmp_path / "o.mp4"), str(tmp_path), {"sounds": [{"sound_url": silent, "at": 1}]}, fetch_sound=copy_fetch([]))


# --- The request ----------------------------------------------------------------------------------

def test_request_mixes_your_own_sound(client, file_server):
    res = client.post(
        "/v1/video/motion",
        json={"video_url": f"{file_server}/reframe_cut.mp4", "sounds": [{"sound_url": f"{file_server}/jfk.ogg", "at": 1, "duration": 2}]},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["response"]["sounds"] == 1


def test_request_checks_your_own_sound_fields(client):
    headers = {"X-API-Key": API_KEY}
    bad = [
        {"video_url": "https://x.example/a.mp4", "sounds": [{"at": 1}]},
        {"video_url": "https://x.example/a.mp4", "sounds": [{"sound": "pop", "sound_url": "https://x.example/w.wav", "at": 1}]},
        {"video_url": "https://x.example/a.mp4", "sounds": [{"sound_url": "https://x.example/w.wav", "at": 1, "duration": 0}]},
    ]
    for payload in bad:
        assert client.post("/v1/video/motion", json=payload, headers=headers).status_code == 400, payload
