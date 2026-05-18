"""REST endpoints for the beat-synced video editor (WS-9).

Implements the frozen REST contract in docs/DESIGN.md:

- ``POST /jobs``          — create a job from a multipart upload
- ``GET  /jobs/{id}``     — poll job status
- ``GET  /jobs/{id}/output`` — stream the finished reel
- ``GET  /health``        — liveness probe

Validation failures return ``400 {"error": ...}``; an unknown job id returns
``404 {"error": "job not found"}``; a not-yet-complete output returns
``409 {"error": "job not complete"}``.
"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from app.api.schemas import JobCreatedResponse, JobStatusResponse
from app.config import Settings, settings
from app.db.jobs import create_job, get_job
from app.db.models import connect, init_db
from app.jobs.runner import job_runner

router = APIRouter()

# Per-file upload cap, exposed as a module constant so tests can lower it.
MAX_FILE_SIZE_BYTES = Settings().max_file_size_bytes

# Streamed copy chunk size — keeps large uploads off the heap.
_CHUNK_SIZE = 1024 * 1024

# File extensions for accepted MIME types, used when naming persisted inputs.
_VIDEO_EXT = {"video/mp4": "mp4", "video/quicktime": "mov"}
_AUDIO_EXT = {"audio/mpeg": "mp3", "audio/wav": "wav"}


class _ValidationError(Exception):
    """Raised for a request that fails the frozen validation rules."""


def _error(status_code: int, message: str) -> JSONResponse:
    """Build an ``{"error": message}`` JSON response."""
    return JSONResponse(status_code=status_code, content={"error": message})


def _is_valid_job_id(job_id: str) -> bool:
    """Return True only for a well-formed uuid4 string.

    Job ids are server-generated uuid4s; rejecting anything else keeps a
    crafted id (e.g. ``../``) from ever reaching a filesystem path build.
    """
    try:
        return str(uuid.UUID(job_id)) == job_id
    except (ValueError, AttributeError, TypeError):
        return False


def _stream_to_disk(upload: UploadFile, dest: Path, max_bytes: int) -> None:
    """Copy an UploadFile to `dest` in chunks, enforcing `max_bytes`.

    Raises ``_ValidationError`` (and removes the partial file) if the upload
    exceeds the cap, so a 500MB file is never fully buffered in memory.
    """
    written = 0
    upload.file.seek(0)
    with dest.open("wb") as out:
        while True:
            chunk = upload.file.read(_CHUNK_SIZE)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise _ValidationError(
                    f"file '{upload.filename}' exceeds the "
                    f"{max_bytes} byte size limit"
                )
            out.write(chunk)


def _validate(
    settings: Settings,
    videos: List[UploadFile],
    audio: UploadFile,
    target_duration: float,
    beat_cadence: int,
) -> None:
    """Check counts, MIME types, and numeric bounds; raise on the first failure."""
    if len(videos) < 1:
        raise _ValidationError("at least one video file is required")
    if len(videos) > settings.max_video_count:
        raise _ValidationError(
            f"at most {settings.max_video_count} video files are allowed"
        )
    for video in videos:
        if video.content_type not in settings.accepted_video_mime_types:
            raise _ValidationError(
                f"unsupported video type '{video.content_type}'"
            )
    if audio.content_type not in settings.accepted_audio_mime_types:
        raise _ValidationError(
            f"unsupported audio type '{audio.content_type}'"
        )
    if not (
        settings.target_duration_min
        <= target_duration
        <= settings.target_duration_max
    ):
        raise _ValidationError(
            f"target_duration must be between {settings.target_duration_min} "
            f"and {settings.target_duration_max} seconds"
        )
    if beat_cadence < 1:
        raise _ValidationError("beat_cadence must be at least 1")


@router.get("/health")
def health() -> dict:
    """Liveness probe."""
    return {"status": "ok"}


@router.post("/jobs")
async def create_job_endpoint(
    videos: Optional[List[UploadFile]] = File(None),
    audio: UploadFile = File(...),
    target_duration: float = Form(...),
    beat_cadence: int = Form(2),
):
    """Create a job: validate, persist inputs, enqueue, return ``201``.

    `videos` is declared optional so a missing/empty list reaches our own
    validation (yielding ``400``) rather than FastAPI's ``422``.
    """
    videos = videos or []
    try:
        _validate(settings, videos, audio, target_duration, beat_cadence)
    except _ValidationError as exc:
        return _error(400, str(exc))

    init_db(settings.db_path)

    audio_ext = _AUDIO_EXT[audio.content_type]
    with connect(settings.db_path) as conn:
        job_id = create_job(
            conn,
            target_duration=target_duration,
            beat_cadence=beat_cadence,
            inputs={"videos": [], "audio": ""},
        )

    inputs_dir = settings.job_inputs_dir(job_id)
    inputs_dir.mkdir(parents=True, exist_ok=True)

    try:
        video_paths: List[str] = []
        for index, video in enumerate(videos):
            ext = _VIDEO_EXT[video.content_type]
            dest = inputs_dir / f"video_{index:02d}.{ext}"
            _stream_to_disk(video, dest, MAX_FILE_SIZE_BYTES)
            video_paths.append(str(dest))

        audio_dest = inputs_dir / f"audio.{audio_ext}"
        _stream_to_disk(audio, audio_dest, MAX_FILE_SIZE_BYTES)
    except _ValidationError as exc:
        shutil.rmtree(settings.job_inputs_dir(job_id).parent, ignore_errors=True)
        with connect(settings.db_path) as conn:
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()
        return _error(400, str(exc))

    with connect(settings.db_path) as conn:
        conn.execute(
            "UPDATE jobs SET inputs = ? WHERE id = ?",
            (json.dumps({"videos": video_paths, "audio": str(audio_dest)}), job_id),
        )
        conn.commit()

    job_runner.submit(job_id)

    return JSONResponse(
        status_code=201,
        content=JobCreatedResponse(id=job_id, status="queued").model_dump(),
    )


@router.get("/jobs/{job_id}")
def get_job_endpoint(job_id: str):
    """Return the job's status payload, or ``404`` if unknown."""
    if not _is_valid_job_id(job_id):
        return _error(404, "job not found")
    init_db(settings.db_path)
    with connect(settings.db_path) as conn:
        job = get_job(conn, job_id)
    if job is None:
        return _error(404, "job not found")

    output_url = f"/jobs/{job_id}/output" if job["status"] == "done" else None
    return JobStatusResponse(
        id=job["id"],
        status=job["status"],
        stage=job["stage"],
        progress=job["progress"],
        target_duration=job["target_duration"],
        beat_cadence=job["beat_cadence"],
        warnings=job["warnings"],
        error=job["error"],
        output_url=output_url,
    )


@router.get("/jobs/{job_id}/output")
def get_job_output(job_id: str):
    """Stream the finished ``reel.mp4``, or ``409`` if the job is not done."""
    # Reject a malformed id before it can shape a filesystem path.
    if not _is_valid_job_id(job_id):
        return _error(409, "job not complete")
    init_db(settings.db_path)
    with connect(settings.db_path) as conn:
        job = get_job(conn, job_id)

    if job is None or job["status"] != "done":
        return _error(409, "job not complete")

    reel = settings.job_output_dir(job_id) / "reel.mp4"
    if not reel.is_file():
        return _error(409, "job not complete")

    # Defense-in-depth: never serve a file resolving outside the storage root.
    storage_root = os.path.realpath(settings.storage_root)
    resolved_reel = os.path.realpath(reel)
    if os.path.commonpath([storage_root, resolved_reel]) != storage_root:
        return _error(409, "job not complete")

    return FileResponse(
        path=resolved_reel, media_type="video/mp4", filename="reel.mp4"
    )
