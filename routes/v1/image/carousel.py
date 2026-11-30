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
from services.cloud_storage import upload_file
from services.file_management import download_file
from services.v1.image import carousel as service

v1_image_carousel_bp = Blueprint("v1_image_carousel", __name__)
logger = logging.getLogger(__name__)

ENDPOINT = "/v1/image/carousel"

HEX = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"}
FONT = {"type": "string", "pattern": "^[A-Za-z0-9 ._-]{1,60}$"}
URL = {"type": "string", "format": "uri"}

SCHEMA = {
    "type": "object",
    "properties": {
        "slides": {
            "type": "array",
            "minItems": 1,
            "maxItems": service.MAX_SLIDES,
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(service.KINDS)},
                    "kicker": {"type": "string", "maxLength": 40},
                    "title": {"type": "string", "maxLength": 200},
                    "body": {"type": "string", "maxLength": 500},
                    "items": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 120}},
                    "number": {"type": "string", "maxLength": 12},
                    "who": {"type": "string", "maxLength": 80},
                    "image": URL,
                },
                "required": ["kind"],
                "additionalProperties": False,
            },
        },
        "layout": {"type": "string", "enum": list(service.LAYOUTS)},
        "size": {"type": "string", "enum": list(service.SIZES)},
        "brand": {
            "type": "object",
            "properties": {
                "primary": HEX,
                "accent": HEX,
                "background": HEX,
                "text": HEX,
                "heading_font": FONT,
                "body_font": FONT,
                "logo": URL,
                "headshot": URL,
                "name": {"type": "string", "maxLength": 60},
                "handle": {"type": "string", "maxLength": 60},
            },
            "additionalProperties": False,
        },
        "show": {
            "type": "object",
            "properties": {
                "footer": {"type": "boolean"},
                "numbers": {"type": "boolean"},
                "progress": {"type": "boolean"},
                "swipe": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "formats": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": {"type": "string", "enum": ["png", "pdf", "zip"]},
        },
        "webhook_url": URL,
        "id": {"type": "string"},
    },
    "required": ["slides"],
    "additionalProperties": False,
}


@v1_image_carousel_bp.route(ENDPOINT, methods=["POST"])
@authenticate
@validate_payload(SCHEMA)
@queue_task_wrapper(bypass_queue=False)
def carousel(job_id, data):
    work_dir = os.path.join(LOCAL_STORAGE_PATH, f"carousel_{job_id}")
    os.makedirs(work_dir, exist_ok=True)
    try:
        service.check(data)
        images = {}
        for url in service.picture_urls(data):
            try:
                images[url] = download_file(url, work_dir)
            except Exception as e:
                raise service.CarouselError(f"A picture could not be downloaded ({url}): {e}")
        drawn = service.render(data, work_dir, images, name=job_id)
        result = {
            "slides": [upload_file(path) for path in drawn["pngs"]],
            "pdf_url": upload_file(drawn["pdf"]) if drawn["pdf"] else None,
            "zip_url": upload_file(drawn["zip"]) if drawn["zip"] else None,
            "count": len(data["slides"]),
            "width": drawn["width"],
            "height": drawn["height"],
            "layout": data.get("layout") or "headline",
            # Below 1, the words on that slide were made smaller to fit.
            "scales": [r["scale"] for r in drawn["scales"]],
        }
        logger.info(f"Job {job_id}: carousel of {result['count']} slides ({result['layout']})")
        return result, ENDPOINT, 200
    except service.CarouselError as e:
        logger.warning(f"Job {job_id}: carousel refused: {e}")
        return str(e), ENDPOINT, 400
    except Exception as e:
        logger.exception(f"Job {job_id}: carousel failed")
        return str(e), ENDPOINT, 500
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@v1_image_carousel_bp.route(ENDPOINT + "/catalog", methods=["GET"])
@authenticate
def catalog():
    """The layouts, slide kinds and sizes this toolkit draws, so a dashboard can check it is current."""
    return {
        "layouts": list(service.LAYOUTS),
        "kinds": list(service.KINDS),
        "sizes": {name: {"width": w, "height": h} for name, (w, h) in service.SIZES.items()},
        "max_slides": service.MAX_SLIDES,
    }, 200
