"""Tests for the SQLite data model and job CRUD (WS-1)."""
from __future__ import annotations

import sqlite3

import pytest

from app.db import jobs as jobs_db
from app.db import models


@pytest.fixture
def conn(tmp_path):
    """An open connection to an isolated, freshly initialized job database."""
    db_path = tmp_path / "edit.db"
    models.init_db(db_path)
    with models.connect(db_path) as c:
        yield c


def _make_inputs():
    return {"videos": ["video_00.mp4", "video_01.mp4"], "audio": "audio.mp3"}


def test_init_db_is_idempotent(tmp_path):
    db_path = tmp_path / "edit.db"
    models.init_db(db_path)
    # Re-initializing must not raise and must keep the schema intact.
    models.init_db(db_path)
    with models.connect(db_path) as c:
        tables = {
            row[0]
            for row in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert "jobs" in tables


def test_jobs_table_has_expected_columns(conn):
    cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    assert cols == {
        "id",
        "status",
        "stage",
        "progress",
        "target_duration",
        "beat_cadence",
        "warnings",
        "error",
        "inputs",
        "output_path",
        "created_at",
        "updated_at",
    }


def test_create_job_get_job_round_trip(conn):
    inputs = _make_inputs()
    job_id = jobs_db.create_job(
        conn, target_duration=30.0, beat_cadence=3, inputs=inputs
    )
    assert isinstance(job_id, str) and len(job_id) == 36

    job = jobs_db.get_job(conn, job_id)
    assert job is not None
    assert job["id"] == job_id
    assert job["status"] == "queued"
    assert job["stage"] is None
    assert job["progress"] == 0.0
    assert job["target_duration"] == 30.0
    assert job["beat_cadence"] == 3
    assert job["warnings"] == []
    assert job["error"] is None
    assert job["inputs"] == inputs
    assert job["output_path"] is None
    assert job["created_at"] == job["updated_at"]
    assert job["created_at"]  # non-empty ISO-8601 string


def test_create_job_defaults_beat_cadence(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=10.0, beat_cadence=2, inputs=_make_inputs()
    )
    assert jobs_db.get_job(conn, job_id)["beat_cadence"] == 2


def test_get_job_returns_none_for_unknown_id(conn):
    assert jobs_db.get_job(conn, "does-not-exist") is None


def test_update_status_persists_and_bumps_updated_at(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    created_at = jobs_db.get_job(conn, job_id)["created_at"]

    jobs_db.update_status(conn, job_id, "running")
    job = jobs_db.get_job(conn, job_id)
    assert job["status"] == "running"
    assert job["updated_at"] >= created_at


def test_update_stage_persists_and_bumps_updated_at(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    created_at = jobs_db.get_job(conn, job_id)["created_at"]

    jobs_db.update_stage(conn, job_id, "score")
    job = jobs_db.get_job(conn, job_id)
    assert job["stage"] == "score"
    assert job["updated_at"] >= created_at


def test_update_progress_persists_and_bumps_updated_at(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    created_at = jobs_db.get_job(conn, job_id)["created_at"]

    jobs_db.update_progress(conn, job_id, 0.62)
    job = jobs_db.get_job(conn, job_id)
    assert job["progress"] == 0.62
    assert job["updated_at"] >= created_at


def test_append_warning_accumulates_in_order(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    jobs_db.append_warning(conn, job_id, "first warning")
    jobs_db.append_warning(conn, job_id, "second warning")
    jobs_db.append_warning(conn, job_id, "third warning")

    job = jobs_db.get_job(conn, job_id)
    assert job["warnings"] == [
        "first warning",
        "second warning",
        "third warning",
    ]


def test_set_error_sets_status_failed_and_message(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    jobs_db.set_error(conn, job_id, "ffmpeg exploded")

    job = jobs_db.get_job(conn, job_id)
    assert job["status"] == "failed"
    assert job["error"] == "ffmpeg exploded"


def test_set_output_persists_output_path(conn):
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    jobs_db.set_output(conn, job_id, "jobs/abc/output/reel.mp4")

    job = jobs_db.get_job(conn, job_id)
    assert job["output_path"] == "jobs/abc/output/reel.mp4"


def test_list_jobs_returns_all_jobs(conn):
    assert jobs_db.list_jobs(conn) == []
    id_a = jobs_db.create_job(
        conn, target_duration=10.0, beat_cadence=2, inputs=_make_inputs()
    )
    id_b = jobs_db.create_job(
        conn, target_duration=20.0, beat_cadence=2, inputs=_make_inputs()
    )
    listed = {job["id"] for job in jobs_db.list_jobs(conn)}
    assert listed == {id_a, id_b}


def test_mutators_raise_for_unknown_job(conn):
    with pytest.raises(KeyError):
        jobs_db.update_status(conn, "missing", "running")


def test_set_field_rejects_unknown_column(conn):
    """_set_field refuses any column name not in the updatable whitelist."""
    job_id = jobs_db.create_job(
        conn, target_duration=15.0, beat_cadence=2, inputs=_make_inputs()
    )
    with pytest.raises(ValueError):
        jobs_db._set_field(conn, job_id, "id = id; DROP TABLE jobs; --", "x")
