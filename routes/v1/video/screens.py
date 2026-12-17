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

import logging
import os
import shutil

from flask import Blueprint

from app_utils import queue_task_wrapper, validate_payload
from config import LOCAL_STORAGE_PATH
from services.authentication import authenticate
from services.file_management import download_file
from services.v1.video import screens as service

v1_video_screens_bp = Blueprint("v1_video_screens", __name__)
logger = logging.getLogger(__name__)

ENDPOINT = "/v1/video/screens"


@v1_video_screens_bp.route(ENDPOINT, methods=["POST"])
@authenticate
@validate_payload({
    "type": "object",
    "properties": {
        "media_url": {"type": "string", "format": "uri"},
        "every": {"type": "number", "minimum": 0.5, "maximum": 60},
        "start": {"type": "number", "minimum": 0},
        "end": {"type": "number", "exclusiveMinimum": 0},
        "webhook_url": {"type": "string", "format": "uri"},
        "id": {"type": "string"},
    },
    "required": ["media_url"],
    "additionalProperties": False,
})
@queue_task_wrapper(bypass_queue=False)
def screens(job_id, data):
    work_dir = os.path.join(LOCAL_STORAGE_PATH, f"screens_{job_id}")
    os.makedirs(work_dir, exist_ok=True)
    try:
        path = download_file(data["media_url"], work_dir)
        result = service.screen_map(path, data.get("every"), data.get("start"), data.get("end"))
        logger.info(f"Job {job_id}: looked at {len(result['frames'])} frames for slides")
        return result, ENDPOINT, 200
    except service.ScreensError as e:
        logger.warning(f"Job {job_id}: screens refused: {e}")
        return str(e), ENDPOINT, 400
    except Exception as e:
        logger.exception(f"Job {job_id}: screens failed")
        return str(e), ENDPOINT, 500
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
