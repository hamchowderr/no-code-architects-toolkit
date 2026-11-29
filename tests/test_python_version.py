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


def test_every_build_takes_the_newest_yt_dlp_and_builds_weekly():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "ARG YTDLP_REFRESH" in dockerfile
    assert 'pip install --no-cache-dir --upgrade "yt-dlp[default,curl-cffi]"' in dockerfile
    workflow = (ROOT / ".github" / "workflows" / "toolkit-image.yml").read_text()
    assert "schedule:" in workflow and "cron:" in workflow
    assert workflow.count("YTDLP_REFRESH=${{ github.run_id }}") == 2
