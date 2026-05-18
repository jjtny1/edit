"""Job runner / orchestration (WS-8).

Drives a single editing job through the five pipeline stages
(``ingest -> beats -> candidates -> score -> assemble``), persisting `stage`
and `progress` as it advances and recording the terminal `done`/`failed`
state. ``JobRunner`` schedules jobs on a single-worker ``ThreadPoolExecutor`` so
exactly one job runs at a time, per DESIGN.md.

Each job opens its own SQLite connection *inside* the worker thread: sqlite3
connections cannot be shared across threads.
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from app.config import Settings, settings
from app.db.jobs import (
    append_warning,
    get_job,
    set_error,
    set_output,
    update_progress,
    update_stage,
    update_status,
)
from app.db.models import connect
from app.pipeline.assemble import assemble
from app.pipeline.beats import detect_beats
from app.pipeline.candidates import generate_candidates
from app.pipeline.dto import JobConfig
from app.pipeline.ingest import ingest
from app.pipeline.score import score_and_assign
from app.pipeline.scorers import get_scorer

logger = logging.getLogger(__name__)

# Progress checkpoint after each stage; monotonic 0.0 -> 1.0 across five stages.
_STAGE_PROGRESS = {
    "ingest": 0.2,
    "beats": 0.4,
    "candidates": 0.6,
    "score": 0.8,
    "assemble": 1.0,
}


def _build_config(job: dict, settings: Settings) -> JobConfig:
    """Construct a JobConfig from a job row, creating its work/output dirs."""
    inputs = job["inputs"]
    job_id = job["id"]

    work_dir = settings.job_work_dir(job_id)
    output_dir = settings.job_output_dir(job_id)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    return JobConfig(
        job_id=job_id,
        video_paths=list(inputs["videos"]),
        audio_path=inputs["audio"],
        target_duration=float(job["target_duration"]),
        beat_cadence=int(job["beat_cadence"]),
        work_dir=str(work_dir),
        output_dir=str(output_dir),
    )


def _relative_output(output_path: str, settings: Settings) -> str:
    """Return `output_path` relative to the storage root when possible."""
    try:
        return str(Path(output_path).resolve().relative_to(settings.storage_root))
    except ValueError:
        return output_path


def run_job(job_id: str, db_path: str | None = None) -> None:
    """Execute the full pipeline for `job_id`, persisting progress and result.

    Runs the five stages in order, updating `stage` and `progress` after each.
    On success the job ends `status=done` with `progress=1.0` and `output_path`
    set; any stage exception is caught and recorded via ``set_error`` (status
    `failed`). This function never raises — a failed job must not crash the
    worker thread.

    A fresh DB connection is opened here so it is owned by the calling thread.
    """
    path = db_path if db_path is not None else str(settings.db_path)

    with connect(path) as conn:
        # Track the active stage so a failure can be reported by stage name
        # without leaking the raw exception detail to the client.
        current_stage = "ingest"

        def enter_stage(stage: str) -> None:
            nonlocal current_stage
            current_stage = stage
            update_stage(conn, job_id, stage)

        try:
            job = get_job(conn, job_id)
            if job is None:
                raise KeyError(f"unknown job: {job_id}")

            update_status(conn, job_id, "running")
            cfg = _build_config(job, settings)

            enter_stage("ingest")
            ingest_result = ingest(cfg)
            update_progress(conn, job_id, _STAGE_PROGRESS["ingest"])

            enter_stage("beats")
            grid = detect_beats(ingest_result, cfg.beat_cadence)
            update_progress(conn, job_id, _STAGE_PROGRESS["beats"])

            enter_stage("candidates")
            candidates = generate_candidates(ingest_result)
            update_progress(conn, job_id, _STAGE_PROGRESS["candidates"])

            enter_stage("score")
            clip_paths = {c.clip_id: c.path for c in ingest_result.clips}
            timeline = score_and_assign(
                candidates, grid, cfg, get_scorer(), clip_paths=clip_paths
            )
            update_progress(conn, job_id, _STAGE_PROGRESS["score"])

            for warning in timeline.warnings:
                append_warning(conn, job_id, warning)

            enter_stage("assemble")
            output_path = assemble(timeline, ingest_result, cfg)
            update_progress(conn, job_id, _STAGE_PROGRESS["assemble"])

            set_output(conn, job_id, _relative_output(output_path, settings))
            update_status(conn, job_id, "done")
        except Exception:  # noqa: BLE001 - failure must be recorded, not raised
            # Log the full exception (raw ffmpeg/ffprobe stderr included) for
            # server-side diagnosis, but persist only a sanitized, generic
            # message so absolute paths / internal detail never reach a client.
            logger.exception(
                "job %s failed during the %s stage", job_id, current_stage
            )
            sanitized = f"Processing failed during the {current_stage} stage."
            try:
                set_error(conn, job_id, sanitized)
            except Exception:  # noqa: BLE001 - never let cleanup crash the worker
                pass


class JobRunner:
    """Schedules jobs on a single-worker thread pool so one runs at a time."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1)

    def submit(self, job_id: str, db_path: str | None = None) -> Future:
        """Schedule `run_job` for `job_id` on the executor; return its Future."""
        return self._executor.submit(run_job, job_id, db_path)

    def shutdown(self, wait: bool = True) -> None:
        """Shut the executor down, optionally waiting for queued jobs to finish."""
        self._executor.shutdown(wait=wait)


# Module-level singleton used by the API layer (WS-9).
job_runner = JobRunner()
