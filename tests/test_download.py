"""
/v1/BETA/media/download: a video brought in from a link with yt-dlp. A local server stands in
for the site, so the real download path runs without the internet.
"""

import os
import shutil
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import API_KEY

DATA = os.path.join(os.path.dirname(__file__), "data")


@pytest.fixture
def site(tmp_path):
    shutil.copy(os.path.join(DATA, "reframe_speaker.mp4"), tmp_path / "talk.mp4")
    (tmp_path / "photos.html").write_text("<html><body><img src='a.jpg'></body></html>")
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    handler.log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def uploaded(monkeypatch):
    """The files the route would put in the bucket, kept here instead."""
    from routes.v1.media import download as route

    kept = []

    def keep(path, key=None):
        kept.append(os.path.getsize(path))
        return f"https://bucket.example/{key or os.path.basename(path)}"

    monkeypatch.setattr(route, "upload_file", keep)
    return kept


@pytest.fixture
def client(monkeypatch):
    import app as app_module

    monkeypatch.delenv("REDIS_URL", raising=False)
    application = app_module.create_app()
    application.testing = True
    return application.test_client()


def test_a_video_link_is_downloaded_and_put_in_the_bucket(client, site, uploaded):
    res = client.post(
        "/v1/BETA/media/download",
        json={"media_url": f"{site}/talk.mp4"},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    media = res.get_json()["response"]["media"]
    assert media["media_url"] == "https://bucket.example/talk.mp4"
    assert uploaded == [os.path.getsize(os.path.join(DATA, "reframe_speaker.mp4"))]


def test_a_video_can_be_put_under_a_key_of_its_own(client, site, uploaded):
    res = client.post(
        "/v1/BETA/media/download",
        json={"media_url": f"{site}/talk.mp4", "filename": "team-a/uploads/1/talk.mkv"},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    # The key keeps the ending of the file that was actually written.
    assert res.get_json()["response"]["media"]["media_url"] == "https://bucket.example/team-a/uploads/1/talk.mp4"


def test_a_cookie_text_is_handed_to_yt_dlp_as_a_file(client, site, uploaded, monkeypatch):
    from routes.v1.media import download as route

    seen = {}
    real = route.yt_dlp.YoutubeDL

    def watching(opts):
        seen["cookies"] = open(opts["cookiefile"]).read()
        seen["js"] = opts.get("js_runtimes")
        return real(opts)

    monkeypatch.setattr(route.yt_dlp, "YoutubeDL", watching)
    cookies = "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n"
    res = client.post(
        "/v1/BETA/media/download",
        json={"media_url": f"{site}/talk.mp4", "cookie": cookies},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    assert seen["cookies"] == cookies
    if shutil.which("node"):
        assert list(seen["js"]) == ["node"]


def test_a_link_with_nothing_to_download_says_so(client, site, uploaded):
    res = client.post(
        "/v1/BETA/media/download",
        json={"media_url": f"{site}/photos.html"},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code in (400, 500)
    assert uploaded == []


def test_a_post_of_photos_is_said_plainly_not_a_missing_file(tmp_path):
    from routes.v1.media.download import NothingToDownload, downloaded_file

    # What an Instagram post of photos looks like: yt-dlp plans "Post by x.NA" and writes nothing.
    with pytest.raises(NothingToDownload, match="no video or sound"):
        downloaded_file(str(tmp_path / "Post by instagram.NA"), str(tmp_path))
    # A format change that altered the ending still finds the file that was written.
    (tmp_path / "Clip.mkv").write_bytes(b"x" * 10)
    assert downloaded_file(str(tmp_path / "Clip.webm"), str(tmp_path)) == str(tmp_path / "Clip.mkv")


def test_options_default_to_one_mp4_with_retries_and_id_names(tmp_path):
    from routes.v1.media.download import download_options_for

    opts = download_options_for({"media_url": "https://example.com/v"}, str(tmp_path))
    assert opts["format"] == "bv*+ba/b"
    assert opts["merge_output_format"] == "mp4"
    assert opts["outtmpl"].endswith("%(id)s.%(ext)s")
    assert opts["retries"] == 3 and opts["socket_timeout"] == 30
    # Warnings reach the toolkit's log instead of being hidden.
    assert "no_warnings" not in opts and opts["logger"] is not None
    assert "download" not in opts  # not a yt-dlp option


def test_the_format_asked_for_wins(tmp_path):
    from routes.v1.media.download import download_options_for

    best_mp4 = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
    opts = download_options_for({"format": {"quality": best_mp4}}, str(tmp_path))
    assert opts["format"] == best_mp4


def test_audio_only_uses_yt_dlps_extract_audio_step(tmp_path):
    from routes.v1.media.download import download_options_for

    opts = download_options_for(
        {"audio": {"extract": True, "format": "mp3", "quality": 192}}, str(tmp_path)
    )
    assert opts["format"] == "bestaudio/best"
    assert "merge_output_format" not in opts
    assert opts["postprocessors"] == [
        {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
    ]


def test_thumbnails_ask_for_thumbnails_not_subtitles(tmp_path):
    from routes.v1.media.download import download_options_for

    opts = download_options_for(
        {"thumbnails": {"download": True, "convert": True, "formats": ["png"]}}, str(tmp_path)
    )
    assert opts["writethumbnail"] is True
    assert "writesubtitles" not in opts and "subtitleslangs" not in opts
    assert {"key": "FFmpegThumbnailsConvertor", "format": "png"} in opts["postprocessors"]


def test_subtitles_and_limits_use_yt_dlps_names(tmp_path):
    from routes.v1.media.download import download_options_for

    opts = download_options_for(
        {
            "subtitles": {"download": True, "languages": ["en"], "format": "srt"},
            "download": {"rate_limit": "1M", "max_filesize": 1000, "retries": 5},
        },
        str(tmp_path),
    )
    assert opts["writesubtitles"] is True and opts["subtitleslangs"] == ["en"]
    assert opts["subtitlesformat"] == "srt"
    assert opts["ratelimit"] == "1M" and opts["max_filesize"] == 1000 and opts["retries"] == 5


def test_options_yt_dlp_does_not_know_are_never_set(tmp_path):
    import yt_dlp
    from routes.v1.media.download import download_options_for

    opts = download_options_for(
        {
            "audio": {"extract": True},
            "thumbnails": {"download": True, "convert": True, "embed_in_audio": True},
            "subtitles": {"download": True},
        },
        str(tmp_path),
    )
    # yt-dlp accepts the options and builds its steps without complaint.
    with yt_dlp.YoutubeDL(opts) as ydl:
        assert ydl.params["writethumbnail"] is True
