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

"""/v1/image/thumbnail draws a branded thumbnail from a still of the video, once per platform."""

import logging
import os
import shutil

from flask import Blueprint

from app_utils import queue_task_wrapper, validate_payload
from config import LOCAL_STORAGE_PATH
from services.authentication import authenticate
from services.cloud_storage import upload_file
from services.file_management import download_file
from services.v1.image import thumbnail as service
from services.v1.image.thumbnail.layouts import LAYOUTS
from services.v1.video.cutout import CutoutError

v1_image_thumbnail_bp = Blueprint("v1_image_thumbnail", __name__)
logger = logging.getLogger(__name__)

ENDPOINT = "/v1/image/thumbnail"

COLOR = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"}
FONT = {"type": "string", "pattern": "^[A-Za-z0-9 ._-]{1,60}$"}
SHARE = {"type": "number", "minimum": 0, "maximum": 1}


@v1_image_thumbnail_bp.route(ENDPOINT, methods=["POST"])
@authenticate
@validate_payload({
    "type": "object",
    "properties": {
        "frame_url": {"type": "string", "format": "uri"},
        "video_url": {"type": "string", "format": "uri"},
        "second": {"type": "number", "minimum": 0},
        "layout": {"type": "string", "enum": sorted(LAYOUTS)},
        "platforms": {"type": "array", "items": {"type": "string", "enum": list(service.PLATFORMS)}, "minItems": 1, "uniqueItems": True},
        "words": {"type": "string", "maxLength": 120},
        "brand": {
            "type": "object",
            "properties": {
                "primary": COLOR, "accent": COLOR, "text": COLOR, "background": COLOR,
                "heading_font": FONT, "body_font": FONT,
                "logo_url": {"type": "string", "format": "uri"},
                "light_logo_url": {"type": "string", "format": "uri"},
            },
            "additionalProperties": False,
        },
        "text_style": {
            "type": "object",
            "properties": {
                "all_caps": {"type": "boolean"},
                "outline": {"type": "boolean"},
                "weight": {"type": "integer", "enum": [600, 700, 800, 900]},
            },
            "additionalProperties": False,
        },
        "face": {
            "type": "object",
            "properties": {"x": SHARE, "y": SHARE, "width": SHARE, "height": SHARE},
            "required": ["x", "y", "width", "height"],
        },
        "png": {"type": "boolean"},
        "webhook_url": {"type": "string", "format": "uri"},
        "id": {"type": "string"},
    },
    "required": ["layout", "platforms"],
    "oneOf": [{"required": ["frame_url"]}, {"required": ["video_url"]}],
    "additionalProperties": False,
})
@queue_task_wrapper(bypass_queue=False)
def thumbnail(job_id, data):
    work_dir = os.path.join(LOCAL_STORAGE_PATH, f"thumbnail_{job_id}")
    os.makedirs(work_dir, exist_ok=True)
    try:
        if data.get("frame_url"):
            frame = download_file(data["frame_url"], work_dir)
        else:
            frame = os.path.join(work_dir, "still.jpg")
            video = download_file(data["video_url"], work_dir)
            service.still_at(video, data.get("second", 0), frame)
        brand = dict(data.get("brand") or {})
        logo = download_file(brand.pop("logo_url"), work_dir) if brand.get("logo_url") else None
        light = download_file(brand.pop("light_logo_url"), work_dir) if brand.get("light_logo_url") else None
        made = service.make_thumbnails(
            frame, os.path.join(work_dir, "out"), data["layout"], data["platforms"],
            words=data.get("words", ""), brand=brand, logo_path=logo, light_logo_path=light,
            text_style=data.get("text_style"), png=data.get("png", False), face=data.get("face"),
        )
        images = []
        for item in made:
            entry = {k: item[k] for k in ("platform", "label", "width", "height")}
            entry["url"] = upload_file(item["jpg"])
            if item.get("png"):
                entry["png_url"] = upload_file(item["png"])
            images.append(entry)
        logger.info(f"Job {job_id}: {data['layout']} thumbnails for {', '.join(data['platforms'])}")
        return {"layout": data["layout"], "images": images}, ENDPOINT, 200
    except CutoutError as e:
        logger.warning(f"Job {job_id}: thumbnail refused: {e}")
        return str(e), ENDPOINT, 400
    except Exception as e:
        logger.exception(f"Job {job_id}: thumbnail failed")
        return str(e), ENDPOINT, 500
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
