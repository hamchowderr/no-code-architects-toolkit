"""
Words to spell right (`words`): names and jargon a recording uses, such as "Claude Code" or
"Remotion". They reach faster-whisper as hotwords on transcripts and on captions made from
a fresh transcription; leaving them out changes nothing.
"""

import pytest

from conftest import API_KEY

from services import whisper_engine
from test_whisper_engine import fake_model  # noqa: F401  (the fixture)


def options_of_first_call():
    model = next(iter(whisper_engine._models.values()))
    return model.calls[0][1]


def test_hotwords_from_words():
    assert whisper_engine.hotwords_from(["Claude Code", " Remotion ", "", "claude  code", "AI SDK"]) == "Claude Code, Remotion, AI SDK"
    assert whisper_engine.hotwords_from([]) is None
    assert whisper_engine.hotwords_from(None) is None
    assert whisper_engine.hotwords_from(["  "]) is None


def test_words_reach_the_model_as_hotwords(fake_model):  # noqa: F811
    whisper_engine.transcribe("a.mp3", words=["Claude Code", "Remotion"])
    assert options_of_first_call()["hotwords"] == "Claude Code, Remotion"


def test_no_words_no_hotwords(fake_model):  # noqa: F811
    whisper_engine.transcribe("a.mp3", words=[])
    assert "hotwords" not in options_of_first_call()


def test_caption_transcription_passes_words(fake_model):  # noqa: F811
    from services import ass_toolkit

    ass_toolkit.generate_transcription("a.mp4", language="auto", words=["Remotion"])
    assert options_of_first_call()["hotwords"] == "Remotion"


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


def test_transcribe_route_hands_words_on(client, monkeypatch):
    from routes.v1.media import media_transcribe as route

    seen = {}

    def process(*args):
        seen["words"] = args[-1]
        return "text", None, None

    monkeypatch.setattr(route, "process_transcribe_media", process)
    res = client.post(
        "/v1/media/transcribe",
        json={"media_url": "https://x/a.mp3", "words": ["Claude Code"]},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 200, res.get_json()
    assert seen["words"] == ["Claude Code"]


@pytest.mark.parametrize(
    "words",
    [
        ["x" * (whisper_engine.MAX_WORD_LENGTH + 1)],
        ["w"] * (whisper_engine.MAX_WORDS + 1),
        [""],
        "Claude Code",
    ],
)
def test_transcribe_route_refuses_a_bad_list(client, words):
    res = client.post(
        "/v1/media/transcribe",
        json={"media_url": "https://x/a.mp3", "words": words},
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 400


def test_caption_route_hands_words_on(client, monkeypatch):
    from routes.v1.video import caption_video as route

    seen = {}

    def caption(*args, **kwargs):
        seen["words"] = kwargs.get("words")
        return {"error": "stop here"}

    monkeypatch.setattr(route, "generate_ass_captions_v1", caption)
    client.post(
        "/v1/video/caption",
        json={"video_url": "https://x/v.mp4", "words": ["Remotion"]},
        headers={"X-API-Key": API_KEY},
    )
    assert seen["words"] == ["Remotion"]


def test_generate_ass_route_hands_words_on(client, monkeypatch):
    from routes.v1.media import generate_ass as route

    seen = {}

    def caption(*args, **kwargs):
        seen["words"] = kwargs.get("words")
        return {"error": "stop here"}

    monkeypatch.setattr(route, "generate_ass_captions_v1", caption)
    client.post(
        "/v1/media/generate/ass",
        json={"media_url": "https://x/v.mp4", "words": ["Remotion"]},
        headers={"X-API-Key": API_KEY},
    )
    assert seen["words"] == ["Remotion"]
