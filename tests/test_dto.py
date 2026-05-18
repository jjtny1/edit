"""Tests for the frozen pipeline DTO contracts (WS-0)."""
from dataclasses import FrozenInstanceError

import pytest

from app.pipeline.dto import (
    BeatGrid,
    ClipCandidate,
    ClipScoreRequest,
    IngestResult,
    JobConfig,
    ScoredCandidate,
    SourceClip,
    Timeline,
    TimelineSegment,
)


def test_job_config_constructs_and_roundtrips():
    cfg = JobConfig(
        job_id="job-1",
        video_paths=["/a.mp4", "/b.mp4"],
        audio_path="/audio.mp3",
        target_duration=30.0,
        work_dir="/work",
        output_dir="/output",
    )
    assert cfg.job_id == "job-1"
    assert cfg.video_paths == ["/a.mp4", "/b.mp4"]
    assert cfg.audio_path == "/audio.mp3"
    assert cfg.target_duration == 30.0
    assert cfg.beat_cadence == 2  # documented default
    assert cfg.work_dir == "/work"
    assert cfg.output_dir == "/output"


def test_job_config_is_frozen():
    cfg = JobConfig(
        job_id="job-1",
        video_paths=[],
        audio_path="/audio.mp3",
        target_duration=30.0,
        work_dir="/work",
        output_dir="/output",
    )
    with pytest.raises(FrozenInstanceError):
        cfg.job_id = "job-2"


def test_source_clip_constructs_and_is_frozen():
    clip = SourceClip(
        clip_id="clip-1", path="/a.mp4", duration=12.5, width=1920, height=1080
    )
    assert clip.clip_id == "clip-1"
    assert clip.path == "/a.mp4"
    assert clip.duration == 12.5
    assert clip.width == 1920
    assert clip.height == 1080
    with pytest.raises(FrozenInstanceError):
        clip.duration = 1.0


def test_ingest_result_constructs_and_is_frozen():
    clip = SourceClip(
        clip_id="clip-1", path="/a.mp4", duration=12.5, width=1920, height=1080
    )
    ingest = IngestResult(
        audio_path="/audio.wav", audio_duration=42.0, clips=[clip]
    )
    assert ingest.audio_path == "/audio.wav"
    assert ingest.audio_duration == 42.0
    assert ingest.clips == [clip]
    with pytest.raises(FrozenInstanceError):
        ingest.audio_duration = 0.0


def test_beat_grid_constructs_and_is_frozen():
    grid = BeatGrid(
        bpm=120.0, beat_times=[0.0, 0.5, 1.0, 1.5], cut_times=[0.0, 1.0]
    )
    assert grid.bpm == 120.0
    assert grid.beat_times == [0.0, 0.5, 1.0, 1.5]
    assert grid.cut_times == [0.0, 1.0]
    with pytest.raises(FrozenInstanceError):
        grid.bpm = 0.0


def test_clip_candidate_constructs_and_is_frozen():
    cand = ClipCandidate(
        candidate_id="cand-1", source_clip_id="clip-1", start=2.0, duration=1.5
    )
    assert cand.candidate_id == "cand-1"
    assert cand.source_clip_id == "clip-1"
    assert cand.start == 2.0
    assert cand.duration == 1.5
    with pytest.raises(FrozenInstanceError):
        cand.start = 0.0


def test_scored_candidate_constructs_and_is_frozen():
    cand = ClipCandidate(
        candidate_id="cand-1", source_clip_id="clip-1", start=2.0, duration=1.5
    )
    scored = ScoredCandidate(candidate=cand, score=0.75)
    assert scored.candidate == cand
    assert scored.score == 0.75
    with pytest.raises(FrozenInstanceError):
        scored.score = 0.1


def test_timeline_segment_constructs_and_is_frozen():
    seg = TimelineSegment(
        source_clip_id="clip-1", source_start=3.0, out_duration=0.5
    )
    assert seg.source_clip_id == "clip-1"
    assert seg.source_start == 3.0
    assert seg.out_duration == 0.5
    with pytest.raises(FrozenInstanceError):
        seg.out_duration = 1.0


def test_timeline_constructs_and_is_frozen():
    seg = TimelineSegment(
        source_clip_id="clip-1", source_start=3.0, out_duration=0.5
    )
    timeline = Timeline(
        segments=[seg], total_duration=0.5, warnings=["reused clips"]
    )
    assert timeline.segments == [seg]
    assert timeline.total_duration == 0.5
    assert timeline.warnings == ["reused clips"]
    with pytest.raises(FrozenInstanceError):
        timeline.total_duration = 1.0


def test_clip_score_request_constructs_and_is_frozen():
    req = ClipScoreRequest(
        clip_id="clip-1", frame_paths=["/f0.jpg", "/f1.jpg"]
    )
    assert req.clip_id == "clip-1"
    assert req.frame_paths == ["/f0.jpg", "/f1.jpg"]
    with pytest.raises(FrozenInstanceError):
        req.clip_id = "clip-2"
