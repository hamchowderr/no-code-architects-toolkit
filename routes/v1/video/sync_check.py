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
from services.v1.video import sync_check as service

v1_video_sync_check_bp = Blueprint("v1_video_sync_check", __name__)
logger = logging.getLogger(__name__)

ENDPOINT = "/v1/video/sync/check"


@v1_video_sync_check_bp.route(ENDPOINT, methods=["POST"])
@authenticate
@validate_payload({
    "type": "object",
    "properties": {
        "video_url": {"type": "string", "format": "uri"},
        "source_url": {"type": "string", "format": "uri"},
        "segments": {
            "type": "array",
            "minItems": 1,
            "maxItems": 2000,
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "number", "minimum": 0},
                    "end": {"type": "number", "minimum": 0},
                    "output": {"type": "number", "minimum": 0},
                },
                "required": ["start", "end"],
                "additionalProperties": False,
            },
        },
        "rate": {"type": "number", "minimum": 10, "maximum": 60},
        "lead_frames": {"type": "integer", "minimum": 0, "maximum": 30},
        "webhook_url": {"type": "string", "format": "uri"},
        "id": {"type": "string"},
    },
    "required": ["video_url", "source_url", "segments"],
    "additionalProperties": False,
})
@queue_task_wrapper(bypass_queue=False)
def sync_check(job_id, data):
    work_dir = os.path.join(LOCAL_STORAGE_PATH, f"sync_check_{job_id}")
    os.makedirs(os.path.join(work_dir, "edit"), exist_ok=True)
    os.makedirs(os.path.join(work_dir, "source"), exist_ok=True)
    try:
        edit = download_file(data["video_url"], os.path.join(work_dir, "edit"))
        source = download_file(data["source_url"], os.path.join(work_dir, "source"))
        result = service.sync_check(
            edit,
            source,
            data["segments"],
            rate=data.get("rate") or 30,
            lead_frames=data.get("lead_frames") or 0,
        )
        return result, ENDPOINT, 200
    except service.SyncCheckError as e:
        return str(e), ENDPOINT, 400
    except Exception as e:
        logger.exception(f"Job {job_id}: checking lip sync failed")
        return str(e), ENDPOINT, 500
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
