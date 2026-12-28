"""
End to end: a real redis-server and worker.py with ONE worker. A long job is cancelled
while it runs: the worker and the process it started are stopped, and the pool's fresh
worker takes the next job.
"""

import os
import subprocess
import sys
import time

import pytest

import app as app_module
from services import job_queue

from conftest import API_KEY, ROOT


@pytest.fixture
def one_worker(redis_server, monkeypatch):
    monkeypatch.setenv("REDIS_URL", redis_server)
    monkeypatch.setenv("ABANDONED_CHECK_SECONDS", "3600")
    job_queue.set_connection(None)
    env = dict(os.environ, REDIS_URL=redis_server, QUEUE_WORKERS="1")
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "worker.py")], cwd=ROOT, env=env)
    from rq import Worker

    deadline = time.time() + 60
    while len(Worker.all(connection=job_queue.get_connection())) < 1:
        if time.time() > deadline or proc.poll() is not None:
            proc.kill()
            pytest.fail("worker.py did not start its worker")
        time.sleep(0.2)
    yield proc
    proc.terminate()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
    job_queue.set_connection(None)


def post(client, path, body):
    return client.post(path, json=body, headers={"X-API-Key": API_KEY})


def status_of(client, job_id):
    return post(client, "/v1/toolkit/job/status", {"job_id": job_id}).get_json()["response"]["job_status"]


def wait_until(check, timeout, what):
    deadline = time.time() + timeout
    while not check():
        assert time.time() < deadline, what
        time.sleep(0.2)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A killed child the worker never reaped is a zombie: it no longer runs.
    with open(f"/proc/{pid}/stat") as f:
        return f.read().split(")")[-1].split()[0] != "Z"


def test_cancelling_a_running_job_frees_its_worker_for_the_next_job(one_worker, webhook_sink, tmp_path):
    client = app_module.app.test_client()
    pid_file = tmp_path / "pid"
    code = f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(240)"
    res = post(client, "/v1/code/execute/python", {"code": code, "timeout": 300, "id": "long", "webhook_url": webhook_sink.url})
    assert res.status_code == 202, res.get_json()
    long_id = res.get_json()["job_id"]
    wait_until(lambda: pid_file.exists() and pid_file.read_text(), 60, "the long job never started")
    child = int(pid_file.read_text())
    assert status_of(client, long_id) == "running"

    started = time.time()
    res = post(client, "/v1/toolkit/job/cancel", {"job_id": long_id})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["response"]["job_status"] == "cancelled"

    # The process the job started is gone within seconds, not after its 240 s sleep.
    wait_until(lambda: not alive(child), 15, "the cancelled job's process kept running")
    [hook] = webhook_sink.wait_for(1, timeout=10)
    assert hook["body"]["job_id"] == long_id
    assert hook["body"]["code"] == job_queue.CANCELLED_CODE

    # The pool's fresh worker takes the next job.
    res = post(client, "/v1/code/execute/python", {"code": "print('next')", "id": "next", "webhook_url": webhook_sink.url})
    next_id = res.get_json()["job_id"]
    hooks = webhook_sink.wait_for(2, timeout=60)
    assert hooks[1]["body"]["job_id"] == next_id
    assert hooks[1]["body"]["code"] == 200
    assert time.time() - started < 60
    assert status_of(client, long_id) == "cancelled"
    # The stopped worker no longer counts; only its replacement does.
    from rq import Worker
    assert len(Worker.all(connection=job_queue.get_connection())) == 1
