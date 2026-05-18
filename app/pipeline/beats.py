"""Beat detection stage (WS-3).

Loads the ingest audio track with librosa, runs beat tracking, and produces a
`BeatGrid` whose `cut_times` are every `cadence`-th detected beat.
"""
from __future__ import annotations

import librosa

from app.pipeline.dto import BeatGrid, IngestResult
from app.pipeline.ffmpeg import PipelineError


class BeatDetectionError(PipelineError):
    """Raised when the audio track cannot be loaded for beat detection."""


def detect_beats(ingest: IngestResult, cadence: int) -> BeatGrid:
    """Detect musical beats and derive cadence-filtered cut points.

    Args:
        ingest: ingest result whose `audio_path` is the track to analyze.
        cadence: cut on every Nth beat (1 = every beat). Must be >= 1.

    Returns:
        A `BeatGrid` with the detected `bpm`, all `beat_times`, and the
        cadence-filtered `cut_times`.

    Raises:
        ValueError: if `cadence` < 1.
        BeatDetectionError: if the audio file cannot be loaded.
    """
    if cadence < 1:
        raise ValueError(f"cadence must be >= 1, got {cadence}")

    try:
        samples, sample_rate = librosa.load(ingest.audio_path, sr=None, mono=True)
    except Exception as exc:  # noqa: BLE001 - re-raised with a clear message
        raise BeatDetectionError(
            f"could not load audio from {ingest.audio_path!r}: {exc}"
        ) from exc

    tempo, beat_frames = librosa.beat.beat_track(y=samples, sr=sample_rate)
    beat_times = librosa.frames_to_time(beat_frames, sr=sample_rate)

    # librosa's tempo may be a numpy scalar or 1-element array; coerce to float.
    bpm = float(getattr(tempo, "item", lambda: tempo)())

    beat_list = [float(t) for t in beat_times]
    cut_times = beat_list[::cadence]

    return BeatGrid(bpm=bpm, beat_times=beat_list, cut_times=cut_times)
