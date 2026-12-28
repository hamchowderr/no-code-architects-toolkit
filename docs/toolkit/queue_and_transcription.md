# Job Queue and Transcription Speed

## Shared Redis queue

By default each Gunicorn worker keeps its own queue and runs one queued job at a time.
A worker that gets three jobs runs them one after another even when the other worker is idle.

Set `REDIS_URL` to use one shared queue instead. Every request with a `webhook_url` goes
on the queue and a pool of worker processes runs the jobs at the same time. The API does
not change: the same `202` answer, the same webhook body, the same job ids, and
`/v1/toolkit/job/status` and `/v1/toolkit/jobs/status` work for jobs run by any worker.
Requests without a `webhook_url` still run directly and answer when done.

The docker-compose files start a `redis` service and set `REDIS_URL` for you.

| Variable | Default | What it does |
|---|---|---|
| `REDIS_URL` | not set | e.g. `redis://redis:6379/0`. Turns the shared queue on. |
| `QUEUE_WORKERS` | half the CPUs the container may use | Worker processes started next to the API. `0` starts none (run `python worker.py` elsewhere). |
| `REDIS_QUEUE_NAME` | `ncat` | Queue name, if several toolkits share one Redis. |
| `QUEUE_JOB_TIMEOUT` | `14400` | Seconds before a job is stopped. |
| `JOB_STATUS_TTL` | `604800` | Seconds job status is kept in Redis. |
| `MAX_QUEUE_LENGTH` | `0` | Now counts the shared queue, so the limit holds across all workers. |
| `WEBHOOK_TIMEOUT` | `30` | Seconds to wait for a `webhook_url` to connect and answer, so a receiver that never answers cannot hold a worker. |
| `WEBHOOK_RETRIES` | `3` | Extra tries, with backoff, when a webhook cannot connect or answers 429, 502, 503 or 504. A slow answer is not tried again, so a result is not posted twice. |

More capacity: run more workers on other machines with the same image, the same
environment (storage keys, `API_KEY`, `REDIS_URL`) and the command `python worker.py`.

A queued job can be cancelled with [`/v1/toolkit/job/cancel`](job_cancel.md). A running
job's worker is stopped, together with the FFmpeg or Whisper processes it started, and a
fresh worker takes its place within a few seconds.

If Redis cannot be reached, jobs fall back to the in-process queue rather than failing.

Both defaults read the container's CPU limit (for example `cpus: '2'` in Docker or
Coolify), not the host's core count, so a capped container is not overloaded.

## faster-whisper

Transcription and captions use [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
instead of openai-whisper: the same Whisper models, about 1.4x faster on CPU, less than half
the memory, and no PyTorch in the image. Responses keep the same shape. Each worker loads
the model once and keeps it for later jobs.

| Variable | Default | What it does |
|---|---|---|
| `WHISPER_MODEL` | `base` | Model size (`tiny`, `base`, `small`, `medium`, `large-v3`, ...). |
| `WHISPER_DEVICE` | `auto` | Uses an NVIDIA GPU when CUDA is present, otherwise CPU. |
| `WHISPER_COMPUTE_TYPE` | CPU: `int8` with VNNI (recent Intel), else `float32`. GPU: `float16` | int8 is only quick on processors with VNNI. On the AMD EPYC 7543P that runs our toolkit, float32 was about 1.4x faster. |
| `WHISPER_CPU_THREADS` | half the CPUs, 1 to 4 | Threads per transcription. Past four it got slower, not faster. |
| `WHISPER_BEAM_SIZE` | `1` | Greedy, as before. `5` is a little more accurate and about twice as slow. |
| `WHISPER_VAD_FILTER` | off | `true` skips long silences before decoding. |

Measured on a 4 CPU cloud machine (5 minutes of a NASA podcast, `base` model):
openai-whisper 26.1 s and 1.2 GB peak memory; faster-whisper 18.9 s and 536 MB; 98.4% of
words identical. Four 1-minute transcriptions sent at once: 97 s on the old toolkit
(2 Gunicorn workers), 8.8 s with `REDIS_URL` and 2 queue workers.

On the shared toolkit (AMD EPYC 7543P, 6 CPUs, `base` model, 81 s of speech with word
timings): int8 on one thread, the old default there, took 21.2 s; float32 on three
threads, the new default, 6.6 s; int8 on six threads 27.5 s.

## Sizing an 8 CPU server

Measured 2026-12-05 on a server that runs only the toolkit: AMD EPYC 9354P with VNNI,
8 CPUs, container memory limit 28 GB, `QUEUE_WORKERS=4`, `GUNICORN_WORKERS=2`, `base` model.
Jobs were sent with a `webhook_url` and timed by the toolkit (`run_time`). Peak memory is
the container's highest use while the jobs ran, minus its use just before.

One job at a time:

| Job | Video | Time | Peak memory |
|---|---|---|---|
| `/v1/media/transcribe` (word timings) | 81 s | 4.3 s | +0.25 GB |
| `/v1/media/transcribe` (word timings) | 8 min | 22.0 s | +0.40 GB |
| `/v1/media/generate/ass` | 81 s | 5.5 s | +0.27 GB |
| `/v1/ffmpeg/compose` (1080 wide, veryfast) | 81 s | 6.3 s | +0.28 GB |
| `/v1/ffmpeg/compose` (1080 wide, veryfast) | 8 min | 32.5 s | +0.30 GB |
| `/v1/video/cut` (one 5 s cut) | 81 s | 45.0 s | +0.84 GB |
| `/v1/video/thumbnail/frames` | 81 s | 9.2 s | +0.13 GB |
| `/v1/video/reframe` 9:16, `follow: center` | 81 s | 15.9 s | +0.60 GB |
| `/v1/video/reframe` 9:16, `follow: speaker` | 81 s | 63.3 s | +0.96 GB |
| `/v1/video/reframe` 9:16, `follow: speaker` | 8 min | 362.6 s | +1.11 GB |

Several at once (`follow: speaker` on the 8 min video):

| Sent together | All done after | Each job | Peak memory | Average CPU |
|---|---|---|---|---|
| 1 | 6.0 min | 6.0 min | +1.1 GB | 57% |
| 2 | 7.8 min | 7.7 min | +1.5 GB | 88% |
| 4 | 13.8 min | 13.5 to 13.8 min | +4.0 GB (7.8 GB in all) | 97% |

Four 81 s `follow: speaker` jobs together finished in 2.4 min. A mixed batch of eight
(one 8 min `follow: speaker`, an 8 min transcription and compose, and five short jobs) peaked
at 6.7 GB; the 8 min transcription took 145 s instead of 22 s because it shared the CPUs.

Whisper models, 81 s of clear speech with word timings, int8, 4 threads, run inside the
container. "Differs" is the share of words that differ from `large-v3-turbo`:

| Model | Time | Memory | Differs |
|---|---|---|---|
| `base` | 2.5 s | 0.4 GB | 3.5% |
| `base` (float32) | 3.8 s | 0.6 GB | 4.0% |
| `small` | 7.4 s | 0.7 GB | 3.1% |
| `distil-large-v3` | 18.9 s | 1.6 GB | 2.2% |
| `medium` | 22.1 s | 1.6 GB | 1.8% |
| `large-v3-turbo` | 44.4 s | 1.7 GB | (reference) |

Recommended for this size of server:

- `QUEUE_WORKERS=4`. Memory is not the limit: four heavy jobs peaked at 7.8 GB of 28 GB.
  The CPUs are: one `follow: speaker` job already uses about 60% of them, and four together
  use 97%. Four at once finished 4 jobs in 13.8 min, against 24 min one after another
  and 15.6 min two at a time, so more workers would make each job slower for little gain.
- `WHISPER_MODEL=base` (the default). Bigger models changed under 2% of the words on clear
  speech and took 3 to 18 times as long. Try `small` only if captions on noisy audio need it.
- `WHISPER_COMPUTE_TYPE` unset. This processor has VNNI, so the default picks int8, which
  was 1.5 times as fast as float32 here.

## Tests

    pip install -r requirements.txt fakeredis pytest
    python -m pytest tests

The worker tests need `redis-server` installed; the transcription tests download the
`tiny` model on first run.
