"""
A result link into the toolkit's own bucket is read with the toolkit's keys. Run against a
real S3 server over HTTP (moto's server) whose bucket refuses plain, unsigned reads, the way
R2 does.
"""

import pytest
import requests

from conftest import API_KEY  # noqa: F401  (sets API_KEY before the app modules load)

BUCKET = "ncat-test"
DATA = b"clip bytes"


@pytest.fixture(scope="module")
def s3_server():
    from moto.server import ThreadedMotoServer

    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def bucket(s3_server, monkeypatch):
    monkeypatch.setenv("S3_ENDPOINT_URL", s3_server)
    monkeypatch.setenv("S3_ACCESS_KEY", "test")
    monkeypatch.setenv("S3_SECRET_KEY", "test")
    monkeypatch.setenv("S3_BUCKET_NAME", BUCKET)
    monkeypatch.setenv("S3_REGION", "us-east-1")
    monkeypatch.delenv("S3_PUBLIC_URL", raising=False)
    monkeypatch.delenv("S3_LINK_ENDPOINT_URL", raising=False)
    monkeypatch.setenv("BLOCK_PRIVATE_URLS", "false")
    requests.post(f"{s3_server}/moto-api/reset")
    from services.s3_toolkit import get_s3_client

    client = get_s3_client(s3_server, "test", "test", "us-east-1")
    client.create_bucket(Bucket=BUCKET)
    client.put_object(Bucket=BUCKET, Key="job1_output.mp4", Body=DATA)
    client.put_object(Bucket=BUCKET, Key="teams/a b/ü clip.mp4", Body=DATA)
    return s3_server


def test_the_endpoint_address_gives_its_key(bucket):
    from services.v1.storage.bucket import own_key

    assert own_key(f"{bucket}/{BUCKET}/job1_output.mp4") == "job1_output.mp4"


def test_a_key_with_spaces_and_accents_round_trips(bucket):
    from services.v1.storage.bucket import own_key
    from urllib.parse import quote

    assert own_key(f"{bucket}/{BUCKET}/{quote('teams/a b/ü clip.mp4')}") == "teams/a b/ü clip.mp4"


def test_a_public_address_set_to_the_bucket_own_host_gives_its_key(bucket, monkeypatch):
    from services.v1.storage.bucket import own_key

    monkeypatch.setenv("S3_PUBLIC_URL", f"{bucket}/{BUCKET}")
    assert own_key(f"{bucket}/{BUCKET}/job1_output.mp4") == "job1_output.mp4"
    monkeypatch.setenv("S3_PUBLIC_URL", bucket)
    assert own_key(f"{bucket}/job1_output.mp4") == "job1_output.mp4"


def test_links_that_are_not_the_buckets_are_left_alone(bucket, monkeypatch):
    from services.v1.storage.bucket import own_key

    monkeypatch.setenv("S3_PUBLIC_URL", "https://files.example.com")
    assert own_key("https://files.example.com/job1_output.mp4") is None
    assert own_key("https://elsewhere.example/ncat-test/job1_output.mp4") is None
    assert own_key(f"{bucket}/other-bucket/job1_output.mp4") is None
    assert own_key(f"{bucket}/{BUCKET}/") is None
    assert own_key(f"{bucket}/{BUCKET}/job1_output.mp4?X-Amz-Signature=abc") is None


def test_no_storage_settings_means_no_own_links(monkeypatch):
    from services.v1.storage.bucket import own_key

    monkeypatch.delenv("S3_ENDPOINT_URL", raising=False)
    assert own_key("https://x.example/b/k.mp4") is None


def test_download_file_reads_an_own_link_with_the_toolkit_keys(bucket, tmp_path):
    from services.file_management import download_file

    link = f"{bucket}/{BUCKET}/job1_output.mp4"
    assert requests.get(link).status_code == 403  # the bucket refuses a plain read
    path = download_file(link, str(tmp_path))
    assert path.endswith(".mp4")
    assert open(path, "rb").read() == DATA


def test_download_file_does_not_use_a_plain_request_for_an_own_link(bucket, tmp_path, monkeypatch):
    from services import file_management

    def refuse(*args, **kwargs):
        raise AssertionError("plain request used")

    monkeypatch.setattr(file_management, "safe_get", refuse)
    path = file_management.download_file(f"{bucket}/{BUCKET}/job1_output.mp4", str(tmp_path))
    assert open(path, "rb").read() == DATA


def test_a_missing_own_file_fails_and_leaves_nothing_behind(bucket, tmp_path):
    from services.file_management import download_file

    with pytest.raises(Exception):
        download_file(f"{bucket}/{BUCKET}/nope.mp4", str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_other_links_still_download_with_a_plain_request(bucket, tmp_path, monkeypatch):
    from services import file_management

    seen = []

    class Reply:
        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield DATA

    monkeypatch.setattr(file_management, "safe_get", lambda url, **kw: seen.append(url) or Reply())
    path = file_management.download_file("https://files.example.com/clip.mp4", str(tmp_path))
    assert seen == ["https://files.example.com/clip.mp4"]
    assert open(path, "rb").read() == DATA
