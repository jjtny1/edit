"""Tests for the score + assignment stage (WS-6)."""
from __future__ import annotations

import os

import pytest

from app.pipeline.dto import (
    BeatGrid,
    ClipCandidate,
    ClipScoreRequest,
    JobConfig,
    Timeline,
    TimelineSegment,
)
from app.pipeline.score import (
    MAX_SCORED_CANDIDATES,
    NEUTRAL_SCORE,
    _REUSE_WARNING,
    _UNFILLED_WARNING,
    score_and_assign,
)
from app.pipeline.scorers.base import VisionScorer
from app.pipeline.scorers.stub import StubScorer


# --- helpers ---------------------------------------------------------------


def _candidate(cand_id: str, source_id: str, duration: float, start: float = 0.0) -> ClipCandidate:
    """Build a ClipCandidate with the given id, source, start, and duration."""
    return ClipCandidate(
        candidate_id=cand_id, source_clip_id=source_id, start=start, duration=duration
    )


def _grid(*cut_times: float) -> BeatGrid:
    """Build a BeatGrid whose cut_times drive the interval assignment."""
    return BeatGrid(bpm=120.0, beat_times=list(cut_times), cut_times=list(cut_times))


def _cfg(target_duration: float, work_dir: str = "/tmp/work") -> JobConfig:
    """Build a minimal JobConfig with the given target duration."""
    return JobConfig(
        job_id="job_test",
        video_paths=["/tmp/v0.mp4"],
        audio_path="/tmp/a.mp3",
        target_duration=target_duration,
        work_dir=work_dir,
        output_dir="/tmp/out",
    )


class FakeScorer(VisionScorer):
    """A scorer returning preset scores by clip_id, counting requests seen."""

    def __init__(self, scores: dict[str, float]):
        self.scores = scores
        self.seen_clip_ids: list[str] = []

    def score_clips(self, requests: list[ClipScoreRequest]) -> dict[str, float]:
        self.seen_clip_ids = [r.clip_id for r in requests]
        return {r.clip_id: self.scores.get(r.clip_id, NEUTRAL_SCORE) for r in requests}


# --- module constants ------------------------------------------------------


def test_module_constants_are_sane():
    assert MAX_SCORED_CANDIDATES == 60
    assert NEUTRAL_SCORE == 0.5


# --- greedy assignment -----------------------------------------------------


def test_greedy_picks_highest_scoring_unused_candidate_per_interval():
    # Three candidates, all long enough for the single 2.0s interval.
    candidates = [
        _candidate("low", "clip_a", 10.0),
        _candidate("high", "clip_b", 10.0),
        _candidate("mid", "clip_c", 10.0),
    ]
    scorer = FakeScorer({"low": 0.1, "high": 0.9, "mid": 0.5})
    grid = _grid(0.0, 2.0, 4.0)  # two intervals of 2.0s each

    timeline = score_and_assign(candidates, grid, _cfg(4.0), scorer)

    assert isinstance(timeline, Timeline)
    # First interval -> "high", second interval -> "mid" (next best, unused).
    assert timeline.segments[0].source_clip_id == "clip_b"
    assert timeline.segments[1].source_clip_id == "clip_c"


def test_segment_out_duration_equals_beat_interval_length():
    candidates = [_candidate(f"c{i}", f"clip_{i}", 20.0) for i in range(3)]
    scorer = StubScorer()
    # Intervals: 1.0s, 2.5s, 0.5s.
    grid = _grid(0.0, 1.0, 3.5, 4.0)

    timeline = score_and_assign(candidates, grid, _cfg(4.0), scorer)

    assert [round(s.out_duration, 6) for s in timeline.segments] == [1.0, 2.5, 0.5]


def test_segment_source_start_matches_candidate_start():
    candidates = [_candidate("c0", "clip_0", 20.0, start=5.0)]
    scorer = StubScorer()
    grid = _grid(0.0, 2.0)

    timeline = score_and_assign(candidates, grid, _cfg(2.0), scorer)

    assert timeline.segments[0].source_start == 5.0


def test_candidate_too_short_for_interval_is_skipped():
    # The only candidate is 1.0s; the interval needs 3.0s -> cannot cover it.
    candidates = [_candidate("short", "clip_a", 1.0)]
    scorer = StubScorer()
    grid = _grid(0.0, 3.0)

    timeline = score_and_assign(candidates, grid, _cfg(3.0), scorer)

    # No segment could be placed; a warning explains it, no crash.
    assert timeline.segments == []
    assert timeline.warnings


# --- 60-candidate cap ------------------------------------------------------


def test_cap_only_scores_first_sixty_candidates():
    candidates = [_candidate(f"c{i:03d}", f"clip_{i}", 10.0) for i in range(75)]
    scorer = FakeScorer({})  # all preset-missing -> NEUTRAL_SCORE
    grid = _grid(0.0, 2.0)

    score_and_assign(candidates, grid, _cfg(2.0), scorer)

    assert len(scorer.seen_clip_ids) == MAX_SCORED_CANDIDATES
    assert scorer.seen_clip_ids == [f"c{i:03d}" for i in range(60)]


def test_excess_candidates_get_neutral_score_and_are_still_usable():
    # 61 candidates: the scorer ranks #60 (index 60, unscored) high only if
    # scored ones are all lower. Give scored ones 0.0 so the excess (0.5) wins.
    candidates = [_candidate(f"c{i:03d}", f"clip_{i}", 10.0) for i in range(61)]
    scorer = FakeScorer({f"c{i:03d}": 0.0 for i in range(60)})
    grid = _grid(0.0, 2.0)

    timeline = score_and_assign(candidates, grid, _cfg(2.0), scorer)

    # The excess candidate c060 has neutral 0.5 > scored 0.0, so it is chosen.
    assert timeline.segments[0].source_clip_id == "clip_60"


# --- clip reuse + warnings -------------------------------------------------


def test_clip_reuse_when_candidates_exhausted_before_target():
    # One candidate, multiple intervals -> must be reused, with a warning.
    candidates = [_candidate("only", "clip_a", 10.0)]
    scorer = StubScorer()
    grid = _grid(0.0, 2.0, 4.0, 6.0)  # three 2.0s intervals

    timeline = score_and_assign(candidates, grid, _cfg(6.0), scorer)

    assert len(timeline.segments) == 3
    assert all(s.source_clip_id == "clip_a" for s in timeline.segments)
    assert any("reused" in w.lower() for w in timeline.warnings)


def test_reuse_warning_describes_candidate_exhaustion_not_footage_length():
    # The reuse warning must attribute reuse to running out of distinct
    # candidates, not to footage being "shorter than target" -- reuse is
    # triggered by candidate-count < segment-count regardless of total
    # footage duration.
    assert "shorter than target" not in _REUSE_WARNING.lower()
    assert "distinct" in _REUSE_WARNING.lower()
    assert "reused" in _REUSE_WARNING.lower()


def test_reuse_warning_emitted_when_candidates_exhausted():
    candidates = [_candidate("only", "clip_a", 10.0)]
    scorer = StubScorer()
    grid = _grid(0.0, 2.0, 4.0, 6.0)

    timeline = score_and_assign(candidates, grid, _cfg(6.0), scorer)

    assert _REUSE_WARNING in timeline.warnings


def test_no_reuse_warning_when_candidates_suffice():
    candidates = [_candidate(f"c{i}", f"clip_{i}", 10.0) for i in range(3)]
    scorer = StubScorer()
    grid = _grid(0.0, 2.0, 4.0)  # two intervals, three candidates

    timeline = score_and_assign(candidates, grid, _cfg(4.0), scorer)

    assert not any("reused" in w.lower() for w in timeline.warnings)


# --- truncate to target ----------------------------------------------------


def test_total_duration_never_exceeds_target():
    candidates = [_candidate(f"c{i}", f"clip_{i}", 10.0) for i in range(5)]
    scorer = StubScorer()
    # Intervals sum to 8.0 but target is 5.0 -> must truncate.
    grid = _grid(0.0, 2.0, 4.0, 6.0, 8.0)

    timeline = score_and_assign(candidates, grid, _cfg(5.0), scorer)

    assert timeline.total_duration <= 5.0 + 1e-9
    assert abs(timeline.total_duration - sum(s.out_duration for s in timeline.segments)) < 1e-9


def test_final_segment_is_trimmed_to_fit_target():
    candidates = [_candidate(f"c{i}", f"clip_{i}", 10.0) for i in range(3)]
    scorer = StubScorer()
    # Two 2.0s intervals; target 3.0 -> final segment trimmed to 1.0s.
    grid = _grid(0.0, 2.0, 4.0)

    timeline = score_and_assign(candidates, grid, _cfg(3.0), scorer)

    assert abs(timeline.total_duration - 3.0) < 1e-9
    assert abs(timeline.segments[-1].out_duration - 1.0) < 1e-9


def test_stops_adding_segments_once_target_reached():
    candidates = [_candidate(f"c{i}", f"clip_{i}", 10.0) for i in range(10)]
    scorer = StubScorer()
    grid = _grid(*[float(i) for i in range(11)])  # ten 1.0s intervals

    timeline = score_and_assign(candidates, grid, _cfg(3.0), scorer)

    assert abs(timeline.total_duration - 3.0) < 1e-9
    assert len(timeline.segments) == 3


# --- edge cases ------------------------------------------------------------


def test_empty_candidates_yields_empty_timeline_with_warning():
    scorer = StubScorer()
    grid = _grid(0.0, 2.0, 4.0)

    timeline = score_and_assign([], grid, _cfg(4.0), scorer)

    assert timeline.segments == []
    assert timeline.total_duration == 0.0
    assert timeline.warnings


def test_no_cut_intervals_yields_empty_timeline_with_warning():
    candidates = [_candidate("c0", "clip_0", 10.0)]
    scorer = StubScorer()
    grid = _grid(0.0)  # single cut time -> no interval

    timeline = score_and_assign(candidates, grid, _cfg(4.0), scorer)

    assert timeline.segments == []
    assert timeline.warnings


def test_fewer_intervals_than_target_extends_by_reusing_intervals():
    # Two 1.0s intervals (total grid span 2.0s) but target is 5.0s.
    candidates = [_candidate(f"c{i}", f"clip_{i}", 10.0) for i in range(4)]
    scorer = StubScorer()
    grid = _grid(0.0, 1.0, 2.0)

    timeline = score_and_assign(candidates, grid, _cfg(5.0), scorer)

    # Does not crash; fills toward the target without exceeding it.
    assert timeline.total_duration <= 5.0 + 1e-9
    assert timeline.total_duration > 2.0  # extended beyond the raw grid span


def test_one_request_per_candidate_is_built():
    candidates = [_candidate(f"c{i}", f"clip_{i}", 10.0) for i in range(4)]
    scorer = FakeScorer({})
    grid = _grid(0.0, 2.0)

    score_and_assign(candidates, grid, _cfg(2.0), scorer)

    # One request per (capped) candidate, all unique.
    assert len(scorer.seen_clip_ids) == 4
    assert len(set(scorer.seen_clip_ids)) == 4


# --- unfilled-target warning ------------------------------------------------


def test_unfilled_warning_when_footage_too_short_for_interval():
    """When no candidate is long enough for an interval, _UNFILLED_WARNING is added.

    The single 1.0s candidate cannot cover the 3.0s interval, so _assign places
    nothing and the target duration is left unfilled.
    """
    candidates = [_candidate("short", "clip_a", 1.0)]
    scorer = StubScorer()
    grid = _grid(0.0, 3.0)  # one 3.0s interval

    timeline = score_and_assign(candidates, grid, _cfg(3.0), scorer)

    assert timeline.segments == []
    assert _UNFILLED_WARNING in timeline.warnings


def test_unfilled_warning_when_footage_runs_out_before_target():
    """A short clip fills only part of the target; the remainder stays unfilled.

    The 1.5s candidate covers the first 1.0s interval but no candidate (even
    reused) is long enough for the trailing 5.0s interval, so the timeline
    stops short of the 6.0s target and the unfilled warning is appended.
    """
    candidates = [_candidate("c0", "clip_a", 1.5)]
    scorer = StubScorer()
    grid = _grid(0.0, 1.0, 6.0)  # a 1.0s interval, then a 5.0s interval

    timeline = score_and_assign(candidates, grid, _cfg(6.0), scorer)

    assert timeline.total_duration < 6.0
    assert _UNFILLED_WARNING in timeline.warnings


# --- real ffmpeg frame extraction ------------------------------------------


@pytest.mark.ffmpeg
def test_score_and_assign_extracts_real_frames_with_clip_paths(
    tmp_path, sample_video_path, sample_landscape_path
):
    """With a real clip_paths map, score_and_assign extracts JPEG frames.

    Exercises the real ffmpeg path in _extract_frames (only reached when
    clip_paths is non-None): asserts a valid Timeline is produced and that
    frame JPEGs were written under the job's work dir.
    """
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    cfg = JobConfig(
        job_id="job_frames",
        video_paths=[str(sample_video_path), str(sample_landscape_path)],
        audio_path="/tmp/a.mp3",
        target_duration=4.0,
        work_dir=str(work_dir),
        output_dir=str(tmp_path / "out"),
    )
    candidates = [
        _candidate("cand_a", "clip_a", duration=2.0, start=0.5),
        _candidate("cand_b", "clip_b", duration=2.0, start=1.0),
    ]
    clip_paths = {
        "clip_a": str(sample_video_path),
        "clip_b": str(sample_landscape_path),
    }
    grid = _grid(0.0, 2.0, 4.0)  # two 2.0s intervals

    timeline = score_and_assign(
        candidates, grid, cfg, StubScorer(), clip_paths=clip_paths
    )

    assert isinstance(timeline, Timeline)
    assert len(timeline.segments) == 2

    # Frame JPEGs were written under work_dir/frames/{candidate_id}/.
    frames_root = work_dir / "frames"
    assert frames_root.is_dir()
    jpegs = list(frames_root.rglob("*.jpg"))
    assert jpegs, "expected extracted frame JPEGs under the work dir"
    for jpeg in jpegs:
        assert jpeg.stat().st_size > 0
    # One subdirectory per scored candidate.
    assert {p.name for p in frames_root.iterdir() if p.is_dir()} == {
        "cand_a",
        "cand_b",
    }
