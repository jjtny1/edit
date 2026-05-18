"""Tests for the beat detection stage (WS-3)."""
from __future__ import annotations

import pytest

from app.pipeline.beats import BeatDetectionError, detect_beats
from app.pipeline.dto import BeatGrid, IngestResult


def _ingest(audio_path) -> IngestResult:
    """Build a minimal IngestResult around the given audio path."""
    return IngestResult(audio_path=str(audio_path), audio_duration=10.0, clips=[])


def test_detect_beats_returns_beatgrid(sample_audio_path):
    grid = detect_beats(_ingest(sample_audio_path), cadence=2)

    assert isinstance(grid, BeatGrid)
    # bpm is a plain positive float; librosa may detect 60/120/240, so be generous.
    assert isinstance(grid.bpm, float)
    assert 30.0 < grid.bpm < 300.0
    # beat_times non-empty and strictly ascending.
    assert grid.beat_times
    assert all(
        later > earlier
        for earlier, later in zip(grid.beat_times, grid.beat_times[1:])
    )


def test_cadence_one_keeps_all_beats(sample_audio_path):
    grid = detect_beats(_ingest(sample_audio_path), cadence=1)
    assert grid.cut_times == grid.beat_times


def test_cadence_two_takes_every_second_beat(sample_audio_path):
    grid = detect_beats(_ingest(sample_audio_path), cadence=2)
    assert grid.cut_times == grid.beat_times[::2]


def test_cadence_three_takes_every_third_beat(sample_audio_path):
    grid = detect_beats(_ingest(sample_audio_path), cadence=3)
    assert grid.cut_times == grid.beat_times[::3]


@pytest.mark.parametrize("cadence", [0, -1, -5])
def test_cadence_below_one_raises_value_error(sample_audio_path, cadence):
    with pytest.raises(ValueError):
        detect_beats(_ingest(sample_audio_path), cadence=cadence)


def test_invalid_audio_path_raises_clear_error(tmp_path):
    missing = tmp_path / "does_not_exist.mp3"
    with pytest.raises(BeatDetectionError, match="audio"):
        detect_beats(_ingest(missing), cadence=2)
