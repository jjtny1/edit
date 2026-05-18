"""Job CRUD and state transitions.

Status machine: queued -> running -> (done | failed). `inputs` and `warnings`
are persisted as JSON text; `get_job` decodes them back into Python values.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional


def _now() -> str:
    """Current UTC timestamp as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


# Columns `_set_field` is allowed to update. The callers only ever pass these
# internal constants, but validating against a whitelist guards the f-string
# SQL against a column name ever becoming attacker-influenced.
_UPDATABLE_COLUMNS = frozenset(
    {"status", "stage", "progress", "warnings", "output_path"}
)


def create_job(
    conn: sqlite3.Connection,
    *,
    target_duration: float,
    beat_cadence: int,
    inputs: dict,
) -> str:
    """Insert a new queued job and return its uuid4 id."""
    job_id = str(uuid.uuid4())
    now = _now()
    conn.execute(
        """
        INSERT INTO jobs (
          id, status, stage, progress, target_duration, beat_cadence,
          warnings, error, inputs, output_path, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job_id,
            "queued",
            None,
            0.0,
            target_duration,
            beat_cadence,
            "[]",
            None,
            json.dumps(inputs),
            None,
            now,
            now,
        ),
    )
    conn.commit()
    return job_id


def get_job(conn: sqlite3.Connection, job_id: str) -> Optional[dict]:
    """Return the job as a dict with JSON-decoded fields, or None if missing."""
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        return None
    job = dict(row)
    job["warnings"] = json.loads(job["warnings"])
    job["inputs"] = json.loads(job["inputs"])
    return job


def _set_field(
    conn: sqlite3.Connection, job_id: str, column: str, value: object
) -> None:
    """Update a single column plus `updated_at`; raise KeyError if absent.

    Raises ``ValueError`` if `column` is not a whitelisted updatable column.
    """
    if column not in _UPDATABLE_COLUMNS:
        raise ValueError(f"column not updatable: {column!r}")
    cur = conn.execute(
        f"UPDATE jobs SET {column} = ?, updated_at = ? WHERE id = ?",
        (value, _now(), job_id),
    )
    if cur.rowcount == 0:
        raise KeyError(f"unknown job: {job_id}")
    conn.commit()


def update_status(conn: sqlite3.Connection, job_id: str, status: str) -> None:
    """Set the job's status and bump `updated_at`."""
    _set_field(conn, job_id, "status", status)


def update_stage(conn: sqlite3.Connection, job_id: str, stage: str) -> None:
    """Set the job's current pipeline stage and bump `updated_at`."""
    _set_field(conn, job_id, "stage", stage)


def update_progress(
    conn: sqlite3.Connection, job_id: str, progress: float
) -> None:
    """Set the job's progress (0.0-1.0) and bump `updated_at`."""
    _set_field(conn, job_id, "progress", progress)


def set_output(
    conn: sqlite3.Connection, job_id: str, output_path: str
) -> None:
    """Record the relative path to the job's final output and bump `updated_at`."""
    _set_field(conn, job_id, "output_path", output_path)


def set_error(conn: sqlite3.Connection, job_id: str, message: str) -> None:
    """Mark the job failed with an error message and bump `updated_at`."""
    cur = conn.execute(
        "UPDATE jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
        ("failed", message, _now(), job_id),
    )
    if cur.rowcount == 0:
        raise KeyError(f"unknown job: {job_id}")
    conn.commit()


def append_warning(
    conn: sqlite3.Connection, job_id: str, message: str
) -> None:
    """Append a non-fatal warning to the job's JSON warnings array, in order."""
    row = conn.execute(
        "SELECT warnings FROM jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"unknown job: {job_id}")
    warnings = json.loads(row["warnings"])
    warnings.append(message)
    _set_field(conn, job_id, "warnings", json.dumps(warnings))


def list_jobs(conn: sqlite3.Connection) -> list:
    """Return all jobs as dicts, newest first, with JSON-decoded fields.

    Test-only: the frozen REST contract exposes no job-list endpoint.
    """
    rows = conn.execute(
        "SELECT id FROM jobs ORDER BY created_at DESC"
    ).fetchall()
    return [get_job(conn, row["id"]) for row in rows]
