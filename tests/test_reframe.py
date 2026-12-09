"""
/v1/video/reframe: follow the person talking when making a tall video from a wide one.

The camera rules are checked on made-up analysis data. The face finding, the speaker model
and the FFmpeg render run for real on two short clips of NASA footage (public domain):
reframe_speaker.mp4 is three astronauts, the one on the left holding the microphone and
talking; reframe_cut.mp4 is four seconds of that, then a camera cut to one astronaut in the
middle of a different room.
"""

import json
import os
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from services.v1.video import reframe as rf

from conftest import API_KEY, ROOT

DATA = os.path.join(ROOT, "tests", "data")
SPEAKER = os.path.join(DATA, "reframe_speaker.mp4")
CUT = os.path.join(DATA, "reframe_cut.mp4")
SETTINGS = dict(rf.DEFAULTS)


def size_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", path], capture_output=True, text=True)
    s = json.loads(out.stdout)["streams"][0]
    return s["width"], s["height"]


# --- Sound features ----------------------------------------------------------------------

def test_mfcc_matches_python_speech_features():
    ref = np.load(os.path.join(DATA, "mfcc_reference.npz"))
    got = rf.mfcc(ref["audio"])
    assert got.shape == ref["mfcc"].shape
    assert np.abs(got - ref["mfcc"]).max() < 1e-6


def test_mfcc_of_nothing_is_empty():
    assert rf.mfcc(np.zeros(0)).shape == (0, 13)


# --- Shapes ------------------------------------------------------------------------------

def test_tall_crop_of_a_wide_video_moves_sideways():
    assert rf.crop_box(1920, 1080, "9:16") == {"width": 608, "height": 1080, "moves": True, "y": 0}


def test_wide_crop_of_a_tall_video_sits_in_the_middle():
    box = rf.crop_box(1080, 1920, "1:1")
    assert box["width"] == 1080 and box["height"] == 1080 and box["moves"] is False and box["y"] == 420


def test_output_sizes():
    assert rf.output_size("9:16", 1080) == (1080, 1920)
    assert rf.output_size("4:5", 1080) == (1080, 1350)
    assert rf.output_size("1:1", 720) == (720, 720)


def test_a_given_path_is_sorted_and_kept_inside_the_frame():
    crop = {"width": 400}
    pts = rf.clean_path([{"time": 3, "x": 5000}, {"time": 1, "x": -20}], crop, 1280)
    assert pts == [{"time": 0.0, "x": 0}, {"time": 1.0, "x": 0}, {"time": 3.0, "x": 880}]


# --- Camera rules (made-up analysis) -------------------------------------------------------

def analysis(n, tracks, cuts=(0,), scored=True):
    out = []
    for i, t in enumerate(tracks):
        cx = np.full(n, np.nan)
        score = np.full(n, np.nan)
        a, b = t.get("span", (0, n))
        cx[a:b] = t["x"]
        score[a:b] = t.get("talk", np.full(n, -5.0))[a:b]
        area = np.where(np.isfinite(cx), t.get("area", 100.0), np.nan)
        out.append({"id": i, "cx": cx, "area": area, "score": score, "shot": 0})
    return {"frames": n, "tracks": out, "cuts": list(cuts), "scored": scored}


def talk(n, *ranges):
    s = np.full(n, -5.0)
    for a, b in ranges:
        s[a:b] = 3.0
    return s


def test_follows_whoever_talks_and_cuts_when_they_change():
    n = 250  # 10 s
    a = analysis(n, [{"x": 200, "talk": talk(n, (0, 100))}, {"x": 1000, "talk": talk(n, (100, 250))}])
    who = rf.choose_shots(a, "speaker", SETTINGS)
    assert who[50] == 0 and who[200] == 1
    switch = int(np.flatnonzero(np.diff(who))[0]) + 1
    assert 100 <= switch <= 125  # after the new speaker has talked a little, not before


def test_a_short_interjection_does_not_move_the_camera():
    n = 250
    a = analysis(n, [{"x": 200, "talk": talk(n, (0, 250))}, {"x": 1000, "talk": talk(n, (100, 108))}])
    who = rf.choose_shots(a, "speaker", SETTINGS)
    assert set(who.tolist()) == {0}


def test_a_listener_who_only_looks_half_like_talking_does_not_take_the_camera():
    # while someone off camera talks, a listener's score drifts up to about -1 and blips over
    # zero for under a second (seen on a NASA news conference); the camera stays put
    n = 250
    listener = np.full(n, -1.0)
    listener[150:170] = 0.5
    a = analysis(n, [{"x": 200, "talk": talk(n, (0, 100))}, {"x": 1000, "talk": listener}])
    assert set(rf.choose_shots(a, "speaker", SETTINGS).tolist()) == {0}


def test_never_cuts_more_often_than_the_hold_time():
    n = 300
    a = analysis(n, [
        {"x": 200, "talk": talk(n, (0, 60), (90, 120))},
        {"x": 1000, "talk": talk(n, (60, 90), (120, 300))},
    ])
    who = rf.choose_shots(a, "speaker", dict(SETTINGS, min_hold=3.0))
    switches = np.flatnonzero(np.diff(who)) + 1
    assert all(b - a >= 75 for a, b in zip(switches[:-1], switches[1:]))


def test_holds_on_the_last_speaker_when_nobody_on_screen_talks():
    n = 250
    a = analysis(n, [{"x": 200, "talk": talk(n, (0, 50))}, {"x": 1000}])
    assert set(rf.choose_shots(a, "speaker", SETTINGS).tolist()) == {0}


def test_an_off_screen_voice_first_starts_on_whoever_talks_next():
    # nobody on screen talks for the first 4 s (a question from off camera); the face on the
    # left scores a little higher while silent, but the one on the right answers
    n = 250
    a = analysis(n, [
        {"x": 200, "talk": np.where(np.arange(n) < 100, -2.0, -5.0)},
        {"x": 1000, "talk": talk(n, (100, 250))},
    ])
    who = rf.choose_shots(a, "speaker", SETTINGS)
    assert set(who.tolist()) == {1}


def test_a_camera_cut_moves_at_once_to_the_new_shot():
    n = 200
    a = analysis(n, [
        {"x": 200, "talk": talk(n, (0, 100)), "span": (0, 100)},
        {"x": 1000, "talk": talk(n, (100, 200)), "span": (100, 200)},
    ], cuts=(0, 100))
    who = rf.choose_shots(a, "speaker", dict(SETTINGS, min_hold=10))
    assert who[99] == 0 and who[100] == 1


def test_largest_face_mode_ignores_who_is_talking():
    n = 100
    a = analysis(n, [{"x": 200, "talk": talk(n, (0, 100)), "area": 50.0}, {"x": 1000, "area": 400.0}])
    assert set(rf.choose_shots(a, "largest_face", SETTINGS).tolist()) == {1}


def test_camera_path_jumps_between_speakers_and_stays_in_frame():
    n = 250
    a = analysis(n, [{"x": 30, "talk": talk(n, (0, 125))}, {"x": 1250, "talk": talk(n, (125, 250))}])
    who = rf.choose_shots(a, "speaker", SETTINGS)
    left = rf.camera_path(a, who, {"width": 1280}, {"width": 404}, SETTINGS)
    assert left[10] == 0 and left[-1] == 1280 - 404
    switch = int(np.flatnonzero(np.diff(who))[0]) + 1
    assert left[switch - 1] == 0 and left[switch] == 876  # a cut, not a pan

    points = rf.path_points(left)
    assert points[0] == {"time": 0.0, "x": 0} and len(points) == 2


# --- Real footage ----------------------------------------------------------------------------

def test_follows_the_astronaut_who_is_talking(tmp_path):
    out = str(tmp_path / "out.mp4")
    result = rf.reframe_video(SPEAKER, out, str(tmp_path), {})
    assert result["faces"] == 3
    assert size_of(out) == (1080, 1920)
    # the one talking stands on the left: the crop sits on the left third of the 640 wide frame
    xs = [p["x"] for p in result["path"]]
    assert max(xs) < 160, xs
    assert result["switches"] == 0 and result["camera_cuts"] == 0
    assert result["crop"] == {"width": 202, "height": 360}


def test_finds_the_camera_cut_and_follows_the_new_shot(tmp_path):
    out = str(tmp_path / "out.mp4")
    result = rf.reframe_video(CUT, out, str(tmp_path), {})
    assert result["camera_cuts"] == 1
    before = [p["x"] for p in result["path"] if p["time"] < 3.9]
    after = [p["x"] for p in result["path"] if p["time"] >= 4.1]
    assert max(before) < 160
    assert all(180 < x < 260 for x in after), after  # the astronaut in the middle


def test_a_given_path_skips_the_analysis(tmp_path, monkeypatch):
    def no_analysis(*a, **k):
        raise AssertionError("should not analyse")

    monkeypatch.setattr(rf, "analyse", no_analysis)
    out = str(tmp_path / "out.mp4")
    result = rf.reframe_video(SPEAKER, out, str(tmp_path), {"path": [{"time": 0, "x": 0}, {"time": 4, "x": 438}], "aspect": "1:1", "output_width": 360})
    assert size_of(out) == (360, 360)
    assert result["path"] == [{"time": 0.0, "x": 0}, {"time": 4.0, "x": 280}]


def test_center_mode_does_not_look_for_faces(tmp_path, monkeypatch):
    monkeypatch.setattr(rf, "analyse", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no")))
    result = rf.reframe_video(SPEAKER, str(tmp_path / "o.mp4"), str(tmp_path), {"follow": "center"})
    assert result["path"] == [{"time": 0.0, "x": 219}]


def duration_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True)
    return float(out.stdout)


def frame_at(path, seconds, ss_first=False):
    """One small grey frame as numbers, to compare pictures."""
    seek = ["-ss", str(seconds)]
    cmd = ["ffmpeg", "-v", "error", *(seek if ss_first else []), "-i", path, *([] if ss_first else seek), "-frames:v", "1", "-vf", "scale=64:36,format=gray", "-f", "rawvideo", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, dtype=np.uint8).astype(int)


def test_a_range_is_whole_seconds_inside_the_video():
    info = {"duration": 10.0}
    assert rf.choose_span(info) is None
    assert rf.choose_span(info, 2, 5) == (2.0, 3.0)
    assert rf.choose_span(info, None, 4) == (0.0, 4.0)
    assert rf.choose_span(info, 6) == (6.0, 4.0)
    assert rf.choose_span(info, 6, 99) == (6.0, 4.0)  # an end past the video stops at its end
    with pytest.raises(rf.ReframeError, match="past the end"):
        rf.choose_span(info, 10)
    with pytest.raises(rf.ReframeError, match="after the start"):
        rf.choose_span(info, 5, 5)


def test_seeking_goes_before_the_input_only_for_a_range():
    assert rf.seek_args({}) == []
    assert rf.seek_args({"span": (1.5, 2.25)}) == ["-ss", "1.500", "-t", "2.250"]


def test_render_seeks_and_burns_captions_in_one_pass(monkeypatch, tmp_path):
    calls = []

    class Done:
        returncode = 0
        stderr = ""

    monkeypatch.setattr(rf.subprocess, "run", lambda cmd, **k: calls.append(cmd) or Done())
    crop = {"width": 608, "height": 1080, "y": 0}
    rf.render("in.mp4", "out.mp4", crop, [{"time": 0, "x": 10}], 1080, 1920, str(tmp_path / "c.txt"), True, {"span": (30, 160)}, "/w/it's.ass")
    (cmd,) = calls
    assert cmd[cmd.index("-i") - 4: cmd.index("-i")] == ["-ss", "30.000", "-t", "160.000"]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph == "[0:v]crop=608:1080:10:0,scale=1080:1920:flags=lanczos,ass=filename='/w/it'\\''s.ass',setsar=1[v]"
    assert cmd.count("libx264") == 1


def test_a_range_is_cut_reframed_and_captioned_in_one_go(tmp_path, monkeypatch):
    monkeypatch.setattr(rf, "analyse", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no")))
    captions = tmp_path / "captions.ass"
    captions.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 360\nPlayResY: 640\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, BackColour, BorderStyle, Outline, Shadow, Alignment, MarginV\n"
        "Style: Default,Arial,120,&H00FFFFFF,&H00000000,3,0,0,5,0\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Text\n"
        "Dialogue: 0,0:00:00.00,0:00:09.00,Default,HELLO\n"
    )
    plain, captioned = str(tmp_path / "plain.mp4"), str(tmp_path / "captioned.mp4")
    options = {"follow": "center", "start": 2, "end": 5, "output_width": 360}
    result = rf.reframe_video(SPEAKER, plain, str(tmp_path), options)
    rf.reframe_video(SPEAKER, captioned, str(tmp_path), options, str(captions))
    assert result["start"] == 2 and result["duration"] == 3
    assert abs(duration_of(plain) - 3) < 0.15
    assert size_of(captioned) == (360, 640)
    # The clip starts on the source's picture at 2 s, cropped: its first frame matches a
    # centre crop of that source frame far better than one from the start of the video.
    first = frame_at(plain, 0.1)
    want = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2.1", "-i", SPEAKER, "-frames:v", "1", "-vf", "crop=ih*9/16:ih,scale=360:640,scale=64:36,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    early = subprocess.run(["ffmpeg", "-v", "error", "-i", SPEAKER, "-frames:v", "1", "-vf", "crop=ih*9/16:ih,scale=360:640,scale=64:36,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    want, early = (np.frombuffer(x, dtype=np.uint8).astype(int) for x in (want, early))
    assert np.abs(first - want).mean() < np.abs(first - early).mean()
    # The captions are in the picture.
    assert np.abs(frame_at(captioned, 1) - frame_at(plain, 1)).mean() > 2


def test_a_file_with_no_video_is_refused(tmp_path):
    audio = os.path.join(DATA, "jfk.ogg")
    with pytest.raises(rf.ReframeError):
        rf.reframe_video(audio, str(tmp_path / "o.mp4"), str(tmp_path), {})


# --- The request -----------------------------------------------------------------------------

@pytest.fixture
def file_server():
    handler = partial(SimpleHTTPRequestHandler, directory=DATA)
    handler.log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as app_module
    from routes.v1.video import reframe as route

    uploads = []

    def fake_upload(path):
        kept = tmp_path / os.path.basename(path)
        with open(path, "rb") as src, open(kept, "wb") as dst:
            dst.write(src.read())
        uploads.append(str(kept))
        return f"https://files.example.com/{os.path.basename(path)}"

    monkeypatch.setattr(route, "upload_file", fake_upload)
    monkeypatch.delenv("REDIS_URL", raising=False)
    application = app_module.create_app()
    application.testing = True
    c = application.test_client()
    c.uploads = uploads
    return c


def test_request_reframes_and_uploads(client, file_server):
    res = client.post("/v1/video/reframe", json={"video_url": f"{file_server}/reframe_speaker.mp4", "id": "clip-1"}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["id"] == "clip-1"
    r = body["response"]
    assert r["file_url"].startswith("https://files.example.com/") and r["file_url"].endswith("_reframed.mp4")
    assert r["width"] == 1080 and r["height"] == 1920 and r["faces"] == 3
    assert size_of(client.uploads[0]) == (1080, 1920)


def test_request_needs_the_api_key_and_a_video(client):
    assert client.post("/v1/video/reframe", json={"video_url": "https://x.example/a.mp4"}).status_code == 401
    res = client.post("/v1/video/reframe", json={"aspect": "9:16"}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 400
    res = client.post("/v1/video/reframe", json={"video_url": "https://x.example/a.mp4", "follow": "dog"}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 400


def test_request_takes_a_range_and_captions(client, file_server, tmp_path):
    res = client.post(
        "/v1/video/reframe",
        json={"video_url": f"{file_server}/reframe_speaker.mp4", "follow": "center", "start": 1, "end": 3, "subtitles_url": f"{file_server}/reframe_captions.ass", "output_width": 360},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["response"]["start"] == 1
    assert abs(duration_of(client.uploads[0]) - 2) < 0.15


def test_request_refuses_a_range_past_the_end(client, file_server):
    res = client.post("/v1/video/reframe", json={"video_url": f"{file_server}/reframe_speaker.mp4", "start": 500}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 400
    assert "past the end" in res.get_json()["message"]


def test_request_says_when_the_file_is_not_a_video(client, file_server):
    res = client.post("/v1/video/reframe", json={"video_url": f"{file_server}/jfk.ogg"}, headers={"X-API-Key": API_KEY})
    assert res.status_code == 400
    assert "no video" in res.get_json()["message"]


def _track(first, last):
    t = rf.Track(0, 0)
    for f in range(first, last + 1):
        t.add(f, (0, 0, 10, 10), None)
    return t


def test_a_face_alone_on_screen_is_not_scored_for_talking():
    # Who is talking only matters when two faces are on screen at once.
    alone = _track(0, 50)
    assert not rf._shares_screen(alone, done=[_track(60, 90)], open_tracks=[])
    assert not rf._shares_screen(alone, done=[], open_tracks=[_track(55, 70)])


def test_a_face_sharing_the_screen_is_scored():
    a = _track(0, 50)
    assert rf._shares_screen(a, done=[_track(40, 90)], open_tracks=[])
    assert rf._shares_screen(a, done=[], open_tracks=[_track(30, 70)])
    assert rf._shares_screen(a, done=[_track(0, 10)], open_tracks=[])


# --- Speed: faces looked for a few times a second ---------------------------------------------

def _padded_face_crop(frame, box):
    """The crop as LR-ASD's demo cuts it: pad the whole frame, then slice (the slow way)."""
    import cv2

    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    bs = max(w, h) / 2
    cs = 0.40
    cx, cy = x0 + w / 2, y0 + h / 2
    pad = int(bs * 3) + 2
    padded = cv2.copyMakeBorder(frame, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(110, 110, 110))
    ya, yb = int(cy - bs) + pad, int(cy + bs * (1 + 2 * cs)) + pad
    xa, xb = int(cx - bs * (1 + cs)) + pad, int(cx + bs * (1 + cs)) + pad
    face = cv2.resize(padded[ya:yb, xa:xb], (224, 224))
    return cv2.cvtColor(face, cv2.COLOR_BGR2GRAY)[56:168, 56:168]


@pytest.mark.parametrize("box", [
    (300.0, 200.0, 380.5, 290.2),  # well inside the frame
    (2.0, 5.0, 90.0, 100.0),  # touching the top left corner
    (560.0, 300.0, 639.0, 359.0),  # running off the bottom right
    (-20.0, -10.0, 40.0, 60.0),  # partly outside
])
def test_face_crop_is_the_same_as_cropping_a_padded_frame(box):
    import cv2

    rng = np.random.default_rng(1)
    frame = rng.integers(0, 255, (360, 640, 3), dtype=np.uint8)
    assert np.array_equal(rf._face_crop(frame, box, cv2), _padded_face_crop(frame, box))


def test_faces_are_looked_for_every_fifth_frame_only(monkeypatch):
    import cv2

    looked = []
    real_create = cv2.FaceDetectorYN.create

    class Counting:
        def __init__(self, detector):
            self.detector = detector

        def detect(self, image):
            looked.append(1)
            return self.detector.detect(image)

    monkeypatch.setattr(cv2.FaceDetectorYN, "create", lambda *a: Counting(real_create(*a)))
    info = rf.probe(SPEAKER)
    analysis = rf.analyse(SPEAKER, info, "speaker", info["has_audio"])
    frames = analysis["frames"]
    assert len(looked) <= frames // rf.DETECT_EVERY + 2
    # boxes are still filled in on every frame of each face's track
    track = analysis["tracks"][0]
    span = np.flatnonzero(np.isfinite(track["cx"]))
    assert span.size == span[-1] - span[0] + 1
    assert set(analysis["timings"]) == {"audio", "decode", "cuts", "faces", "crops", "speaker"}


def test_looking_less_often_follows_the_same_face_as_every_frame():
    info = rf.probe(CUT)
    crop = rf.crop_box(info["width"], info["height"], "9:16")
    paths = []
    for every in (1, rf.DETECT_EVERY):
        analysis = rf.analyse(CUT, info, "speaker", info["has_audio"], detect_every=every)
        who = rf.choose_shots(analysis, "speaker", SETTINGS)
        paths.append(rf.camera_path(analysis, who, info, crop, SETTINGS))
    assert len(paths[0]) == len(paths[1])
    assert np.abs(paths[0] - paths[1]).max() <= 8  # pixels of a 640 wide frame
