"""
/v1/video/sync/check: whether an edit kept the voice on the lips. Each test makes a
recording (moving picture, talking-like sound), cuts it the way Takewon's Clean Up Pauses
And Retakes does (picture by frame number, sound by sample number, then joined), and
checks the edit against the recording.
"""

import subprocess
import threading
import wave
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from services.v1.video import sync_check as sc

from conftest import API_KEY

RATE = 48000
FPS = 30
SAMPLES = RATE // FPS


def talking(seconds, seed=0):
    """Something like a person talking: voiced syllables at uneven pitches and gaps."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * RATE))
    at = 0.1
    while at < seconds - 0.4:
        n = int(rng.uniform(0.08, 0.3) * RATE)
        t = np.arange(n) / RATE
        pitch = rng.uniform(100, 240)
        voice = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 8))
        voice += 0.3 * rng.standard_normal(n)
        i = int(at * RATE)
        out[i:i + n] += 0.2 * voice * np.hanning(n)
        at += n / RATE + rng.uniform(0.03, 0.25)
    return out


def recording(folder, seconds=14, still=False, name="take"):
    wav = folder / f"{name}.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(talking(seconds), -1, 1) * 32767).astype(np.int16).tobytes())
    picture = f"color=gray:s=320x180:r={FPS}:d={seconds}" if still else f"testsrc2=s=320x180:r={FPS}:d={seconds}"
    path = folder / f"{name}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", picture, "-i", str(wav),
                    "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-g", "15", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", str(path)], check=True)
    return str(path)


def cut(source, out, frames, lead=0, sound_late=None):
    """
    The edit as Takewon makes it: each kept stretch [first, last] (frame numbers) trimmed
    from the picture by frame and from the sound by sample, then joined. With `lead`, each
    join's sound comes that many frames before its picture (a J-cut). `sound_late` moves
    one stretch's sound later by some frames, to make a bad join on purpose.
    """
    count = len(frames)
    sound_late = sound_late or {}
    parts = [f"[0:v]setpts=PTS-STARTPTS,fps={FPS},format=yuv420p,split={count}"
             + "".join(f"[pv{i}]" for i in range(count)),
             "[0:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,asplit="
             + str(count) + "".join(f"[pa{i}]" for i in range(count))]
    for i, (first, last) in enumerate(frames):
        v_first = first + (lead if i > 0 else 0)
        v_last = last + (lead if i < count - 1 else 0)
        parts.append(f"[pv{i}]trim=start_frame={v_first}:end_frame={v_last + 1},setpts=PTS-STARTPTS[cv{i}]")
        shift = sound_late.get(i, 0)
        parts.append(f"[pa{i}]atrim=start_sample={(first - shift) * SAMPLES}:end_sample={(last + 1 - shift) * SAMPLES},"
                     f"asetpts=PTS-STARTPTS[ca{i}]")
    # Picture and sound are joined on their own: one concat of both would pad each stretch's
    # shorter stream to the longer one, which undoes a J-cut.
    parts.append("".join(f"[cv{i}]" for i in range(count)) + f"concat=n={count}:v=1:a=0[v]")
    parts.append("".join(f"[ca{i}]" for i in range(count)) + f"concat=n={count}:v=0:a=1[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", source, "-filter_complex", ";".join(parts),
                    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-r", str(FPS),
                    "-c:a", "aac", "-b:a", "192k", str(out)], check=True)
    return str(out)


KEPT = [(6, 80), (120, 200), (260, 380)]


def segments(frames):
    return [{"start": first / FPS, "end": (last + 1) / FPS} for first, last in frames]


def test_a_clean_edit_is_in_sync_at_every_join(tmp_path):
    source = recording(tmp_path)
    edit = cut(source, tmp_path / "edit.mp4", KEPT)
    found = sc.sync_check(edit, source, segments(KEPT), rate=FPS)
    assert found["in_sync"] is True
    assert found["checked"] == 3 and found["off"] == 0
    for join in found["joins"]:
        assert join["checked"] and join["in_sync"]
        # To within a frame.
        assert abs(join["voice_late_ms"]) <= 34, join
    assert [join["at"] for join in found["joins"]] == pytest.approx([0, 75 / FPS, 156 / FPS], abs=0.001)


def test_a_join_with_the_voice_late_is_flagged(tmp_path):
    source = recording(tmp_path)
    # The second stretch's sound starts 5 frames (167 ms) behind its picture.
    edit = cut(source, tmp_path / "late.mp4", KEPT, sound_late={1: 5})
    found = sc.sync_check(edit, source, segments(KEPT), rate=FPS)
    assert found["in_sync"] is False and found["off"] == 1
    late = found["joins"][1]
    assert not late["in_sync"]
    assert late["voice_late_ms"] == pytest.approx(167, abs=34)
    assert found["joins"][0]["in_sync"] and found["joins"][2]["in_sync"]
    assert found["worst_ms"] == late["voice_late_ms"]


def test_a_voice_early_is_flagged_too(tmp_path):
    source = recording(tmp_path)
    edit = cut(source, tmp_path / "early.mp4", KEPT, sound_late={2: -3})
    found = sc.sync_check(edit, source, segments(KEPT), rate=FPS)
    early = found["joins"][2]
    assert not early["in_sync"]
    assert early["voice_late_ms"] == pytest.approx(-100, abs=34)


def test_j_cuts_are_in_sync_once_the_lead_is_skipped(tmp_path):
    source = recording(tmp_path)
    edit = cut(source, tmp_path / "jcut.mp4", KEPT, lead=4)
    found = sc.sync_check(edit, source, segments(KEPT), rate=FPS, lead_frames=4)
    assert found["in_sync"] is True and found["checked"] == 3
    for join in found["joins"]:
        assert abs(join["voice_late_ms"]) <= 34, join


def test_where_each_stretch_starts_can_be_given(tmp_path):
    source = recording(tmp_path)
    edit = cut(source, tmp_path / "edit.mp4", KEPT)
    given = [{**segment, "output": at} for segment, at in zip(segments(KEPT), [0, 75 / FPS, 156 / FPS])]
    assert sc.sync_check(edit, source, given, rate=FPS)["in_sync"] is True


def test_a_still_picture_cannot_be_checked(tmp_path):
    source = recording(tmp_path, still=True)
    edit = cut(source, tmp_path / "still.mp4", KEPT)
    found = sc.sync_check(edit, source, segments(KEPT), rate=FPS)
    assert found["in_sync"] is None and found["checked"] == 0
    assert all(join["reason"] == "picture too still to check" for join in found["joins"])


def test_a_stretch_too_short_is_skipped(tmp_path):
    source = recording(tmp_path)
    frames = [(6, 80), (120, 125), (260, 380)]
    edit = cut(source, tmp_path / "short.mp4", frames)
    found = sc.sync_check(edit, source, segments(frames), rate=FPS)
    assert found["joins"][1]["reason"] == "too short"
    assert found["checked"] == 2 and found["in_sync"] is True


def test_no_sound_is_refused(tmp_path):
    source = recording(tmp_path)
    mute = tmp_path / "mute.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", source, "-an", "-c:v", "copy", str(mute)], check=True)
    with pytest.raises(sc.SyncCheckError, match="sound"):
        sc.sync_check(str(mute), source, segments(KEPT))


def test_a_stretch_must_end_after_it_starts():
    with pytest.raises(sc.SyncCheckError):
        sc.stretches_of([{"start": 2, "end": 1}])


@pytest.fixture
def served(tmp_path):
    source = recording(tmp_path)
    cut(source, tmp_path / "edit.mp4", KEPT, sound_late={1: 5})
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    handler.log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def client(monkeypatch):
    import app as app_module

    monkeypatch.delenv("REDIS_URL", raising=False)
    application = app_module.create_app()
    application.testing = True
    return application.test_client()


def test_endpoint(client, served):
    res = client.post("/v1/video/sync/check", json={
        "video_url": f"{served}/edit.mp4", "source_url": f"{served}/take.mp4",
        "segments": segments(KEPT), "rate": FPS,
    }, headers={"X-API-Key": API_KEY})
    assert res.status_code == 200, res.get_json()
    found = res.get_json()["response"]
    assert found["off"] == 1 and found["joins"][1]["in_sync"] is False


def test_endpoint_checks_its_settings(client, served):
    good = {"video_url": f"{served}/edit.mp4", "source_url": f"{served}/take.mp4", "segments": segments(KEPT)}
    for body in ({}, {**good, "segments": []}, {**good, "lead_frames": 99},
                 {**good, "segments": [{"start": 1}]}, {**good, "rate": 5}):
        res = client.post("/v1/video/sync/check", json=body, headers={"X-API-Key": API_KEY})
        assert res.status_code == 400, body
