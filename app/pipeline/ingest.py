"""Ingest stage: probe input media with ffprobe into shared DTOs.

`ingest` reads every video path and the audio path from a `JobConfig`, runs
`ffprobe` to extract durations and dimensions, and returns an `IngestResult`.
Audio is passed through unchanged (no re-encode for the MVP).
"""
from __future__ import annotations

import json
import os

from app.pipeline.dto import IngestResult, JobConfig, SourceClip
from app.pipeline.ffmpeg import FFPROBE, PipelineError, run, safe_path


class IngestError(PipelineError):
    """Raised when an input file is missing or ffprobe cannot parse it."""


def _probe(path: str) -> dict:
    """Run ffprobe on `path` and return its parsed JSON metadata."""
    if not os.path.isfile(path):
        raise IngestError(f"Input file not found: {path}")

    try:
        completed = run(
            FFPROBE,
            [
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                safe_path(path),
            ],
            context=f"probe {path}",
        )
    except PipelineError as exc:
        raise IngestError(str(exc)) from exc

    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise IngestError(f"Could not parse ffprobe output for {path}") from exc


def _format_duration(meta: dict, path: str) -> float:
    """Extract the container duration (seconds) from ffprobe metadata."""
    try:
        return float(meta["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise IngestError(f"No duration found for {path}") from exc


def _video_stream(meta: dict, path: str) -> dict:
    """Return the first video stream from ffprobe metadata."""
    for stream in meta.get("streams", []):
        if stream.get("codec_type") == "video":
            return stream
    raise IngestError(f"No video stream found in {path}")


def ingest(cfg: JobConfig) -> IngestResult:
    """Probe every input file in `cfg` and return an `IngestResult`.

    Raises `IngestError` if any file is missing or cannot be probed.
    """
    clips: list[SourceClip] = []
    for index, video_path in enumerate(cfg.video_paths):
        meta = _probe(video_path)
        stream = _video_stream(meta, video_path)
        try:
            width = int(stream["width"])
            height = int(stream["height"])
        except (KeyError, TypeError, ValueError) as exc:
            raise IngestError(
                f"No video dimensions found for {video_path}"
            ) from exc

        clips.append(
            SourceClip(
                clip_id=f"clip_{index:02d}",
                path=video_path,
                duration=_format_duration(meta, video_path),
                width=width,
                height=height,
            )
        )

    audio_meta = _probe(cfg.audio_path)
    audio_duration = _format_duration(audio_meta, cfg.audio_path)

    return IngestResult(
        audio_path=cfg.audio_path,
        audio_duration=audio_duration,
        clips=clips,
    )
