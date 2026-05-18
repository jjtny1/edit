"""Shared ffmpeg/ffprobe helpers for the pipeline.

Resolves the ffmpeg/ffprobe binaries once, exposes the base `PipelineError`
exception, and provides a single subprocess runner that every stage uses so
binary resolution, stderr capture, and error reporting stay consistent.
"""
from __future__ import annotations

import os
import shutil
import subprocess

# Resolved binary paths, falling back to a bare name when not on PATH (the
# subprocess call then surfaces an OSError, caught by `run`).
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


class PipelineError(Exception):
    """Base exception for all pipeline-stage failures."""


def safe_path(path: str) -> str:
    """Normalize a file path so ffmpeg/ffprobe cannot misread it as a flag.

    ffmpeg/ffprobe treat any argument starting with ``-`` as an option, so a
    file path that begins with ``-`` would be silently interpreted as a flag
    (argument-injection). All pipeline paths are server-generated, so we
    normalize to an absolute path; if the result still starts with ``-`` we
    prefix ``./`` so it is unambiguously a path.
    """
    resolved = os.path.abspath(path)
    if resolved.startswith("-"):
        return os.path.join(".", resolved)
    return resolved


def run(
    binary: str, args: list[str], context: str
) -> subprocess.CompletedProcess:
    """Run ``[binary, *args]``, raising `PipelineError` on failure.

    Captures stdout/stderr as text. An unrunnable binary (`OSError`) or a
    non-zero exit code raises `PipelineError`, including the binary name, the
    `context` label, and the captured stderr.
    """
    try:
        completed = subprocess.run(
            [binary, *args],
            capture_output=True,
            text=True,
        )
    except OSError as exc:  # binary missing/unrunnable
        raise PipelineError(
            f"Could not run {binary} ({context}): {exc}"
        ) from exc

    if completed.returncode != 0:
        raise PipelineError(
            f"{binary} failed ({context}): {completed.stderr.strip()}"
        )

    return completed
