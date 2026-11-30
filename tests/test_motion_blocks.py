"""
/v1/video/motion blocks: a motion piece sent as its own HTML and fill-in fields.

The checks, the filling-in and the sheet are tested as data. The full render (HyperFrames
draws the block in Chromium) runs when the `hyperframes` command is installed, as it is in
the Docker image and in CI.
"""

import os
import shutil
import subprocess

import numpy as np
import pytest

from services.v1.video import motion as mo
from services.v1.video.motion import blocks
from services.v1.video.motion.pieces import sheet_html

from conftest import API_KEY, ROOT

CLIP = os.path.join(ROOT, "tests", "data", "reframe_cut.mp4")  # 640x360, 8 s, with sound
HAS_HYPERFRAMES = shutil.which(mo.HYPERFRAMES) is not None

TAG = {
    "name": "Tag",
    "seconds": 2.5,
    "sound": "pop",
    "html": (
        "<style>.tag{position:absolute;left:10%;top:10%;width:30%;height:30%;background:{{color}};"
        "animation:in .3s ease-out both}@keyframes in{from{opacity:0}to{opacity:1}}</style>"
        "<div class='tag'><span>{{title}}</span>{{#points}}<i data-n='{{i}}'>{{item}}</i>{{/points}}</div>"
    ),
    "fields": [
        {"name": "title", "kind": "text"},
        {"name": "color", "kind": "color", "default": "#ff2a6d"},
        {"name": "points", "kind": "items", "optional": True},
    ],
}


def block(html, fields=()):
    return {"html": html, "fields": list(fields)}


# --- Checks ----------------------------------------------------------------------------------

@pytest.mark.parametrize("html", [
    "<script>alert(1)</script>",
    "<div onclick='x()'>hi</div>",
    "<iframe></iframe>",
    "<img src='https://evil.example/a.png'>",
    "<img src='//evil.example/a.png'>",
    "<style>.a{background:url(https://evil.example/a.png)}</style><div class='a'></div>",
    "<style>@import 'https://evil.example/a.css';</style><div></div>",
    "<div style='background:url(http://evil.example/a.png)'></div>",
    "<a href='javascript:alert(1)'>x</a>",
    "<svg><use href='https://evil.example/s.svg#a'/></svg>",
    "<img srcset='a.png 1x'>",
    "<link rel='stylesheet' href='a.css'>",
    "<video></video>",
    "<div><span></div></span>",
    "<div>never closed",
    "<!doctype html><div></div>",
    "<div><style>.a{}</style></div>",
])
def test_blocks_that_run_code_fetch_or_break_the_sheet_are_refused(html):
    with pytest.raises(blocks.BlockError):
        blocks.check(block(html))


def test_inline_svg_data_pictures_and_picture_fields_are_allowed():
    fields = blocks.check(block(
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><defs><linearGradient id='g'><stop/></linearGradient></defs>"
        "<rect fill='url(#g)' width='10' height='10'/><use href='#g'/></svg>"
        "<img src='data:image/png;base64,AAAA'><img src='{{photo}}'>"
        "<style>.a{background:url({{photo}}) center/cover;font-family:{{face}}}</style><div class='a'></div>",
        [{"name": "photo", "kind": "image"}, {"name": "face", "kind": "font"}],
    ))
    assert set(fields) == {"photo", "face"}


def test_words_cannot_go_in_the_css_and_every_placeholder_needs_a_field():
    with pytest.raises(blocks.BlockError, match="Only colour"):
        blocks.check(block("<style>.a:after{content:'{{title}}'}</style><div class='a'></div>", [{"name": "title"}]))
    with pytest.raises(blocks.BlockError, match="no field called subtitle"):
        blocks.check(block("<div>{{subtitle}}</div>"))
    with pytest.raises(blocks.BlockError, match="picture field"):
        blocks.check(block("<img src='{{title}}'>", [{"name": "title"}]))


def test_field_names_and_kinds_are_checked():
    with pytest.raises(blocks.BlockError):
        blocks.check(block("<div></div>", [{"name": "Title"}]))
    with pytest.raises(blocks.BlockError):
        blocks.check(block("<div></div>", [{"name": "item"}]))
    with pytest.raises(blocks.BlockError):
        blocks.check(block("<div></div>", [{"name": "a", "kind": "video"}]))


# --- Values ----------------------------------------------------------------------------------

def test_values_take_defaults_and_refuse_missing_or_wrong_ones():
    assert blocks.values(TAG, {"title": "Hi"}) == {"title": "Hi", "color": "#ff2a6d", "points": []}
    with pytest.raises(blocks.BlockError, match="needs its title"):
        blocks.values(TAG, {})
    with pytest.raises(blocks.BlockError, match="colour"):
        blocks.values(TAG, {"title": "Hi", "color": "red; background:url(x)"})
    with pytest.raises(blocks.BlockError, match="list of words"):
        blocks.values(TAG, {"title": "Hi", "points": "one"})
    with pytest.raises(blocks.BlockError, match="no field called size"):
        blocks.values(TAG, {"title": "Hi", "size": 3})
    photo = block("<img src='{{photo}}'>", [{"name": "photo", "kind": "image"}])
    with pytest.raises(blocks.BlockError, match="picture's link"):
        blocks.values(photo, {"photo": "/etc/passwd"})


# --- Filling in and the sheet ----------------------------------------------------------------

def test_a_block_is_filled_in_escaped_and_its_css_kept_to_itself():
    vals = blocks.values(TAG, {"title": "<b>Hi</b> & 'bye'", "points": ["one", "<two>"]})
    markup, css, key = blocks.render(TAG, vals)
    assert "&lt;b&gt;Hi&lt;/b&gt; &amp; &#x27;bye&#x27;" in markup and "<b>Hi</b>" not in markup
    assert "<i data-n='0'>one</i><i data-n='1'>&lt;two&gt;</i>" in markup
    assert f"@keyframes {key}-in" in css and f"animation:{key}-in .3s" in css
    assert css.index("@keyframes") < css.index("@scope") and f"@scope (.{key})" in css
    assert "<style>" not in markup


def test_plan_gives_a_block_its_own_length_and_sound():
    pieces, cues = mo.plan([{"type": "block", "start": 1, "block": TAG, "fields": {"title": "Hi"}}], [], 8.0)
    assert pieces[0]["duration"] == 2.5 and pieces[0]["_values"]["title"] == "Hi"
    assert [c["sound"] for c in cues] == ["pop"]
    plain = dict(TAG, seconds=None, sound=None)
    pieces, cues = mo.plan([{"type": "block", "start": 7, "block": plain, "fields": {"title": "Hi"}}], [], 8.0)
    assert pieces[0]["duration"] == 1.0 and cues == []  # kept inside the video
    with pytest.raises(mo.MotionError, match="needs its title"):
        mo.plan([{"type": "block", "start": 1, "block": TAG}], [], 8.0)
    with pytest.raises(mo.MotionError, match="cannot use <script>"):
        mo.plan([{"type": "block", "start": 1, "block": block("<script></script>")}], [], 8.0)


def test_the_sheet_writes_a_blocks_css_once_for_every_copy():
    pieces, _ = mo.plan([
        {"type": "block", "start": 1, "block": TAG, "fields": {"title": "One"}},
        {"type": "block", "start": 4, "block": TAG, "fields": {"title": "Two"}},
        {"type": "title", "start": 6, "duration": 1.0, "title": "Built in"},
    ], [], 8.0)
    page = sheet_html(pieces, 640, 360, {}, 6.0)
    assert page.count("@scope") == 1 and page.count("class=\"clip p p-block b") == 2
    assert "One" in page and "Two" in page and "Built in" in page
    assert 'data-start="2.500" data-duration="2.500"' in page


# --- The request -----------------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    import app as app_module

    monkeypatch.delenv("REDIS_URL", raising=False)
    application = app_module.create_app()
    application.testing = True
    return application.test_client()


def test_request_refuses_a_bad_block_and_the_catalog_lists_blocks(client):
    headers = {"X-API-Key": API_KEY}
    base = {"video_url": "https://x.example/a.mp4"}
    for piece in (
        {"type": "block", "start": 1, "block": {"html": "<div></div>", "css": "x"}},
        {"type": "block", "start": 1, "block": {"fields": []}},
        {"type": "block", "start": 1, "block": {"html": "<div></div>"}, "fields": {"a": {"b": 1}}},
    ):
        assert client.post("/v1/video/motion", json=dict(base, pieces=[piece]), headers=headers).status_code == 400, piece
    catalog = client.get("/v1/video/motion/catalog", headers=headers).get_json()
    assert "image" in catalog["blocks"]["field_kinds"] and catalog["blocks"]["max_html"] == blocks.MAX_HTML


# --- The full render -------------------------------------------------------------------------

def frame(path, at, size=(64, 36)):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{at}", "-i", path, "-frames:v", "1", "-vf", f"scale={size[0]}:{size[1]}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(size[1], size[0], 3).astype(np.int16)


@pytest.mark.skipif(not HAS_HYPERFRAMES and not os.environ.get("REQUIRE_HYPERFRAMES"), reason="HyperFrames is not installed")
def test_a_block_and_its_picture_are_drawn_over_the_video_while_it_shows(tmp_path):
    picture = str(tmp_path / "picture.png")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x2060ff:s=64x64", "-frames:v", "1", picture], check=True)
    framed = {
        "html": "<style>.pic{position:absolute;right:10%;top:10%;width:25%;height:40%;background:url({{photo}}) center/cover}</style>"
                "<div class='pic'></div>",
        "fields": [{"name": "photo", "kind": "image"}],
    }
    request = {"pieces": [
        {"type": "block", "start": 1.0, "duration": 2.0, "block": TAG, "fields": {"title": "Hi", "color": "#ff2a6d"}},
        {"type": "block", "start": 5.0, "duration": 2.0, "block": framed, "fields": {"photo": "https://files.example/p.png"}, "sound": None},
    ]}
    out = str(tmp_path / "out.mp4")
    result = mo.render_motion(CLIP, out, str(tmp_path), request, fetch_image=lambda url, work_dir: picture)
    assert result["pieces"] == 2
    # Nothing before the first block; then the pink box top left, then the blue picture top right.
    assert np.abs(frame(out, 0.5) - frame(CLIP, 0.5)).mean() < 4
    box = frame(out, 2.0)[6:12, 9:22].reshape(-1, 3).mean(axis=0)
    assert box[0] > 200 and box[1] < 90, box  # #ff2a6d
    pic = frame(out, 6.0)[6:16, 42:54].reshape(-1, 3).mean(axis=0)
    assert pic[2] > 200 and pic[0] < 80, pic  # #2060ff
