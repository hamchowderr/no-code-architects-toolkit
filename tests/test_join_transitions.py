"""
Transitions when videos are joined (/v1/video/concatenate): without one the files are
joined as they are; with one, each join is drawn by FFmpeg, and each video can pick its own.
"""

import json
import shutil
import subprocess

import pytest

from services.v1.video import transitions as t


def facts(duration, audio=True, width=640, height=360, fps="30/1"):
    return {"width": width, "height": height, "fps": fps, "duration": duration, "audio": audio}


def test_no_transition_means_plain_cuts():
    joins = t.joins_of([{"video_url": "a"}, {"video_url": "b"}, {"video_url": "c"}], None)
    assert [j["type"] for j in joins] == ["cut", "cut"]


def test_the_request_transition_is_used_unless_a_video_has_its_own():
    items = [{"video_url": "a", "transition": {"type": "whip", "duration": 0.3}}, {"video_url": "b"}, {"video_url": "c"}]
    joins = t.joins_of(items, {"type": "crossfade"})
    assert joins[0] == {"type": "whip", "duration": 0.3, "color": "#000000"}
    assert joins[1] == {"type": "crossfade", "duration": t.DEFAULT_SECONDS, "color": "#000000"}


def test_lengths_are_kept_in_range_and_unknown_kinds_refused():
    assert t.transition_of({"type": "crossfade", "duration": 9})["duration"] == t.MAX_SECONDS
    with pytest.raises(t.TransitionError):
        t.transition_of({"type": "spin"})
    with pytest.raises(t.TransitionError):
        t.transition_of({"type": "dip", "color": "green"})


def test_a_crossfade_overlaps_the_two_videos():
    graph, length = t.transition_graph([facts(4), facts(3)], [t.transition_of({"type": "crossfade", "duration": 1})])
    assert "xfade=transition=fade:duration=1.000:offset=3.000" in graph
    assert "acrossfade=d=1.000" in graph
    assert length == pytest.approx(6)


def test_a_dip_goes_through_its_colour_without_overlapping():
    graph, length = t.transition_graph([facts(4), facts(3)], [t.transition_of({"type": "dip", "duration": 1, "color": "#1F3A2E"})])
    assert "fade=t=out:st=3.500:d=0.500:color=0x1F3A2E" in graph
    assert "fade=t=in:st=0:d=0.500:color=0x1F3A2E" in graph
    assert length == pytest.approx(7)


def test_every_video_is_brought_to_the_first_ones_size_and_rate():
    graph, _ = t.transition_graph([facts(4), facts(3, width=1080, height=1920, fps="25/1")], [t.transition_of({"type": "slide_left"})])
    assert graph.count("scale=640:360:force_original_aspect_ratio=decrease") == 2
    assert graph.count("fps=30/1") == 2


def test_a_video_without_sound_gets_silence():
    graph, _ = t.transition_graph([facts(4), facts(3, audio=False)], [t.transition_of({"type": "crossfade"})])
    assert "anullsrc=r=48000:cl=stereo,atrim=0:3.000" in graph


def test_a_transition_is_never_longer_than_half_a_video():
    graph, length = t.transition_graph([facts(1), facts(4)], [t.transition_of({"type": "crossfade", "duration": 2})])
    assert "duration=0.500" in graph
    assert length == pytest.approx(4.5)


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def clip(path, color, seconds, size="320x240", audio=True):
    command = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={color}:s={size}:r=30:d={seconds}"]
    if audio:
        command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest"]
    subprocess.run(command + ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return str(path)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def pixel(path, at):
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", "-vf", "crop=1:1:160:120",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return tuple(out[:3])


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["crossfade", "whip", "zoom_through", "slide_left", "push_left", "circle_open"])
def test_ffmpeg_draws_each_overlapping_transition(tmp_path, kind):
    a = clip(tmp_path / "a.mp4", "red", 2)
    b = clip(tmp_path / "b.mp4", "blue", 2, size="240x320", audio=False)
    out = t.join_with_transitions([a, b], [t.transition_of({"type": kind, "duration": 0.5})], str(tmp_path / "o.mp4"))
    assert duration(out) == pytest.approx(3.5, abs=0.15)
    assert pixel(out, 0.5)[0] > 200  # red at the start
    assert pixel(out, 3.2)[2] > 200  # blue at the end


@needs_ffmpeg
def test_ffmpeg_dips_through_the_colour(tmp_path):
    a = clip(tmp_path / "a.mp4", "red", 2)
    b = clip(tmp_path / "b.mp4", "blue", 2)
    out = t.join_with_transitions([a, b], [t.transition_of({"type": "dip", "duration": 1, "color": "#00FF00"})], str(tmp_path / "o.mp4"))
    assert duration(out) == pytest.approx(4, abs=0.15)
    r, g, b_ = pixel(out, 2.0)
    assert g > 180 and r < 90 and b_ < 90  # the middle of the dip is the colour


@needs_ffmpeg
def test_concatenate_without_a_transition_still_copies(tmp_path, monkeypatch):
    from services.v1.video import concatenate

    a = clip(tmp_path / "a.mp4", "red", 1)
    b = clip(tmp_path / "b.mp4", "blue", 1)
    files = iter([a, b])
    monkeypatch.setattr(concatenate, "download_file", lambda url, path: next(files))
    monkeypatch.setattr(concatenate, "LOCAL_STORAGE_PATH", str(tmp_path))
    called = []
    monkeypatch.setattr(concatenate, "join_with_transitions", lambda *a, **k: called.append(1))
    out = concatenate.process_video_concatenate([{"video_url": "http://x/a"}, {"video_url": "http://x/b"}], "job")
    assert called == []
    assert duration(out) == pytest.approx(2, abs=0.15)


@pytest.fixture
def client(monkeypatch):
    import app as app_module
    from services import job_queue

    monkeypatch.delenv("REDIS_URL", raising=False)
    job_queue.set_connection(None)
    application = app_module.create_app()
    application.testing = True
    yield application.test_client()
    job_queue.set_connection(None)


def test_the_route_refuses_an_unknown_transition(client):
    from conftest import API_KEY

    res = client.post("/v1/video/concatenate", json={"video_urls": [{"video_url": "https://x/a.mp4"}], "transition": {"type": "spin"}},
                      headers={"X-API-Key": API_KEY})
    assert res.status_code == 400


def test_the_route_passes_the_transitions_on(client, monkeypatch):
    from conftest import API_KEY
    import routes.v1.video.concatenate as route

    seen = {}

    def fake(urls, job_id, transition=None):
        seen["urls"], seen["transition"] = urls, transition
        raise RuntimeError("stop here")

    monkeypatch.setattr(route, "process_video_concatenate", fake)
    body = {"video_urls": [{"video_url": "https://x/a.mp4", "transition": {"type": "dip", "color": "#1F3A2E"}}, {"video_url": "https://x/b.mp4"}],
            "transition": {"type": "crossfade", "duration": 0.4}}
    client.post("/v1/video/concatenate", json=body, headers={"X-API-Key": API_KEY})
    assert seen["transition"] == {"type": "crossfade", "duration": 0.4}
    assert seen["urls"][0]["transition"]["type"] == "dip"
