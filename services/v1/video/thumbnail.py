# Copyright (c) 2025 Stephen G. Pope
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.



import os
import shutil
import tempfile
import ffmpeg
from config import LOCAL_STORAGE_PATH
from services import nextcloud
from services.file_management import download_file

def extract_thumbnail(video_url, job_id, second=None):
    """
    Extract a thumbnail from a video at the specified timestamp.
    Uses ffmpeg direct streaming to avoid downloading the entire video file.

    Without a timestamp, the best frame of the whole video is used: the one the frame picker
    of /v1/video/thumbnail/frames scores highest (a clear, sharp, well-lit face, or the
    sharpest frame when nobody is on screen). Many recordings open on black or a waiting
    screen, so the first frame is rarely a good picture.

    Args:
        video_url (str): URL of the video to extract thumbnail from
        job_id (str): Unique identifier for the job
        second (float | None): Timestamp in seconds, or None to pick the best frame

    Returns:
        str: Path to the extracted thumbnail image
    """
    # Set output path for the thumbnail
    thumbnail_path = os.path.join(LOCAL_STORAGE_PATH, f"{job_id}_thumbnail.jpg")
    if second is None:
        return best_frame(video_url, thumbnail_path)

    try:
        # Nextcloud share links point at a web page; get the file's own address
        video_url, headers = nextcloud.prepare_stream(video_url)
        input_options = {'headers': ''.join(f'{k}: {v}\r\n' for k, v in headers.items())} if headers else {}

        # Extract thumbnail directly from URL using ffmpeg streaming
        # analyzeduration and probesize are set low to reduce initial buffering
        (
            ffmpeg
            .input(video_url, ss=second, analyzeduration='100K', probesize='100K', **input_options)
            .output(thumbnail_path, vframes=1, update=1)
            .overwrite_output()
            .run(capture_stdout=True, capture_stderr=True)
        )

        # Ensure the thumbnail file exists
        if not os.path.exists(thumbnail_path):
            raise FileNotFoundError(f"Thumbnail file {thumbnail_path} was not created")

        return thumbnail_path

    except Exception as e:
        print(f"Thumbnail extraction failed: {str(e)}")
        # Clean up partial thumbnail file on error
        if os.path.exists(thumbnail_path):
            os.remove(thumbnail_path)
        raise


def best_frame(video_url, thumbnail_path):
    """Saves the video's best frame as `thumbnail_path` and returns the path."""
    from services.v1.image.thumbnail.frames import pick_frames

    work_dir = tempfile.mkdtemp(dir=LOCAL_STORAGE_PATH)
    try:
        src = download_file(video_url, work_dir)
        picked = pick_frames(src, work_dir, count=1)["frames"]
        if not picked:
            raise FileNotFoundError("No frame could be read from this video")
        shutil.move(picked[0]["path"], thumbnail_path)
        return thumbnail_path
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
