"""
Colour tables (LUTs) in /v1/ffmpeg/compose: a lut3d link is downloaded, checked to be a
.cube table and kept with that ending (services/v1/ffmpeg/lut.py), and FFmpeg grades
with it. Anything that is not a .cube table is refused in plain words.
"""

import os
import shutil
import subprocess

import pytest

from conftest import API_KEY
from services.v1.ffmpeg import ffmpeg_compose
from services.v1.ffmpeg.lut import LutError, check_cube, keep_cube


def cube(side=2, swap=False, header="TITLE \"Test\"\n"):
    """A table that leaves colours as they are, or swaps red and blue."""
    lines = [header + f"LUT_3D_SIZE {side}"]
    steps = [i / (side - 1) for i in range(side)]
    for b in steps:
        for g in steps:
            for r in steps:
                lines.append(f"{b:.6f} {g:.6f} {r:.6f}" if swap else f"{r:.6f} {g:.6f} {b:.6f}")
    return "\n".join(lines) + "\n"


def write(tmp_path, text, name="table"):
    path = tmp_path / name
    path.write_text(text) if isinstance(text, str) else path.write_bytes(text)
    return str(path)


def test_a_cube_table_is_kept_with_its_ending(tmp_path):
    path = write(tmp_path, cube(side=3))
    kept = keep_cube(path)
    assert kept.endswith(".cube") and os.path.exists(kept) and not os.path.exists(path)


def test_headers_and_comments_are_fine(tmp_path):
    text = "# from an editor\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n" + cube(side=2)
    check_cube(write(tmp_path, text))


@pytest.mark.parametrize(
    "text, words",
    [
        ("not a table at all", "not a .cube"),
        ("LUT_1D_SIZE 4\n0 0 0\n", "1D"),
        ("0 0 0\n1 1 1\n", "size"),
        ("LUT_3D_SIZE 2\n0 0 0\n", "missing"),
        ("LUT_3D_SIZE 200\n", "200 points"),
        (b"\xff\xfe\x00binary", "not a .cube"),
    ],
)
def test_other_files_are_refused_and_deleted(tmp_path, text, words):
    path = write(tmp_path, text)
    with pytest.raises(LutError, match=words):
        keep_cube(path)
    assert not os.path.exists(path)


def test_compose_downloads_the_table_and_ffmpeg_grades_with_it(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg")
    video = tmp_path / "red.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=0.2",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    table = write(tmp_path, cube(side=2, swap=True), "swap")
    asked = []

    def download(url, storage):
        asked.append(url)
        target = tmp_path / f"dl-{len(asked)}"
        shutil.copy(str(video) if url.endswith(".mp4") else table, target)
        return str(target)

    monkeypatch.setattr(ffmpeg_compose, "download_file", download)
    monkeypatch.setattr(ffmpeg_compose, "LOCAL_STORAGE_PATH", str(tmp_path))
    outputs, _ = ffmpeg_compose.process_ffmpeg_compose(
        {
            "inputs": [{"file_url": "https://files.example.com/red.mp4"}],
            "filters": [
                {"filter": "[0:v]lut3d='https://files.example.com/api/storage/abc',format=rgb24[v]"}
            ],
            "outputs": [
                {"options": [{"option": "-map", "argument": "[v]"},
                             {"option": "-frames:v", "argument": 1},
                             {"option": "-f", "argument": "image2"}]}
            ],
        },
        "job-lut",
    )
    assert asked == ["https://files.example.com/red.mp4", "https://files.example.com/api/storage/abc"]
    pixel = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", outputs[0], "-vf", "scale=1:1", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True,
    ).stdout
    red, _, blue = pixel[:3]
    # Red went through a table that swaps red and blue, so it came out blue.
    assert blue > 180 and red < 80
    # The table was a downloaded file, removed once the job finished.
    assert not any(name.endswith(".cube") for name in os.listdir(tmp_path))


def test_a_bad_table_is_a_plain_400(monkeypatch, tmp_path):
    import app as app_module

    monkeypatch.delenv("REDIS_URL", raising=False)
    bad = write(tmp_path, "hello")
    monkeypatch.setattr(
        ffmpeg_compose, "download_file",
        lambda url, storage: bad if "cube" in url else write(tmp_path, b"\x00", "v.mp4"),
    )
    application = app_module.create_app()
    application.testing = True
    res = application.test_client().post(
        "/v1/ffmpeg/compose",
        json={
            "inputs": [{"file_url": "https://files.example.com/a.mp4"}],
            "filters": [{"filter": "[0:v]lut3d='https://files.example.com/x.cube'[v]"}],
            "outputs": [{"options": [{"option": "-map", "argument": "[v]"}]}],
        },
        headers={"X-API-Key": API_KEY},
    )
    assert res.status_code == 400
    assert "LUT" in res.get_json()["message"]
