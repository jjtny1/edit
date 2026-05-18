"""SQLite schema and connection helpers for the job store.

A single `jobs` table holds all job state; payloads are stored as JSON text
columns. See docs/DESIGN.md, "SQLite Data Model".
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Union

PathLike = Union[str, Path]

# Schema per DESIGN.md. `IF NOT EXISTS` keeps init_db idempotent.
_CREATE_JOBS_TABLE = """
CREATE TABLE IF NOT EXISTS jobs (
  id              TEXT PRIMARY KEY,
  status          TEXT NOT NULL,
  stage           TEXT,
  progress        REAL NOT NULL DEFAULT 0.0,
  target_duration REAL NOT NULL,
  beat_cadence    INTEGER NOT NULL DEFAULT 2,
  warnings        TEXT NOT NULL DEFAULT '[]',
  error           TEXT,
  inputs          TEXT NOT NULL,
  output_path     TEXT,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
)
"""


def connect(db_path: PathLike) -> sqlite3.Connection:
    """Open a connection to the job database with a dict-friendly row factory."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: PathLike) -> None:
    """Create the database file and `jobs` table if absent. Idempotent."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        conn.execute(_CREATE_JOBS_TABLE)
        conn.commit()
