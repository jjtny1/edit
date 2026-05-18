"""Env-driven application settings: paths, upload limits, and the OpenAI key.

A single `settings` instance is exposed for app-wide use. Environment overrides:
- `EDIT_STORAGE_ROOT` — base directory for all runtime data (default <repo>/storage)
- `OPENAI_API_KEY`    — when present, selects the OpenAIScorer over the StubScorer
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Repository root: this file lives at <repo>/app/config.py
_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_STORAGE_ROOT = _REPO_ROOT / "storage"


def _storage_root() -> Path:
    override = os.environ.get("EDIT_STORAGE_ROOT")
    return Path(override).resolve() if override else _DEFAULT_STORAGE_ROOT


@dataclass(frozen=True)
class Settings:
    """Immutable settings snapshot, populated from the environment at init."""

    storage_root: Path = field(default_factory=_storage_root)

    # Upload limits
    max_file_size_bytes: int = 500 * 1024 * 1024  # 500 MB per file
    max_video_count: int = 10

    # Accepted MIME types
    accepted_video_mime_types: tuple[str, ...] = ("video/mp4", "video/quicktime")
    accepted_audio_mime_types: tuple[str, ...] = ("audio/mpeg", "audio/wav")

    # Target duration bounds (seconds)
    target_duration_min: float = 5.0
    target_duration_max: float = 120.0

    # Beat cutting
    default_beat_cadence: int = 2

    # OpenAI integration; None when the env var is unset.
    openai_api_key: str | None = field(
        default_factory=lambda: os.environ.get("OPENAI_API_KEY")
    )

    @property
    def db_path(self) -> Path:
        """Path to the SQLite database file."""
        return self.storage_root / "edit.db"

    def _job_dir(self, job_id: str) -> Path:
        return self.storage_root / "jobs" / job_id

    def job_inputs_dir(self, job_id: str) -> Path:
        """Directory holding a job's uploaded input media."""
        return self._job_dir(job_id) / "inputs"

    def job_work_dir(self, job_id: str) -> Path:
        """Directory for a job's intermediate work artifacts."""
        return self._job_dir(job_id) / "work"

    def job_output_dir(self, job_id: str) -> Path:
        """Directory holding a job's final rendered output."""
        return self._job_dir(job_id) / "output"


settings = Settings()
