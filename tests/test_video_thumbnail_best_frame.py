"""
/v1/video/thumbnail without `second`: the best frame of the whole video, not its first.

Many recordings open on black or a waiting screen. The test clip is given two seconds of
black at the start, and the thumbnail must be a real frame of the people in it.
"""

import os
import shutil
import subprocess

import numpy as np
import pytest

from services.v1.video import thumbnail as video_thumbnail

from conftest import ROOT

CLIP = os.path.join(ROOT, "tests", "data", "reframe_cut.mp4")  # 640x360, 8 s, two people


def brightness(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vf", "scale=64:36", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    return float(np.frombuffer(raw, np.uint8).mean())


@pytest.fixture()
def opens_on_black(tmp_path):
    """The test clip with two seconds of black before it."""
    path = str(tmp_path / "opens_on_black.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=25:d=2", "-i", CLIP,
         "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-pix_fmt", "yuv420p", path],
        check=True,
    )
    return path


@pytest.fixture()
def local_download(monkeypatch):
    """download_file copies a local path, so no server is needed."""
    def fake(url, storage_path="/tmp/"):
        os.makedirs(storage_path, exist_ok=True)
        dest = os.path.join(storage_path, "source.mp4")
        shutil.copy(url, dest)
        return dest

    monkeypatch.setattr(video_thumbnail, "download_file", fake)


def test_without_a_time_the_best_frame_is_used_not_the_black_opening(opens_on_black, local_download, tmp_path, monkeypatch):
    monkeypatch.setattr(video_thumbnail, "LOCAL_STORAGE_PATH", str(tmp_path))
    path = video_thumbnail.extract_thumbnail(opens_on_black, "job-best")
    assert os.path.exists(path) and path.endswith("job-best_thumbnail.jpg")
    assert brightness(path) > 40  # a frame of the people, not the black opening
    leftovers = sorted(set(os.listdir(tmp_path)) - {"job-best_thumbnail.jpg", "opens_on_black.mp4"})
    assert leftovers == []  # the downloaded video and other frames are cleaned up


def test_a_given_time_is_still_used(opens_on_black, tmp_path, monkeypatch):
    monkeypatch.setattr(video_thumbnail, "LOCAL_STORAGE_PATH", str(tmp_path))
    path = video_thumbnail.extract_thumbnail(opens_on_black, "job-at", second=0.5)
    assert brightness(path) < 5  # half a second in is still the black opening
