"""
/v1/image/carousel: slides drawn in Chromium, a PNG per slide and one PDF with a page per slide.

The markup and colours are checked as data. The drawing itself runs when a Chromium can be
found (the Docker image, CI and most dev machines); REQUIRE_HYPERFRAMES makes a missing one fail.
"""

import os
import zipfile
import re
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest
from PIL import Image

from services.v1.image import carousel as car

from conftest import API_KEY, ROOT

DATA = os.path.join(ROOT, "tests", "data")
try:
    import playwright  # noqa: F401
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False
CAN_DRAW = HAS_PLAYWRIGHT and car.find_browser() is not None
needs_browser = pytest.mark.skipif(
    not CAN_DRAW and not os.environ.get("REQUIRE_HYPERFRAMES"), reason="No Chromium to draw with"
)

SLIDES = [
    {"kind": "hook", "title": "Three things nobody tells you about editing"},
    {"kind": "point", "kicker": "One", "title": "Cut the first breath", "body": "People decide in a second whether to stay."},
    {"kind": "list", "title": "Before you post", "items": ["Captions on", "Hook in the first line", "One idea per slide"]},
    {"kind": "quote", "title": "Your content, social media ready.", "who": "Takewon"},
    {"kind": "number", "number": "7", "title": "slides is the sweet spot"},
    {"kind": "cta", "title": "Follow for more", "body": "New tips every week"},
]


def pdf_pages(path):
    """Page count and each page's size in points, read straight from the PDF."""
    raw = open(path, "rb").read()
    boxes = re.findall(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", raw)
    pages = len(re.findall(rb"/Type\s*/Page[^s]", raw))
    return pages, [(float(w), float(h)) for w, h in boxes]


# --- Markup and colours ----------------------------------------------------------------------

def test_words_on_a_slide_are_escaped():
    out = car.slide_html({"kind": "point", "title": "<script>x</script> & co"}, 1, 2, "headline", {}, {}, {})
    assert "<script>" not in out and "&lt;script&gt;" in out and "&amp; co" in out


def test_the_hook_shows_a_swipe_hint_and_later_slides_show_their_number():
    hook = car.slide_html({"kind": "hook", "title": "Hi"}, 1, 5, "headline", {}, {}, {})
    later = car.slide_html({"kind": "point", "title": "Hi"}, 3, 5, "headline", {}, {}, {})
    assert "Swipe" in hook and "1/5" not in hook
    assert "3/5" in later and "Swipe" not in later
    assert 'width:60.00%' in later  # the progress bar


def test_parts_can_be_switched_off():
    show = {"footer": False, "numbers": False, "progress": False, "swipe": False}
    out = car.slide_html({"kind": "hook", "title": "Hi"}, 1, 5, "headline", {"name": "Ana", "handle": "@ana"}, show, {})
    assert "Swipe" not in out and "progress" not in out and "@ana" not in out and "<footer" not in out


def test_footer_carries_the_name_handle_and_headshot():
    names = {"https://x.example/me.jpg": "img0.jpg"}
    brand = {"name": "Ana Ruiz", "handle": "@ana", "headshot": "https://x.example/me.jpg"}
    out = car.slide_html({"kind": "point", "title": "Hi"}, 2, 3, "minimal-dark", brand, {}, names)
    assert "Ana Ruiz" in out and "@ana" in out and 'src="img0.jpg"' in out and "avatar round" in out


def test_a_list_numbers_its_items_and_skips_empty_ones():
    out = car.slide_html({"kind": "list", "items": ["One", " ", "Two"]}, 1, 1, "notebook", {}, {}, {})
    assert out.count("<li>") == 2 and '<span class="n">2</span><span class="t">Two' in out


def test_the_call_to_action_shows_the_handle():
    out = car.slide_html({"kind": "cta", "title": "Follow"}, 4, 4, "headline", {"handle": "@ana"}, {}, {})
    assert 'class="cta-handle">@ana' in out


def test_headline_uses_the_brand_colour_and_readable_words():
    light = car.colors_for("headline", {"primary": "#FFE600"})
    dark = car.colors_for("headline", {"primary": "#1B1464"})
    assert light["bg"] == "#FFE600" and light["fg"] == "#111214"
    assert dark["bg"] == "#1B1464" and dark["fg"] == "#FFFFFF"


def test_an_accent_that_would_vanish_falls_back_to_the_words_colour():
    c = car.colors_for("minimal-dark", {"primary": "#121314"})
    assert c["accent"] == c["fg"]


def test_brand_fonts_are_used_and_unsafe_ones_ignored():
    assert car.fonts_for("magazine", {"heading_font": "Oswald", "body_font": "Nunito"}) == ("Oswald", "Nunito")
    assert car.fonts_for("magazine", {"heading_font": 'x"}</style><script>'}) == ("Playfair Display", "Roboto")


def test_every_layout_has_its_style():
    assert set(car.LAYOUTS) == set(car.LAYOUT_STYLES)


def test_plain_words_problems():
    with pytest.raises(car.CarouselError, match="at least one"):
        car.check({"slides": []})
    with pytest.raises(car.CarouselError, match="Slide 2 has no words"):
        car.check({"slides": [{"kind": "hook", "title": "A"}, {"kind": "point", "title": "  "}]})
    with pytest.raises(car.CarouselError, match="no items"):
        car.check({"slides": [{"kind": "list", "title": "A", "items": [""]}]})
    with pytest.raises(car.CarouselError, match="no number"):
        car.check({"slides": [{"kind": "number", "title": "A"}]})


def test_picture_urls_are_listed_once():
    req = {"slides": [{"kind": "point", "title": "A", "image": "https://x/a.png"}, {"kind": "point", "title": "B", "image": "https://x/a.png"}],
           "brand": {"logo": "https://x/l.png"}}
    assert car.picture_urls(req) == ["https://x/a.png", "https://x/l.png"]


# --- Drawing ---------------------------------------------------------------------------------

@needs_browser
@pytest.mark.parametrize("layout", car.LAYOUTS)
def test_each_layout_draws_a_png_per_slide_and_a_pdf_page_per_slide(tmp_path, layout):
    drawn = car.render({"slides": SLIDES, "layout": layout, "brand": {"primary": "#E4572E", "name": "Ana", "handle": "@ana"}}, str(tmp_path), {})
    assert len(drawn["pngs"]) == len(SLIDES)
    for path in drawn["pngs"]:
        with Image.open(path) as im:
            assert im.size == (1080, 1350)
    pages, boxes = pdf_pages(drawn["pdf"])
    assert pages == len(SLIDES)
    # 1080 by 1350 CSS pixels is 810 by 1012.5 points.
    assert all(abs(w - 810) < 1 and abs(h - 1012.5) < 1 for w, h in boxes)


@needs_browser
def test_the_headline_slide_is_painted_in_the_brand_colour(tmp_path):
    drawn = car.render({"slides": SLIDES[:2], "layout": "headline", "brand": {"primary": "#E4572E"}, "formats": ["png"]}, str(tmp_path), {})
    assert drawn["pdf"] is None
    corner = np.asarray(Image.open(drawn["pngs"][0]).convert("RGB"))[20, 20]
    assert np.abs(corner.astype(int) - [0xE4, 0x57, 0x2E]).max() < 4


@needs_browser
def test_square_slides(tmp_path):
    drawn = car.render({"slides": SLIDES[:1], "size": "1:1", "formats": ["png"]}, str(tmp_path), {})
    with Image.open(drawn["pngs"][0]) as im:
        assert im.size == (1080, 1080)


@needs_browser
def test_long_words_are_made_smaller_to_fit(tmp_path):
    long = {"kind": "point", "title": ("A heading that goes on " * 9)[:200], "body": ("Plenty of words here " * 25)[:500]}
    drawn = car.render({"slides": [long], "formats": ["png"]}, str(tmp_path), {})
    assert drawn["scales"][0]["scale"] < 1 and drawn["scales"][0]["fits"]


@needs_browser
def test_a_slide_that_cannot_fit_is_refused_with_its_number(tmp_path):
    pic = tmp_path / "p.png"
    Image.new("RGB", (400, 300), (0, 0, 0)).save(pic)
    # As much as a request may hold: a long heading, six long items and a picture.
    huge = {"kind": "list", "title": ("Long heading " * 20)[:200], "items": [("item words " * 15)[:120]] * 6, "image": "https://x.example/p.png"}
    with pytest.raises(car.CarouselError, match="Slide 2 has too many words"):
        car.render({"slides": [SLIDES[0], huge], "formats": ["png"]}, str(tmp_path / "w"), {"https://x.example/p.png": str(pic)})


@needs_browser
def test_a_picture_is_drawn_on_the_slide(tmp_path):
    pic = tmp_path / "red.png"
    Image.new("RGB", (400, 300), (255, 0, 0)).save(pic)
    slide = {"kind": "point", "title": "Look", "image": "https://x.example/red.png"}
    drawn = car.render({"slides": [slide], "layout": "full-bleed", "formats": ["png"]}, str(tmp_path / "w"), {"https://x.example/red.png": str(pic)})
    top = np.asarray(Image.open(drawn["pngs"][0]).convert("RGB"))[60, 540].astype(int)
    assert top[0] > 150 and top[1] < 60 and top[2] < 60  # red, under a light shade


# --- The request -----------------------------------------------------------------------------

@pytest.fixture
def file_server(tmp_path):
    Image.new("RGB", (200, 200), (0, 128, 255)).save(tmp_path / "face.png")
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    handler.log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as app_module
    from routes.v1.image import carousel as route

    uploads = []
    kept_dir = tmp_path / "uploads"
    kept_dir.mkdir()

    def fake_upload(path):
        kept = kept_dir / os.path.basename(path)
        shutil.copy(path, kept)
        uploads.append(str(kept))
        return f"https://files.example.com/{os.path.basename(path)}"

    monkeypatch.setattr(route, "upload_file", fake_upload)
    monkeypatch.delenv("REDIS_URL", raising=False)
    application = app_module.create_app()
    application.testing = True
    c = application.test_client()
    c.uploads = uploads
    return c


@needs_browser
def test_request_draws_and_uploads_slides_and_the_pdf(client, file_server):
    res = client.post(
        "/v1/image/carousel",
        json={"slides": SLIDES[:3], "layout": "frame-above", "id": "c-1",
              "brand": {"headshot": f"{file_server}/face.png", "name": "Ana", "handle": "@ana"}},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["id"] == "c-1"
    out = body["response"]
    assert len(out["slides"]) == 3 and out["pdf_url"].endswith("_carousel.pdf")
    assert out["count"] == 3 and (out["width"], out["height"]) == (1080, 1350)
    assert all(name.endswith(f"_slide-0{n}.png") for n, name in enumerate(out["slides"], 1))
    # Named after the job, never after a picture it downloaded, so jobs never share names.
    job = body["job_id"]
    assert all(os.path.basename(name).startswith(f"{job}_") for name in out["slides"] + [out["pdf_url"]])
    assert out["zip_url"] is None
    assert len(client.uploads) == 4


@needs_browser
def test_request_can_add_a_zip_of_the_slides(client):
    res = client.post(
        "/v1/image/carousel",
        json={"slides": SLIDES[:2], "formats": ["png", "pdf", "zip"]},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    out = res.get_json()["response"]
    assert out["zip_url"].endswith("_slides.zip")
    kept = next(path for path in client.uploads if path.endswith("_slides.zip"))
    with zipfile.ZipFile(kept) as z:
        assert z.namelist() == ["slide-01.png", "slide-02.png"]
        assert Image.open(z.open("slide-02.png")).size == (1080, 1350)


def test_request_checks_its_fields(client):
    headers = {"X-API-Key": API_KEY}
    assert client.post("/v1/image/carousel", json={"slides": SLIDES}).status_code == 401
    for payload in [
        {},
        {"slides": []},
        {"slides": [{"kind": "poster", "title": "A"}]},
        {"slides": SLIDES, "layout": "comic"},
        {"slides": SLIDES, "size": "16:9"},
        {"slides": SLIDES, "brand": {"primary": "red"}},
        {"slides": SLIDES, "formats": ["gif"]},
        {"slides": [{"kind": "hook", "title": "A"}] * 21},
    ]:
        assert client.post("/v1/image/carousel", json=payload, headers=headers).status_code == 400, payload


def test_request_with_an_empty_slide_says_which(client):
    res = client.post("/v1/image/carousel", json={"slides": [{"kind": "hook", "title": "A"}, {"kind": "point"}]},
                      headers={"X-API-Key": API_KEY})
    assert res.status_code == 400 and "Slide 2 has no words" in str(res.get_json())


def test_catalog_lists_layouts_kinds_and_sizes(client):
    assert client.get("/v1/image/carousel/catalog").status_code == 401
    res = client.get("/v1/image/carousel/catalog", headers={"X-API-Key": API_KEY})
    body = res.get_json()
    assert body["layouts"] == list(car.LAYOUTS) and body["kinds"] == list(car.KINDS)
    assert body["sizes"]["4:5"] == {"width": 1080, "height": 1350} and body["max_slides"] == 20
