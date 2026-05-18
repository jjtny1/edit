"""Tests for the assemble stage (WS-7).

Two layers:
 - Pure unit test of the blur-pad filtergraph helper (no ffmpeg).
 - A real-render integration test that shells out to ffmpeg/ffprobe and
   verifies the output reel's resolution, duration and audio stream.
"""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from app.pipeline.assemble import AssembleError, _blur_pad_filter, assemble
from app.pipeline.dto import (
    IngestResult,
    JobConfig,
    SourceClip,
    Timeline,
    TimelineSegment,
)

_FFPROBE = shutil.which("ffprobe") or "ffprobe"


def _make_cfg(audio_path, tmp_path, target_duration=4.0) -> JobConfig:
    work = tmp_path / "work"
    output = tmp_path / "output"
    work.mkdir()
    return JobConfig(
        job_id="job_test",
        video_paths=[],
        audio_path=str(audio_path),
        target_duration=target_duration,
        work_dir=str(work),
        output_dir=str(output),
    )


def _probe(path) -> dict:
    completed = subprocess.run(
        [
            _FFPROBE,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


# --- Pure unit test: blur-pad filtergraph helper -------------------------

def test_blur_pad_filter_targets_vertical_resolution():
    graph = _blur_pad_filter()
    assert "1080" in graph
    assert "1920" in graph


def test_blur_pad_filter_contains_blur_and_overlay():
    graph = _blur_pad_filter()
    assert "boxblur" in graph or "gblur" in graph
    assert "overlay" in graph


def test_blur_pad_filter_scales_foreground_to_fit():
    # Foreground must be scaled to FIT (contain) inside 1080x1920 — i.e. the
    # scale uses force_original_aspect_ratio=decrease so nothing is cropped.
    graph = _blur_pad_filter()
    assert "force_original_aspect_ratio=decrease" in graph


# --- Integration: real ffmpeg render -------------------------------------

@pytest.mark.ffmpeg
def test_assemble_renders_vertical_reel_with_audio(
    sample_video_path, sample_landscape_path, sample_audio_path, tmp_path
):
    ingest = IngestResult(
        audio_path=str(sample_audio_path),
        audio_duration=10.0,
        clips=[
            SourceClip(
                clip_id="clip_00",
                path=str(sample_video_path),
                duration=5.0,
                width=320,
                height=240,
            ),
            SourceClip(
                clip_id="clip_01",
                path=str(sample_landscape_path),
                duration=5.0,
                width=640,
                height=360,
            ),
        ],
    )
    timeline = Timeline(
        segments=[
            TimelineSegment(
                source_clip_id="clip_00", source_start=0.5, out_duration=2.0
            ),
            TimelineSegment(
                source_clip_id="clip_01", source_start=1.0, out_duration=2.0
            ),
        ],
        total_duration=4.0,
        warnings=[],
    )
    cfg = _make_cfg(sample_audio_path, tmp_path, target_duration=4.0)

    out_path = assemble(timeline, ingest, cfg)

    # File exists and is non-empty.
    import os

    assert os.path.isfile(out_path)
    assert os.path.getsize(out_path) > 0
    assert out_path.endswith("reel.mp4")

    meta = _probe(out_path)
    video_streams = [
        s for s in meta["streams"] if s.get("codec_type") == "video"
    ]
    audio_streams = [
        s for s in meta["streams"] if s.get("codec_type") == "audio"
    ]

    # Exact vertical resolution.
    assert len(video_streams) == 1
    assert (video_streams[0]["width"], video_streams[0]["height"]) == (
        1080,
        1920,
    )

    # Has an audio stream.
    assert len(audio_streams) == 1

    # Duration close to the target.
    duration = float(meta["format"]["duration"])
    assert duration == pytest.approx(4.0, abs=0.5)


@pytest.mark.ffmpeg
def test_assemble_unknown_source_clip_id_raises(
    sample_video_path, sample_audio_path, tmp_path
):
    ingest = IngestResult(
        audio_path=str(sample_audio_path),
        audio_duration=10.0,
        clips=[
            SourceClip(
                clip_id="clip_00",
                path=str(sample_video_path),
                duration=5.0,
                width=320,
                height=240,
            ),
        ],
    )
    timeline = Timeline(
        segments=[
            TimelineSegment(
                source_clip_id="clip_missing",
                source_start=0.0,
                out_duration=2.0,
            ),
        ],
        total_duration=2.0,
        warnings=[],
    )
    cfg = _make_cfg(sample_audio_path, tmp_path, target_duration=5.0)

    with pytest.raises(AssembleError) as exc:
        assemble(timeline, ingest, cfg)
    assert "clip_missing" in str(exc.value)
