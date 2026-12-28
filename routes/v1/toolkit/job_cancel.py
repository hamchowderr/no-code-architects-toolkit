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



import logging
from flask import Blueprint
from services.authentication import authenticate
from app_utils import queue_task_wrapper, validate_payload
from services import job_queue

v1_toolkit_job_cancel_bp = Blueprint('v1_toolkit_job_cancel', __name__)
logger = logging.getLogger(__name__)


@v1_toolkit_job_cancel_bp.route('/v1/toolkit/job/cancel', methods=['POST'])
@authenticate
@validate_payload({
    "type": "object",
    "properties": {
        "job_id": {"type": "string"}
    },
    "required": ["job_id"],
})
@queue_task_wrapper(bypass_queue=True)
def cancel_job(job_id, data):
    """Cancels a queued or running job. Answers with the job's status afterwards."""
    endpoint = "/v1/toolkit/job/cancel"
    cancel_id = data.get('job_id')
    if not job_queue.enabled():
        return {
            "error": "Cancelling needs the Redis queue (REDIS_URL): without it jobs run inside the web server and cannot be stopped.",
            "job_id": cancel_id,
        }, endpoint, 409
    try:
        status = job_queue.cancel_job(cancel_id)
    except job_queue.CancelRefused as e:
        return {"error": str(e), "job_id": cancel_id}, endpoint, 409
    except Exception as e:
        logger.error(f"Could not cancel job {cancel_id}: {e}")
        return {"error": f"Failed to cancel the job: {e}"}, endpoint, 500
    if status is None:
        return {"error": "Job not found", "job_id": cancel_id}, endpoint, 404
    logger.info(f"Cancel asked for job {cancel_id}: now {status.get('job_status')}")
    return status, endpoint, 200
