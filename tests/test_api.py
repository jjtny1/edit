"""Tests for the REST API (WS-9).

Exercises HTTP behavior only — the real pipeline is never run. `job_runner`'s
worker is replaced with a no-op fake so `POST /jobs` does not kick off video
processing; the API contract (status codes, payload shapes, persisted files)
is what is verified here.
"""
from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.jobs import get_job
from app.db.models import connect, init_db


@pytest.fixture
def client(tmp_storage, monkeypatch):
    """A TestClient against the app, with a no-op runner and isolated storage.

    `tmp_storage` repoints `EDIT_STORAGE_ROOT`; the app reads `settings` fresh
    per request. `job_runner.submit` is recorded but never executes the
    pipeline.
    """
    import app.api.routes as routes

    submitted: list[str] = []

    def fake_submit(job_id, db_path=None):
        submitted.append(job_id)
        return None

    monkeypatch.setattr(routes.job_runner, "submit", fake_submit)

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        test_client.submitted = submitted  # type: ignore[attr-defined]
        yield test_client


def _video_part(name="sample_video.mp4", content_type="video/mp4", data=b"\x00\x00fake"):
    return ("videos", (name, io.BytesIO(data), content_type))


def _audio_part(name="sample_audio.mp3", content_type="audio/mpeg", data=b"\x00\x00fake"):
    return ("audio", (name, io.BytesIO(data), content_type))


def _post_jobs(client, *, videos=None, audio=None, data=None):
    files = list(videos if videos is not None else [_video_part()])
    files.append(audio if audio is not None else _audio_part())
    form = data if data is not None else {"target_duration": "30.0", "beat_cadence": "2"}
    return client.post("/jobs", files=files, data=form)


# --- health -----------------------------------------------------------------


def test_health_returns_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


# --- POST /jobs happy path ---------------------------------------------------


def test_post_jobs_happy_path(client, sample_video_path, sample_audio_path):
    video_bytes = sample_video_path.read_bytes()
    audio_bytes = sample_audio_path.read_bytes()
    resp = _post_jobs(
        client,
        videos=[_video_part("sample_video.mp4", "video/mp4", video_bytes)],
        audio=_audio_part("sample_audio.mp3", "audio/mpeg", audio_bytes),
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "queued"
    job_id = body["id"]
    assert job_id

    # Job row persisted.
    settings = Settings()
    with connect(settings.db_path) as conn:
        job = get_job(conn, job_id)
    assert job is not None
    assert job["status"] == "queued"
    assert job["target_duration"] == 30.0
    assert job["beat_cadence"] == 2

    # Files persisted to the inputs dir.
    inputs_dir = settings.job_inputs_dir(job_id)
    video_file = inputs_dir / "video_00.mp4"
    audio_file = inputs_dir / "audio.mp3"
    assert video_file.is_file() and video_file.read_bytes() == video_bytes
    assert audio_file.is_file() and audio_file.read_bytes() == audio_bytes

    # inputs JSON references the persisted paths.
    assert job["inputs"]["videos"] == [str(video_file)]
    assert job["inputs"]["audio"] == str(audio_file)

    # Runner submitted exactly once with the job id.
    assert client.submitted == [job_id]


def test_post_jobs_default_beat_cadence(client):
    resp = _post_jobs(client, data={"target_duration": "30.0"})
    assert resp.status_code == 201
    settings = Settings()
    with connect(settings.db_path) as conn:
        job = get_job(conn, resp.json()["id"])
    assert job["beat_cadence"] == 2


def test_post_jobs_multiple_videos(client):
    videos = [_video_part(f"v{i}.mp4") for i in range(3)]
    resp = _post_jobs(client, videos=videos)
    assert resp.status_code == 201
    settings = Settings()
    inputs_dir = settings.job_inputs_dir(resp.json()["id"])
    for i in range(3):
        assert (inputs_dir / f"video_{i:02d}.mp4").is_file()


# --- POST /jobs validation failures ------------------------------------------


def test_post_jobs_zero_videos(client):
    resp = client.post(
        "/jobs",
        files=[_audio_part()],
        data={"target_duration": "30.0"},
    )
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_too_many_videos(client):
    videos = [_video_part(f"v{i}.mp4") for i in range(11)]
    resp = _post_jobs(client, videos=videos)
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_disallowed_video_type(client):
    resp = _post_jobs(client, videos=[_video_part("bad.txt", "text/plain")])
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_disallowed_audio_type(client):
    resp = _post_jobs(client, audio=_audio_part("bad.txt", "text/plain"))
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_target_duration_too_low(client):
    resp = _post_jobs(client, data={"target_duration": "4.9"})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_target_duration_too_high(client):
    resp = _post_jobs(client, data={"target_duration": "120.1"})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_beat_cadence_below_one(client):
    resp = _post_jobs(client, data={"target_duration": "30.0", "beat_cadence": "0"})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_post_jobs_oversized_file(client, monkeypatch):
    import app.api.routes as routes

    big = b"x" * 2048
    # Lower the per-file cap the route enforces so a small upload trips it.
    monkeypatch.setattr(routes, "MAX_FILE_SIZE_BYTES", 1024)
    resp = _post_jobs(client, videos=[_video_part("big.mp4", "video/mp4", big)])
    assert resp.status_code == 400
    assert "error" in resp.json()


# --- GET /jobs/{id} ----------------------------------------------------------


def test_get_job_shape(client):
    job_id = _post_jobs(client).json()["id"]
    resp = client.get(f"/jobs/{job_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {
        "id",
        "status",
        "stage",
        "progress",
        "target_duration",
        "beat_cadence",
        "warnings",
        "error",
        "output_url",
    }
    assert body["id"] == job_id
    assert body["status"] == "queued"
    assert body["stage"] is None
    assert body["progress"] == 0.0
    assert body["target_duration"] == 30.0
    assert body["beat_cadence"] == 2
    assert body["warnings"] == []
    assert body["error"] is None
    assert body["output_url"] is None


def test_get_job_output_url_when_done(client):
    job_id = _post_jobs(client).json()["id"]
    settings = Settings()
    with connect(settings.db_path) as conn:
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))
        conn.commit()
    body = client.get(f"/jobs/{job_id}").json()
    assert body["status"] == "done"
    assert body["output_url"] == f"/jobs/{job_id}/output"


def test_get_job_unknown_id(client):
    resp = client.get("/jobs/does-not-exist")
    assert resp.status_code == 404
    assert resp.json() == {"error": "job not found"}


# --- GET /jobs/{id}/output ---------------------------------------------------


def test_get_output_not_complete(client):
    job_id = _post_jobs(client).json()["id"]
    resp = client.get(f"/jobs/{job_id}/output")
    assert resp.status_code == 409
    assert resp.json() == {"error": "job not complete"}


def test_get_output_unknown_job(client):
    resp = client.get("/jobs/does-not-exist/output")
    assert resp.status_code == 409
    assert resp.json() == {"error": "job not complete"}


def test_get_output_unknown_uuid_job_body_shape(client):
    """A well-formed but unknown uuid job id yields the documented 409 body.

    Exercises the job-lookup-returns-None branch (a real uuid that simply has
    no row) and asserts the response matches the frozen ``{"error": ...}``
    contract shape, not just the status code.
    """
    import uuid

    resp = client.get(f"/jobs/{uuid.uuid4()}/output")
    assert resp.status_code == 409
    body = resp.json()
    assert set(body) == {"error"}
    assert body == {"error": "job not complete"}


def test_get_output_streams_when_done(client):
    job_id = _post_jobs(client).json()["id"]
    settings = Settings()
    output_dir = settings.job_output_dir(job_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    reel = output_dir / "reel.mp4"
    reel.write_bytes(b"\x00\x00fakevideo")
    with connect(settings.db_path) as conn:
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))
        conn.commit()
    resp = client.get(f"/jobs/{job_id}/output")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "video/mp4"
    assert resp.content == b"\x00\x00fakevideo"


def test_get_output_done_but_file_missing(client):
    job_id = _post_jobs(client).json()["id"]
    settings = Settings()
    with connect(settings.db_path) as conn:
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))
        conn.commit()
    resp = client.get(f"/jobs/{job_id}/output")
    assert resp.status_code == 409
    assert resp.json() == {"error": "job not complete"}


# --- job_id validation (path-traversal hardening) ----------------------------


def test_get_job_non_uuid_id_is_not_found(client):
    """A non-uuid job id yields a safe 404, not a 500 or a path read."""
    resp = client.get("/jobs/not-a-uuid")
    assert resp.status_code == 404
    assert resp.json() == {"error": "job not found"}


def test_get_job_traversal_id_is_not_found(client):
    """A path-traversal-style job id is rejected as not found.

    A slash-bearing id (decoded ``../...``) no longer matches the
    ``/jobs/{job_id}`` route, so FastAPI itself answers 404; either way the
    handler never builds a filesystem path from the crafted value.
    """
    resp = client.get("/jobs/..%2F..%2Fetc%2Fpasswd")
    assert resp.status_code == 404


def test_get_job_dotty_non_uuid_id_is_not_found(client):
    """A non-slash, non-uuid id reaches the handler and gets the safe 404 body."""
    resp = client.get("/jobs/..config")
    assert resp.status_code == 404
    assert resp.json() == {"error": "job not found"}


def test_get_output_non_uuid_id_is_rejected(client):
    """A non-uuid id on /output is rejected without touching the filesystem."""
    resp = client.get("/jobs/not-a-uuid/output")
    assert resp.status_code in (404, 409)
    assert "error" in resp.json()


def test_get_output_traversal_id_does_not_escape_storage(client, tmp_storage):
    """A traversal job id must not let /output read a file outside storage."""
    # Plant a file outside the storage root that a traversal id could target.
    secret = tmp_storage.parent / "reel.mp4"
    secret.write_bytes(b"SECRET")
    resp = client.get("/jobs/..%2F..%2F..%2F..%2foutput/output")
    assert resp.status_code in (404, 409)
    assert resp.content != b"SECRET"


def test_get_output_containment_rejects_escaping_path(client, monkeypatch):
    """Even a valid-shaped job whose output path escapes storage is refused."""
    job_id = _post_jobs(client).json()["id"]
    settings = Settings()
    with connect(settings.db_path) as conn:
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))
        conn.commit()

    # Plant a real reel.mp4 outside the storage root.
    outside = settings.storage_root.parent / "escaped_output"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "reel.mp4").write_bytes(b"ESCAPED")

    real_output_dir = Settings.job_output_dir

    def fake_output_dir(self, jid):
        if jid == job_id:
            return outside
        return real_output_dir(self, jid)

    monkeypatch.setattr(Settings, "job_output_dir", fake_output_dir)
    resp = client.get(f"/jobs/{job_id}/output")
    assert resp.status_code in (404, 409)
    assert resp.content != b"ESCAPED"


# --- CORS --------------------------------------------------------------------


def test_cors_allows_localhost_origin(client):
    resp = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:3000"
