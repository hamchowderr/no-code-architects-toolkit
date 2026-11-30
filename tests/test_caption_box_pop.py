"""
Captions on a box and captions that pop in: `box` puts each line on a solid box in
`box_color` (ASS BorderStyle 3, the box drawn in the outline colour, `box_padding` wide),
and `pop` makes a caption grow in. Both are off unless asked for.
"""

import pytest

from conftest import API_KEY

from services import ass_toolkit

WORDS = {
    "segments": [
        {
            "start": 0.0,
            "end": 1.6,
            "text": " Hello there.",
            "words": [
                {"word": " Hello", "start": 0.0, "end": 0.5},
                {"word": " there.", "start": 0.6, "end": 1.6},
            ],
        }
    ]
}
SIZE = (1080, 1920)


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


@pytest.fixture(autouse=True)
def fonts(monkeypatch):
    monkeypatch.setattr(ass_toolkit, "get_available_fonts", lambda: ["Arial", "Libre Baskerville"])


def style_fields(ass):
    line = next(l for l in ass.splitlines() if l.startswith("Style: Default,"))
    return line[len("Style: "):].split(",")


def dialogues(ass):
    return [l for l in ass.splitlines() if l.startswith("Dialogue:")]


def test_without_a_box_captions_keep_an_outline():
    ass = ass_toolkit.srt_to_ass(WORDS, "classic", {}, {}, SIZE)
    fields = style_fields(ass)
    assert fields[15] == "1"  # BorderStyle: outline and shadow


def test_a_box_sits_behind_each_line_in_its_colour():
    settings = {"box": True, "box_color": "#1F3A2E", "box_padding": 12, "font_family": "Libre Baskerville"}
    ass = ass_toolkit.srt_to_ass(WORDS, "highlight", settings, {}, SIZE)
    fields = style_fields(ass)
    green = ass_toolkit.rgb_to_ass_color("#1F3A2E")
    assert fields[1] == "Libre Baskerville"
    assert fields[15] == "3"  # BorderStyle: opaque box
    assert fields[16] == "12"  # how far the box reaches around the words
    assert fields[5] == green  # the box is drawn in the outline colour
    assert fields[6] == green
    assert fields[17] == "0"  # no shadow under the box


def test_a_box_without_padding_gets_a_fifth_of_the_font_size():
    ass = ass_toolkit.srt_to_ass(WORDS, "classic", {"box": True, "font_size": 80}, {}, SIZE)
    assert style_fields(ass)[16] == "16"


@pytest.mark.parametrize("style", ["classic", "karaoke", "word_by_word"])
def test_pop_makes_each_caption_grow_in(style):
    ass = ass_toolkit.srt_to_ass(WORDS, style, {"pop": True}, {}, SIZE)
    lines = dialogues(ass)
    assert lines
    assert all("\\fscx70\\fscy70\\t(0,90,\\fscx100\\fscy100)" in l for l in lines)


@pytest.mark.parametrize("style", ["classic", "karaoke", "word_by_word", "highlight"])
def test_without_pop_nothing_grows(style):
    ass = ass_toolkit.srt_to_ass(WORDS, style, {}, {}, SIZE)
    assert not any("\\t(" in l for l in dialogues(ass))


def test_the_caption_route_takes_box_and_pop(client, monkeypatch):
    seen = {}

    def fake(video_url, captions, settings, *rest, **kw):
        seen.update(settings)
        return {"error": "stop here"}

    import routes.v1.video.caption_video as route

    monkeypatch.setattr(route, "generate_ass_captions_v1", fake)
    response = client.post(
        "/v1/video/caption",
        json={
            "video_url": "https://example.com/v.mp4",
            "settings": {"box": True, "box_color": "#1F3A2E", "box_padding": 10, "pop": True},
        },
        headers={"X-API-Key": API_KEY},
    )
    assert "Invalid payload" not in response.get_data(as_text=True)
    assert seen == {"box": True, "box_color": "#1F3A2E", "box_padding": 10, "pop": True}


def test_the_caption_route_refuses_a_box_padding_out_of_range(client):
    response = client.post(
        "/v1/video/caption",
        json={"video_url": "https://example.com/v.mp4", "settings": {"box_padding": 900}},
        headers={"X-API-Key": API_KEY},
    )
    assert response.status_code == 400


def test_the_box_is_really_drawn_by_ffmpeg(tmp_path):
    """Burned in by FFmpeg, the box's colour fills the frame around the words."""
    import os
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    settings = {"box": True, "box_color": "#1F3A2E", "box_padding": 20, "position": "middle_center", "font_size": 60}
    ass = ass_toolkit.srt_to_ass(WORDS, "classic", settings, {}, (320, 240))
    (tmp_path / "c.ass").write_text(ass, encoding="utf-8")
    fonts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
    out = tmp_path / "f.rgb"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=320x240:d=1", "-ss", "0.5",
         "-vf", f"ass={tmp_path / 'c.ass'}:fontsdir={fonts}", "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", str(out)],
        check=True,
    )
    data = out.read_bytes()
    pixels = [tuple(data[i:i + 3]) for i in range(0, len(data), 3)]
    green = sum(1 for r, g, b in pixels if abs(r - 0x1F) < 12 and abs(g - 0x3A) < 12 and abs(b - 0x2E) < 12)
    assert green > 2000  # a real box, not only the letters' edges
