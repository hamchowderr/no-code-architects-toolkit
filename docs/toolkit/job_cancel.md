# Cancel a Job

`POST /v1/toolkit/job/cancel` stops a job that was sent with a `webhook_url` and is still waiting or running, so its worker is free for the next job.

It needs the shared Redis queue (`REDIS_URL`, see [Job Queue and Transcription Speed](queue_and_transcription.md)). Without it, jobs run inside the web server and the endpoint answers `409`.

## Request

Headers: `x-api-key` (required).

```json
{
  "job_id": "e6d7f3c0-9c9f-4b8a-b7c3-f0e3c9f6b9d7"
}
```

```bash
curl -X POST \
     -H "x-api-key: YOUR_API_KEY" \
     -H "Content-Type: application/json" \
     -d '{"job_id": "e6d7f3c0-9c9f-4b8a-b7c3-f0e3c9f6b9d7"}' \
     http://your-api-endpoint/v1/toolkit/job/cancel
```

## What happens

| The job is | Result |
|---|---|
| Waiting in the queue | Taken off the queue; it never runs. |
| Running | Its worker process is stopped within a few seconds, together with the FFmpeg, Whisper or Python processes it started. The worker pool starts a fresh worker for the next job. |
| Already finished | Left as it was. The answer is its status. |

A cancelled job's status becomes `cancelled`, and its `webhook_url` receives the usual webhook body with `"code": 499` and `"message": "The job was cancelled."`, so whoever is waiting for it stops waiting.

## Response

`200` with the job's status afterwards, the same shape as [`/v1/toolkit/job/status`](job_status.md):

```json
{
  "code": 200,
  "endpoint": "/v1/toolkit/job/cancel",
  "response": {
    "job_status": "cancelled",
    "job_id": "e6d7f3c0-9c9f-4b8a-b7c3-f0e3c9f6b9d7",
    "response": {
      "code": 499,
      "message": "The job was cancelled.",
      "endpoint": "/v1/media/transcribe",
      "job_id": "e6d7f3c0-9c9f-4b8a-b7c3-f0e3c9f6b9d7"
    }
  }
}
```

| Code | When |
|---|---|
| `404` | No job with that id. |
| `409` | No Redis queue, or the job was sent without a `webhook_url` and runs inside its own request. |
| `401` | Wrong or missing API key. |
