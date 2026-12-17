"""
/v1/video/screens and reframe's screens="fit": telling slides from camera shots, and crowded
slides from simple ones.

Slides are drawn here (a crowded one: three columns of small bullet text; a simple one: a
title and three big lines). The camera shot is the NASA clip the reframe tests use.
"""

import os
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from services.v1.video import reframe as rf
from services.v1.video import screens as sc

from conftest import API_KEY, ROOT

DATA = os.path.join(ROOT, "tests", "data")
SPEAKER = os.path.join(DATA, "reframe_speaker.mp4")


def slide(crowded):
    """A 1280x720 slide: white, dark text."""
    import cv2

    img = np.full((720, 1280, 3), 245, np.uint8)
    ink = (60, 30, 20)
    cv2.putText(img, "Grow Your Agency", (60, 90), cv2.FONT_HERSHEY_SIMPLEX, 1.6, ink, 3, cv2.LINE_AA)
    if crowded:
        for column in range(3):
            for row in range(14):
                x, y = 60 + column * 400, 160 + row * 38
                cv2.putText(img, "lead follow up in five minutes", (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, ink, 1, cv2.LINE_AA)
    else:
        for row, line in enumerate(["Call", "Book", "Close"]):
            cv2.putText(img, line, (120, 260 + row * 140), cv2.FONT_HERSHEY_SIMPLEX, 2.6, ink, 5, cv2.LINE_AA)
    return img


def camera_frame():
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "1", "-i", SPEAKER, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
        capture_output=True, check=True,
    )
    w, h = rf.probe(SPEAKER)["width"], rf.probe(SPEAKER)["height"]
    return np.frombuffer(out.stdout, np.uint8).reshape(h, w, 3)


def slide_video(path, parts, seconds=3):
    """A video made of the given slides, `seconds` each, with silent sound."""
    import cv2

    folder = os.path.dirname(path)
    inputs = []
    for index, crowded in enumerate(parts):
        picture = os.path.join(folder, f"slide{index}.png")
        cv2.imwrite(picture, slide(crowded))
        inputs += ["-loop", "1", "-t", str(seconds), "-i", picture]
    n = len(parts)
    graph = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0,fps=25,format=yuv420p[v]"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *inputs, "-f", "lavfi", "-t", str(seconds * n), "-i", "anullsrc=r=16000:cl=mono",
         "-filter_complex", graph, "-map", "[v]", "-map", f"{n}:a", "-c:v", "libx264", "-preset", "ultrafast", "-shortest", path],
        check=True,
    )
    return path


# --- One frame -------------------------------------------------------------------------------

def test_a_crowded_slide_is_busy():
    signals = sc.frame_signals(slide(crowded=True))
    assert signals["flat"] > 0.55
    assert sc.kind_of(signals) == "busy_slide"


def test_a_simple_slide_is_readable():
    signals = sc.frame_signals(slide(crowded=False))
    assert signals["small_marks"] < 0.6 * max(1, signals["marks"])
    assert sc.kind_of(signals) == "slide"


def test_a_camera_shot_is_camera():
    assert sc.kind_of(sc.frame_signals(camera_frame())) == "camera"


def test_a_big_face_makes_a_flat_frame_a_camera_shot():
    assert sc.kind_of({"flat": 0.8, "marks": 10, "small_marks": 2, "face": 0.05}) == "camera"
    assert sc.kind_of({"flat": 0.8, "marks": 10, "small_marks": 2, "face": 0.001}) == "slide"


def test_mostly_screen_needs_half_the_frames():
    kinds = lambda *k: [{"kind": one} for one in k]
    assert sc.mostly_screen(kinds("slide", "busy_slide", "camera"))
    assert sc.mostly_screen(kinds("slide", "camera"))
    assert not sc.mostly_screen(kinds("camera", "camera", "slide"))
    assert not sc.mostly_screen([])


# --- A video ---------------------------------------------------------------------------------

def test_the_map_follows_the_slides_over_time(tmp_path):
    video = slide_video(str(tmp_path / "talk.mp4"), [True, False])
    found = sc.screen_map(video, every=1)
    kinds = [f["kind"] for f in found["frames"]]
    assert found["every"] == 1 and found["width"] == 1280
    assert kinds[:3] == ["busy_slide"] * 3
    assert kinds[-2:] == ["slide"] * 2
    assert [f["time"] for f in found["frames"][:3]] == [0, 1, 2]


def test_the_map_reads_only_the_range_asked_for(tmp_path):
    video = slide_video(str(tmp_path / "talk.mp4"), [True, False])
    found = sc.screen_map(video, every=1, start=3, end=6)
    assert found["frames"][0]["time"] == 3
    assert {f["kind"] for f in found["frames"]} == {"slide"}


def test_a_file_without_a_picture_is_refused(tmp_path):
    sound = tmp_path / "sound.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-t", "1", "-i", "anullsrc", str(sound)], check=True)
    with pytest.raises(sc.ScreensError):
        sc.screen_map(str(sound))


# --- Reframe -----------------------------------------------------------------------------------

def test_fit_shows_a_slide_whole(tmp_path):
    video = slide_video(str(tmp_path / "talk.mp4"), [False, False], seconds=2)
    out = str(tmp_path / "tall.mp4")
    result = rf.reframe_video(video, out, str(tmp_path), {"screens": "fit", "output_width": 360})
    assert result["layout"] == "whole_screen"
    assert (result["width"], result["height"]) == (360, 640)
    frame = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", "1", "-i", out, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    picture = np.frombuffer(frame, np.uint8).reshape(640, 360)
    # The white slide fills the width in the middle; above and below it is darkened.
    assert picture[320, 5:355].mean() > 200
    assert picture[20, :].mean() < picture[320, 5:355].mean() - 40


def test_fit_still_follows_a_camera_shot(tmp_path):
    out = str(tmp_path / "tall.mp4")
    result = rf.reframe_video(SPEAKER, out, str(tmp_path), {"screens": "fit", "follow": "largest_face", "output_width": 360})
    assert result["layout"] == "follow"


def test_crop_is_the_default_and_unknown_modes_are_refused(tmp_path):
    assert rf.DEFAULTS["screens"] == "crop"
    with pytest.raises(rf.ReframeError):
        rf.reframe_video(SPEAKER, str(tmp_path / "x.mp4"), str(tmp_path), {"screens": "zoom"})


# --- The request -------------------------------------------------------------------------------

@pytest.fixture
def file_server(tmp_path):
    slide_video(str(tmp_path / "talk.mp4"), [True, False], seconds=2)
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


def test_request_gives_a_kind_for_each_frame(client, file_server):
    res = client.post(
        "/v1/video/screens",
        json={"media_url": f"{file_server}/talk.mp4", "every": 1, "id": "s-1"},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["id"] == "s-1"
    kinds = [f["kind"] for f in body["response"]["frames"]]
    assert kinds[0] == "busy_slide" and kinds[-1] == "slide"


def test_request_needs_the_api_key_and_a_file(client):
    assert client.post("/v1/video/screens", json={"media_url": "https://example.com/a.mp4"}).status_code == 401
    assert client.post("/v1/video/screens", json={"every": 2}, headers={"X-API-Key": API_KEY}).status_code == 400
