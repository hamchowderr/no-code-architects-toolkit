"""A song with its cover art inside reads as a song, not as a video."""
import json
from types import SimpleNamespace

from services.v1.media import metadata


def probe(streams):
    return SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"format": {"duration": "132.88", "format_name": "mp3"}, "streams": streams}),
        stderr="",
    )


SONG = {"codec_type": "audio", "codec_name": "mp3", "channels": 2, "sample_rate": "44100"}
ART = {"codec_type": "video", "codec_name": "mjpeg", "width": 1280, "height": 720, "disposition": {"attached_pic": 1}}
PICTURE = {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080, "r_frame_rate": "25/1", "disposition": {"attached_pic": 0}}


def read(monkeypatch, streams):
    monkeypatch.setattr(metadata.subprocess, "run", lambda *a, **k: probe(streams))
    monkeypatch.setattr(metadata.requests, "head", lambda *a, **k: SimpleNamespace(headers={}))
    return metadata.get_media_metadata("https://files.example.com/song.mp3")


def test_cover_art_is_not_video(monkeypatch):
    found = read(monkeypatch, [SONG, ART])
    assert found["has_video"] is False
    assert found["has_audio"] is True
    assert found["has_cover_art"] is True
    assert "width" not in found and "video_codec" not in found


def test_a_video_with_its_own_cover_still_reads_as_video(monkeypatch):
    found = read(monkeypatch, [ART, PICTURE, SONG])
    assert found["has_video"] is True
    assert found["video_codec"] == "h264"
    assert (found["width"], found["height"]) == (1920, 1080)
    assert found["has_cover_art"] is True


def test_plain_song_has_no_cover_art_flag(monkeypatch):
    found = read(monkeypatch, [SONG])
    assert found["has_video"] is False
    assert "has_cover_art" not in found
