"""
/v1/video/thumbnail/frames and /v1/image/thumbnail: pick the frames that make good
thumbnails, and draw branded thumbnails from them for each platform.

Frames are picked for real (YuNet, FFmpeg) on the test clip, the person is cut out for real
(MediaPipe on LiteRT), and the layouts are drawn for real in Chromium.
"""

import os
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from services.v1.image import thumbnail
from services.v1.image.thumbnail import frames, layouts
from services.v1.video import cutout
from services.v1.video.motion import find_browser

from conftest import API_KEY, ROOT

DATA = os.path.join(ROOT, "tests", "data")
CLIP = os.path.join(DATA, "reframe_cut.mp4")  # 640x360, 8 s, two people, with sound

needs_browser = pytest.mark.skipif(
    not find_browser() and not os.environ.get("REQUIRE_HYPERFRAMES"),
    reason="no Chromium on this machine",
)


def size_of(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    w, h = out.split(",")
    return int(w), int(h)


def pixel(path, x, y):
    """The colour at (x, y), given as shares of the picture."""
    w, h = size_of(path)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vf", f"crop=1:1:{int(x * w)}:{int(y * h)}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout
    return tuple(raw[:3])


def close(a, b, tolerance=24):
    return all(abs(int(p) - int(q)) <= tolerance for p, q in zip(a, b))


@pytest.fixture(scope="module")
def still(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("still") / "still.jpg")
    thumbnail.still_at(CLIP, 2.0, path)
    return path


# --- Picking frames ----------------------------------------------------------------------------

def test_samples_about_once_a_second_and_never_more_than_300():
    times, asked = frames.sample_times(8.0, extra=[3.25, 99, -1])
    assert len(times) == 8 and times[0] == 0.5 and times[-1] == 7.5
    assert asked == [3.25]  # times outside the video are dropped
    long_times, _ = frames.sample_times(3600.0)
    assert len(long_times) == frames.MAX_SAMPLES


def test_scores_reward_a_big_face_good_light_and_sharpness():
    assert frames.face_score(0.25) == 1.0 and frames.face_score(0.05) == pytest.approx(0.2)
    assert frames.light_score(140) == 1.0 and frames.light_score(0) == 0.0 and frames.light_score(255) < 0.2
    good = frames.combine({"face": 1, "sharp": 1, "light": 1}, has_faces=True)
    blurry = frames.combine({"face": 1, "sharp": 0.2, "light": 1}, has_faces=True)
    assert good == 1.0 and blurry < good
    # A video with nobody in it is judged on sharpness and light alone.
    assert frames.combine({"face": 0, "sharp": 1, "light": 1}, has_faces=False) == 1.0


def test_a_hand_over_the_face_loses_to_a_clear_face():
    # Measured on a remote podcast: the finder drew one box around the guest's face and the
    # hand over it, wider than his usual face and found with less confidence.
    assert frames.clear_score(0.93) == 1.0 and frames.clear_score(0.7) == 0.0
    assert frames.clear_score(0.769) == pytest.approx(0.345)
    full = frames.full_face_width([0.165, 0.17, 0.17, 0.175, 0.245])
    assert full == pytest.approx(0.1955)
    assert frames.face_score(0.245, full) == 1.0 and frames.face_score(0.25) == 1.0
    covered = frames.combine({"face": frames.face_score(0.245, full), "sharp": 0.638, "light": 0.9,
                              "clear": frames.clear_score(0.769)}, has_faces=True)
    clear = frames.combine({"face": frames.face_score(0.17, full), "sharp": 0.9, "light": 0.9,
                            "clear": frames.clear_score(0.93)}, has_faces=True)
    assert clear - covered > 0.15
    # Faces usually bigger than GOOD_FACE still earn full marks at GOOD_FACE.
    assert frames.full_face_width([0.4, 0.42]) == frames.GOOD_FACE and frames.full_face_width([]) == frames.GOOD_FACE


def test_picked_frames_are_spread_through_the_video():
    samples = [{"time": t, "score": s} for t, s in [(1, 0.9), (1.5, 0.95), (2, 0.8), (6, 0.5), (9, 0.4)]]
    picked = frames.spread_pick(samples, 3, 10.0)
    times = [p["time"] for p in picked]
    assert times == [1.5, 6, 9]  # 1 and 2 are too close to the best one
    kept = frames.spread_pick(samples, 2, 10.0, keep=[samples[4]])
    assert [p["time"] for p in kept] == [1.5, 9]


def test_picks_sharp_frames_with_faces_from_the_clip(tmp_path):
    result = frames.pick_frames(CLIP, str(tmp_path), count=3, times=[4.0])
    assert result["faces"] is True and result["width"] == 640 and result["height"] == 360
    assert len(result["frames"]) == 3
    times = [f["time"] for f in result["frames"]]
    assert times == sorted(times)
    assert min(b - a for a, b in zip(times, times[1:])) >= 2.0
    for f in result["frames"]:
        assert f["face"] is not None and 0 < f["face"]["width"] < 1
        assert 0 <= f["score"] <= 1 and set(f["parts"]) == {"face", "sharp", "light", "clear"}
        assert "sure" not in f["face"]
        assert size_of(f["path"]) == (640, 360)


def test_a_file_with_no_picture_is_refused(tmp_path):
    sound = tmp_path / "sound.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(sound)], check=True)
    with pytest.raises(cutout.CutoutError):
        frames.pick_frames(str(sound), str(tmp_path))


# --- Cutting the person out of a still ----------------------------------------------------------

def test_cuts_the_person_out_of_a_still_as_a_see_through_png(still, tmp_path):
    out = str(tmp_path / "person.png")
    box = cutout.cut_still(still, out)
    assert box is not None and 0 < box["width"] <= 1 and 0 < box["height"] <= 1
    import cv2

    img = cv2.imread(out, cv2.IMREAD_UNCHANGED)
    assert img.shape[2] == 4
    alpha = img[:, :, 3]
    assert alpha.max() == 255 and alpha.min() == 0  # the person, and see-through around them


def test_only_the_person_with_the_face_is_kept():
    mask = np.zeros((100, 100), np.float32)
    mask[10:40, 10:30] = 1  # the person
    mask[60:90, 70:95] = 1  # a poster behind them
    kept = cutout.main_person(mask, face={"x": 0.12, "y": 0.12, "width": 0.1, "height": 0.1})
    assert kept[20, 20] == 1 and kept[75, 80] == 0
    biggest = cutout.main_person(mask)
    assert biggest[75, 80] == 1 and biggest[20, 20] == 0


def test_a_picture_with_nobody_in_it_has_no_cut_out(tmp_path):
    grey = str(tmp_path / "grey.png")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x180", "-frames:v", "1", grey], check=True)
    assert cutout.cut_still(grey, str(tmp_path / "p.png")) is None


# --- Layouts ----------------------------------------------------------------------------------

def test_words_are_escaped_and_starred_words_are_highlighted():
    assert layouts.words_html("Make *$10K* <b>now</b>") == "Make <em>$10K</em> &lt;b&gt;now&lt;/b&gt;"
    assert layouts.words_html("a * b") == "a  b"


def test_requests_are_checked_before_anything_is_drawn():
    with pytest.raises(thumbnail.ThumbnailError, match="Unknown layout"):
        thumbnail.check_request("nope", ["youtube"], "x")
    with pytest.raises(thumbnail.ThumbnailError, match="Unknown platform"):
        thumbnail.check_request("big_face", ["myspace"], "x")
    with pytest.raises(thumbnail.ThumbnailError, match="needs words"):
        thumbnail.check_request("headline_bar", ["youtube"], " ")
    with pytest.raises(thumbnail.ThumbnailError, match="at most 12 words"):
        thumbnail.check_request("big_face", ["youtube"], " ".join(["word"] * 13))
    thumbnail.check_request("clean_cover", ["tiktok"], "")  # a clean cover needs no words


def test_big_number_takes_the_first_word_with_a_digit():
    assert layouts.split_number("Make *$10K* a month") == ("$10K", "Make a month")
    assert layouts.split_number("73% of people") == ("73%", "of people")
    assert layouts.split_number("No numbers here") == (None, "No numbers here")


def test_layouts_that_need_more_say_what():
    with pytest.raises(thumbnail.ThumbnailError, match="needs a number"):
        thumbnail.check_request("big_number", ["youtube"], "Lessons from orbit")
    with pytest.raises(thumbnail.ThumbnailError, match="needs a second picture"):
        thumbnail.check_request("before_after", ["youtube"], "Then and now")
    thumbnail.check_request("before_after", ["youtube"], "Then and now", after="after.jpg")
    thumbnail.check_request("point_at", ["youtube"], "Look at this")  # nobody needs cutting out
    assert "point_at" not in layouts.NEEDS_CUTOUT


def test_brand_falls_back_to_defaults_for_bad_values():
    brand = thumbnail.clean_brand({"primary": "#46e5b7", "accent": "red", "heading_font": "Bebas Neue", "body_font": "x;}"})
    assert brand["primary"] == "#46e5b7" and brand["accent"] == thumbnail.DEFAULT_BRAND["accent"]
    assert brand["heading_font"] == "Bebas Neue" and brand["body_font"] == thumbnail.DEFAULT_BRAND["body_font"]
    assert thumbnail.is_dark("#111111") and not thumbnail.is_dark("#ffd400")


def test_platform_sizes_are_the_published_ones():
    sizes = {name: spec[:2] for name, spec in thumbnail.PLATFORMS.items()}
    assert sizes["youtube"] == (3840, 2160) and sizes["youtube_shorts"] == (2160, 3840)
    assert sizes["instagram_reels"] == (1080, 1920) and sizes["tiktok"] == (1080, 1920)
    # Big pictures are drawn at half size with a 2x pixel ratio.
    assert thumbnail.render_size(3840, 2160) == (1920, 1080, 2)
    assert thumbnail.render_size(1080, 1920) == (1080, 1920, 1)


@needs_browser
def test_headline_bar_is_drawn_at_each_platform_size_in_the_brand_colour(still, tmp_path):
    made = thumbnail.make_thumbnails(
        still, str(tmp_path), "headline_bar", ["youtube", "instagram_reels"],
        words="Two people *talking*", brand={"primary": "#46e5b7"}, png=True,
    )
    assert [m["platform"] for m in made] == ["youtube", "instagram_reels"]
    youtube, reels = made
    assert size_of(youtube["jpg"]) == (3840, 2160) and size_of(youtube["png"]) == (3840, 2160)
    assert size_of(reels["jpg"]) == (1080, 1920)
    words = youtube["boxes"]["words"]
    # A spot inside the bar, left of the words, is the brand's main colour.
    assert close(pixel(youtube["jpg"], max(0.06, words["x"] - 0.02), words["y"] + words["height"] / 2), (0x46, 0xE5, 0xB7))


@needs_browser
@pytest.mark.parametrize("layout", ["clean_cover", "headline_bar", "episode"])
def test_a_vertical_frame_is_shown_whole_on_a_wide_thumbnail(tmp_path, layout):
    # A frame of a vertical clip: red at the very top (the top of the head), blue at the
    # very bottom (the chin), grey between. Cropped to fill a wide picture, both are lost.
    tall = str(tmp_path / "tall.png")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=360x640", "-frames:v", "1", "-vf",
         "drawbox=x=0:y=0:w=360:h=40:color=red:t=fill,drawbox=x=0:y=600:w=360:h=40:color=blue:t=fill", tall],
        check=True,
    )
    made = thumbnail.make_thumbnails(
        tall, str(tmp_path / "out"), layout, ["youtube", "youtube_shorts"], words="Whole face", episode="EP 8",
    )
    wide, vertical = made
    # The frame sits whole on the right; across the picture, its very top and bottom show.
    across = [x / 20 for x in range(10, 20)]
    tops = [pixel(wide["jpg"], x, 0.02) for x in across]
    bottoms = [pixel(wide["jpg"], x, 0.97) for x in across]
    assert any(r > 50 and r > b * 2 for r, _, b in tops), tops  # red: the top of the head
    assert any(b > 50 and b > r * 2 for r, _, b in bottoms), bottoms  # blue, under the shade: the chin
    # The words keep to the left of the frame.
    assert wide["boxes"]["words"]["x"] + wide["boxes"]["words"]["width"] < 0.66
    # A tall thumbnail still fills its whole picture with the frame.
    assert close(pixel(vertical["jpg"], 0.02, 0.5), (0x80, 0x80, 0x80), tolerance=40)


def test_only_portrait_pictures_count_as_tall():
    assert layouts.is_tall(1080, 1920) and not layouts.is_tall(1920, 1080) and not layouts.is_tall(1080, 1080)


@needs_browser
@pytest.mark.parametrize("layout", sorted(layouts.LAYOUTS))
def test_words_and_logo_stay_inside_every_platforms_safe_area(still, tmp_path, layout):
    logo = tmp_path / "logo.svg"
    logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="60"><rect width="200" height="60" fill="#ffffff"/></svg>')
    made = thumbnail.make_thumbnails(
        still, str(tmp_path / "out"), layout, list(thumbnail.PLATFORMS),
        words="Why *5* people argue about it", logo_path=str(logo),
        after_path=still, episode="EP 12", point={"x": 0.3, "y": 0.7},
    )
    assert len(made) == len(thumbnail.PLATFORMS)
    assert {m["layout"] for m in made} == {layout}
    for m in made:
        _, _, (top, right, bottom, left), _ = thumbnail.PLATFORMS[m["platform"]]
        for name in ("words", "logo"):
            box = m["boxes"][name]
            assert box["x"] >= left / 100 - 0.005, (m["platform"], name, box)
            assert box["y"] >= top / 100 - 0.005, (m["platform"], name, box)
            assert box["x"] + box["width"] <= 1 - right / 100 + 0.005, (m["platform"], name, box)
            assert box["y"] + box["height"] <= 1 - bottom / 100 + 0.005, (m["platform"], name, box)
        if m["platform"] == "youtube":  # clear of the length badge
            words = m["boxes"]["words"]
            assert words["x"] + words["width"] <= 0.80 or words["y"] + words["height"] <= 0.84


def test_finds_a_logo_laid_over_the_video_and_nothing_on_a_plain_one(tmp_path):
    marked = str(tmp_path / "marked.mp4")
    # The clip with a show's logo in its top-left corner: a white badge with dark lettering.
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", CLIP, "-vf",
         "drawbox=x=12:y=10:w=110:h=44:color=white:t=fill,"
         "drawtext=text='SHOW':x=22:y=18:fontsize=28:fontcolor=black",
         "-an", marked],
        check=True,
    )
    assert frames.logo_spots(marked) == {"left"}
    assert frames.logo_spots(CLIP) == set()


def test_the_team_logo_moves_off_or_leaves_a_spot_the_video_already_uses():
    # Wide: top left, or top right for Sticker; the other corner when that one is taken.
    assert thumbnail.logo_side("big_face", 1920, 1080) == "left"
    assert thumbnail.logo_side("big_face", 1920, 1080, {"left"}) == "right"
    assert thumbnail.logo_side("sticker", 1920, 1080, {"right"}) == "left"
    assert thumbnail.logo_side("big_face", 1920, 1080, {"left", "right"}) is None
    # Tall and square: the top middle, left off when the video has a logo there.
    assert thumbnail.logo_side("big_face", 1080, 1920) == "center"
    assert thumbnail.logo_side("big_face", 1080, 1920, {"center"}) is None


@needs_browser
def test_a_logo_already_in_the_corner_is_never_covered(still, tmp_path):
    logo = tmp_path / "logo.svg"
    logo.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="60"><rect width="200" height="60" fill="#ffffff"/></svg>')
    made = thumbnail.make_thumbnails(
        still, str(tmp_path / "out"), "headline_bar", ["youtube", "youtube_shorts"],
        words="Why it works", logo_path=str(logo), logo_taken={"left", "center"},
    )
    by = {m["platform"]: m for m in made}
    # Moved to the free top-right corner on the wide thumbnail...
    assert by["youtube"]["boxes"]["logo"]["x"] > 0.5
    # ...and left off the tall one, whose only logo spot is taken.
    assert "logo" not in by["youtube_shorts"]["boxes"]


@needs_browser
def test_words_that_cannot_fit_are_refused_not_cut_off(still, tmp_path):
    with pytest.raises(thumbnail.ThumbnailError, match="do not fit on the YouTube"):
        thumbnail.make_thumbnails(still, str(tmp_path), "headline_bar", ["youtube"], words="Pneumonoultramicroscopicsilicovolcanoconiosis" * 3)


@needs_browser
def test_cut_out_layouts_refuse_a_frame_with_nobody_in_it(tmp_path):
    grey = str(tmp_path / "grey.jpg")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=640x360", "-frames:v", "1", grey], check=True)
    with pytest.raises(thumbnail.ThumbnailError, match="Nobody could be found"):
        thumbnail.make_thumbnails(grey, str(tmp_path / "out"), "big_face", ["youtube"], words="Hello")


# --- Requests ---------------------------------------------------------------------------------

@pytest.fixture
def file_server(tmp_path):
    shutil.copy(CLIP, tmp_path / "clip.mp4")
    thumbnail.still_at(CLIP, 2.0, str(tmp_path / "still.jpg"))
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    handler.log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as app_module
    from routes.v1.image import thumbnail as image_route
    from routes.v1.video import thumbnail_frames as frames_route

    uploads = []
    kept_dir = tmp_path / "uploads"
    kept_dir.mkdir()

    def fake_upload(path):
        kept = kept_dir / f"{len(uploads)}_{os.path.basename(path)}"
        shutil.copy(path, kept)
        uploads.append(str(kept))
        return f"https://files.example.com/{kept.name}"

    monkeypatch.setattr(image_route, "upload_file", fake_upload)
    monkeypatch.setattr(frames_route, "upload_file", fake_upload)
    monkeypatch.delenv("REDIS_URL", raising=False)
    application = app_module.create_app()
    application.testing = True
    c = application.test_client()
    c.uploads = uploads
    return c


def test_frames_request_hands_back_the_best_frames(client, file_server):
    res = client.post(
        "/v1/video/thumbnail/frames", json={"video_url": f"{file_server}/clip.mp4", "count": 2},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()["response"]
    assert len(body["frames"]) == 2 and body["faces"] is True
    assert all(f["url"].startswith("https://files.example.com/") and "path" not in f for f in body["frames"])
    assert len(client.uploads) == 2


@needs_browser
def test_thumbnail_request_draws_each_platform_from_a_frame_or_a_time(client, file_server):
    res = client.post(
        "/v1/image/thumbnail",
        json={"frame_url": f"{file_server}/still.jpg", "layout": "headline_bar", "platforms": ["youtube", "tiktok"],
              "words": "Hello *there*", "brand": {"primary": "#ffd400"}},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    images = res.get_json()["response"]["images"]
    assert [(i["platform"], i["width"], i["height"]) for i in images] == [("youtube", 3840, 2160), ("tiktok", 1080, 1920)]
    assert size_of(client.uploads[0]) == (3840, 2160)

    res = client.post(
        "/v1/image/thumbnail",
        json={"video_url": f"{file_server}/clip.mp4", "second": 3, "layout": "clean_cover", "platforms": ["instagram_reels"], "png": True},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    image = res.get_json()["response"]["images"][0]
    assert image["url"] and image["png_url"]


@needs_browser
def test_a_refused_thumbnail_says_why(client, file_server):
    res = client.post(
        "/v1/image/thumbnail",
        json={"frame_url": f"{file_server}/still.jpg", "layout": "headline_bar", "platforms": ["youtube"], "words": "x" * 110},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 400
    assert "do not fit" in res.get_json()["message"]


def test_requests_check_their_fields(client, file_server):
    assert client.post("/v1/image/thumbnail", json={"frame_url": "https://x.example/a.jpg"}).status_code == 401
    headers = {"X-API-Key": API_KEY}
    frame = f"{file_server}/still.jpg"
    for path, payload in [
        ("/v1/video/thumbnail/frames", {}),
        ("/v1/video/thumbnail/frames", {"video_url": f"{file_server}/clip.mp4", "count": 50}),
        ("/v1/image/thumbnail", {"layout": "big_face", "platforms": ["youtube"]}),  # no frame or video
        ("/v1/image/thumbnail", {"frame_url": frame, "video_url": frame, "layout": "big_face", "platforms": ["youtube"]}),
        ("/v1/image/thumbnail", {"frame_url": frame, "layout": "zigzag", "platforms": ["youtube"]}),
        ("/v1/image/thumbnail", {"frame_url": frame, "layout": "big_face", "platforms": []}),
        ("/v1/image/thumbnail", {"frame_url": frame, "layout": "big_face", "platforms": ["youtube"], "brand": {"primary": "red"}}),
    ]:
        assert client.post(path, json=payload, headers=headers).status_code == 400, payload


@needs_browser
@needs_browser
def test_before_and_after_takes_its_after_picture_from_the_video(client, file_server):
    response = client.post(
        "/v1/image/thumbnail",
        headers={"X-API-Key": API_KEY},
        json={"video_url": f"{file_server}/clip.mp4", "second": 0.5, "after_second": 5, "layout": "before_after",
              "platforms": ["youtube"], "words": "Then and *now*"},
    )
    assert response.status_code == 200, response.get_json()
    images = response.get_json()["response"]["images"]
    assert [i["layout"] for i in images] == ["before_after"]


@needs_browser
def test_episode_and_point_are_checked(client, file_server):
    base = {"frame_url": f"{file_server}/still.jpg", "platforms": ["youtube"], "words": "Hello there"}
    bad = client.post("/v1/image/thumbnail", headers={"X-API-Key": API_KEY}, json={**base, "layout": "episode", "episode": "<b>12</b>"})
    assert bad.status_code == 400
    bad = client.post("/v1/image/thumbnail", headers={"X-API-Key": API_KEY}, json={**base, "layout": "point_at", "point": {"x": 2, "y": 0.5}})
    assert bad.status_code == 400
    good = client.post("/v1/image/thumbnail", headers={"X-API-Key": API_KEY}, json={**base, "layout": "episode", "episode": "S2 E4"})
    assert good.status_code == 200, good.get_json()


def test_versions_use_the_best_frames_and_take_turns_with_the_layouts(client, file_server):
    res = client.post(
        "/v1/image/thumbnail",
        json={"video_url": f"{file_server}/clip.mp4", "layout": "headline_bar", "layouts": ["clean_cover"],
              "versions": 3, "platforms": ["youtube"], "words": "Who is *right*"},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    images = res.get_json()["response"]["images"]
    assert [i["version"] for i in images] == [1, 2, 3]
    assert [i["layout"] for i in images] == ["headline_bar", "clean_cover", "headline_bar"]
    times = [i["time"] for i in images]
    assert len(set(times)) == 3  # three different frames


@needs_browser
def test_a_frame_we_picked_with_nobody_in_it_falls_back_to_a_headline_bar(still, tmp_path):
    grey = str(tmp_path / "grey.jpg")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=640x360", "-frames:v", "1", grey], check=True)
    made = thumbnail.make_thumbnails(grey, str(tmp_path / "out"), "big_face", ["youtube"], words="Hello", fallback_layout="headline_bar")
    assert made[0]["layout"] == "headline_bar"


def test_stored_files_are_named_for_their_job_so_jobs_never_overwrite_each_other(tmp_path):
    first = tmp_path / "thumbnail_youtube.jpg"
    first.write_bytes(b"x")
    named = thumbnail.job_named(str(first), "job-1", "v2")
    assert os.path.basename(named) == "job-1_v2_thumbnail_youtube.jpg" and os.path.exists(named)
