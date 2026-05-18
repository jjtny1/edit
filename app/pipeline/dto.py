"""Shared frozen DTOs — the parallelization seam for all pipeline stages.

These dataclasses are FROZEN contracts. Do not change field names, types, or
defaults without updating DESIGN.md, since five workstreams build against them.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class JobConfig:
    """Static configuration for a single editing job."""

    job_id: str
    video_paths: list[str]
    audio_path: str
    target_duration: float  # seconds, validated 5-120
    work_dir: str           # storage/jobs/{id}/work
    output_dir: str         # storage/jobs/{id}/output
    beat_cadence: int = 2   # cut on every Nth beat


@dataclass(frozen=True)
class SourceClip:
    """A probed input video clip."""

    clip_id: str
    path: str
    duration: float
    width: int
    height: int


@dataclass(frozen=True)
class IngestResult:
    """Output of the ingest stage: normalized audio + probed source clips."""

    audio_path: str          # normalized/decoded audio
    audio_duration: float
    clips: list[SourceClip]


@dataclass(frozen=True)
class BeatGrid:
    """Detected musical grid and the cadence-filtered cut points."""

    bpm: float
    beat_times: list[float]  # seconds, ascending
    cut_times: list[float]   # beat_times filtered by cadence


@dataclass(frozen=True)
class ClipCandidate:
    """A uniform slice of a source clip considered for the timeline."""

    candidate_id: str
    source_clip_id: str
    start: float             # offset into source clip
    duration: float


@dataclass(frozen=True)
class ScoredCandidate:
    """A candidate with its vision-derived interest score."""

    candidate: ClipCandidate
    score: float             # 0.0-1.0


@dataclass(frozen=True)
class TimelineSegment:
    """A single placed segment in the final reel."""

    source_clip_id: str
    source_start: float
    out_duration: float      # exact beat-interval length


@dataclass(frozen=True)
class Timeline:
    """The assembled sequence of segments plus non-fatal warnings."""

    segments: list[TimelineSegment]
    total_duration: float
    warnings: list[str]


@dataclass(frozen=True)
class ClipScoreRequest:
    """A request to the VisionScorer: a clip and frames extracted from it."""

    clip_id: str
    frame_paths: list[str]
