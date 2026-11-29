"""The image's Python must be new enough for the current yt-dlp.

On an older Python, pip silently installs the last yt-dlp that still supports it, and
YouTube soon stops answering that one ("No video formats found").
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_image_python_is_new_enough_for_yt_dlp():
    dockerfile = (ROOT / "Dockerfile").read_text()
    found = re.search(r"^FROM python:(\d+)\.(\d+)", dockerfile, re.M)
    assert found, "the Dockerfile should start from a python image"
    assert (int(found.group(1)), int(found.group(2))) >= (3, 11)
