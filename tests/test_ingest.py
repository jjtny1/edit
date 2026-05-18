"""Tests for the ingest stage (WS-2).

Builds a JobConfig from real fixture media and verifies ffprobe-driven probing
produces correct SourceClips and audio duration, and that missing files raise.
"""
from __future__ import annotations

import pytest

from app.pipeline.dto import JobConfig
from app.pipeline.ingest import IngestError, ingest


def _make_cfg(video_paths, audio_path, tmp_path) -> JobConfig:
    work = tmp_path / "work"
    output = tmp_path / "output"
    work.mkdir()
    output.mkdir()
    return JobConfig(
        job_id="job_test",
        video_paths=[str(p) for p in video_paths],
        audio_path=str(audio_path),
        target_duration=30.0,
        work_dir=str(work),
        output_dir=str(output),
    )


def test_ingest_returns_one_clip_per_video(
    sample_video_path, sample_landscape_path, sample_audio_path, tmp_path
):
    cfg = _make_cfg(
        [sample_video_path, sample_landscape_path], sample_audio_path, tmp_path
    )
    result = ingest(cfg)
    assert len(result.clips) == 2


def test_ingest_clip_dimensions_and_durations(
    sample_video_path, sample_landscape_path, sample_audio_path, tmp_path
):
    cfg = _make_cfg(
        [sample_video_path, sample_landscape_path], sample_audio_path, tmp_path
    )
    result = ingest(cfg)
    portrait, landscape = result.clips

    assert (portrait.width, portrait.height) == (320, 240)
    assert (landscape.width, landscape.height) == (640, 360)

    assert portrait.duration == pytest.approx(5.0, abs=0.5)
    assert landscape.duration == pytest.approx(5.0, abs=0.5)


def test_ingest_clip_ids_are_stable_and_unique(
    sample_video_path, sample_landscape_path, sample_audio_path, tmp_path
):
    cfg = _make_cfg(
        [sample_video_path, sample_landscape_path], sample_audio_path, tmp_path
    )
    result = ingest(cfg)
    ids = [c.clip_id for c in result.clips]

    assert ids == ["clip_00", "clip_01"]
    assert len(set(ids)) == len(ids)


def test_ingest_clip_path_matches_input(
    sample_video_path, sample_audio_path, tmp_path
):
    cfg = _make_cfg([sample_video_path], sample_audio_path, tmp_path)
    result = ingest(cfg)

    assert result.clips[0].path == str(sample_video_path)


def test_ingest_audio_duration_and_path(
    sample_video_path, sample_audio_path, tmp_path
):
    cfg = _make_cfg([sample_video_path], sample_audio_path, tmp_path)
    result = ingest(cfg)

    assert result.audio_path == str(sample_audio_path)
    assert result.audio_duration == pytest.approx(10.0, abs=0.5)


def test_ingest_missing_video_raises(sample_audio_path, tmp_path):
    missing = tmp_path / "does_not_exist.mp4"
    cfg = _make_cfg([missing], sample_audio_path, tmp_path)

    with pytest.raises(IngestError):
        ingest(cfg)


def test_ingest_missing_audio_raises(sample_video_path, tmp_path):
    missing = tmp_path / "does_not_exist.mp3"
    cfg = _make_cfg([sample_video_path], missing, tmp_path)

    with pytest.raises(IngestError):
        ingest(cfg)


def test_ingest_unreadable_file_raises(sample_audio_path, tmp_path):
    bogus = tmp_path / "not_a_video.mp4"
    bogus.write_text("this is not media")
    cfg = _make_cfg([bogus], sample_audio_path, tmp_path)

    with pytest.raises(IngestError):
        ingest(cfg)
