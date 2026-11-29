# Copyright (c) 2026 Otaku Solutions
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

"""/v1/video/thumbnail/frames picks the frames of a video that make good thumbnails."""

import logging
import os
import shutil

from flask import Blueprint

from app_utils import queue_task_wrapper, validate_payload
from config import LOCAL_STORAGE_PATH
from services.authentication import authenticate
from services.cloud_storage import upload_file
from services.file_management import download_file
from services.v1.image.thumbnail import frames as service
from services.v1.image.thumbnail import job_named
from services.v1.video.cutout import CutoutError

v1_video_thumbnail_frames_bp = Blueprint("v1_video_thumbnail_frames", __name__)
logger = logging.getLogger(__name__)

ENDPOINT = "/v1/video/thumbnail/frames"


@v1_video_thumbnail_frames_bp.route(ENDPOINT, methods=["POST"])
@authenticate
@validate_payload({
    "type": "object",
    "properties": {
        "video_url": {"type": "string", "format": "uri"},
        "count": {"type": "integer", "minimum": 1, "maximum": service.MAX_COUNT},
        "times": {"type": "array", "items": {"type": "number", "minimum": 0}, "maxItems": 50},
        "webhook_url": {"type": "string", "format": "uri"},
        "id": {"type": "string"},
    },
    "required": ["video_url"],
    "additionalProperties": False,
})
@queue_task_wrapper(bypass_queue=False)
def thumbnail_frames(job_id, data):
    work_dir = os.path.join(LOCAL_STORAGE_PATH, f"thumbframes_{job_id}")
    os.makedirs(work_dir, exist_ok=True)
    try:
        src = download_file(data["video_url"], work_dir)
        result = service.pick_frames(src, work_dir, count=data.get("count", 6), times=data.get("times") or ())
        for frame in result["frames"]:
            frame["url"] = upload_file(job_named(frame.pop("path"), job_id))
        logger.info(f"Job {job_id}: {len(result['frames'])} thumbnail frames picked")
        return result, ENDPOINT, 200
    except CutoutError as e:
        logger.warning(f"Job {job_id}: thumbnail frames refused: {e}")
        return str(e), ENDPOINT, 400
    except Exception as e:
        logger.exception(f"Job {job_id}: thumbnail frames failed")
        return str(e), ENDPOINT, 500
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
