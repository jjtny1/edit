"""Tests for the candidate generation stage (WS-4)."""
from __future__ import annotations

from app.pipeline.candidates import (
    CANDIDATE_WINDOW_SEC,
    MIN_CANDIDATE_SEC,
    generate_candidates,
)
from app.pipeline.dto import ClipCandidate, IngestResult, SourceClip


def _clip(clip_id: str, duration: float) -> SourceClip:
    """Build a minimal SourceClip with the given id and duration."""
    return SourceClip(
        clip_id=clip_id,
        path=f"/tmp/{clip_id}.mp4",
        duration=duration,
        width=1920,
        height=1080,
    )


def _ingest(*clips: SourceClip) -> IngestResult:
    """Build a minimal IngestResult around the given source clips."""
    return IngestResult(
        audio_path="/tmp/audio.mp3", audio_duration=30.0, clips=list(clips)
    )


def test_module_constants_are_sane():
    assert CANDIDATE_WINDOW_SEC == 2.0
    assert 0.0 < MIN_CANDIDATE_SEC < CANDIDATE_WINDOW_SEC


def test_evenly_divisible_clip_yields_uniform_windows():
    candidates = generate_candidates(_ingest(_clip("clip_a", 10.0)))

    assert len(candidates) == 5
    assert [c.start for c in candidates] == [0.0, 2.0, 4.0, 6.0, 8.0]
    assert all(c.duration == 2.0 for c in candidates)
    assert all(isinstance(c, ClipCandidate) for c in candidates)


def test_candidate_ids_globally_unique_and_source_ids_match():
    candidates = generate_candidates(
        _ingest(_clip("clip_a", 6.0), _clip("clip_b", 4.0))
    )

    ids = [c.candidate_id for c in candidates]
    assert len(ids) == len(set(ids))  # globally unique

    by_source = {}
    for c in candidates:
        by_source.setdefault(c.source_clip_id, []).append(c)
    assert set(by_source) == {"clip_a", "clip_b"}
    assert len(by_source["clip_a"]) == 3
    assert len(by_source["clip_b"]) == 2


def test_no_candidate_exceeds_its_source_duration():
    durations = [10.0, 1.0, 7.3, 2.0, 0.6, 13.49]
    clips = [_clip(f"clip_{i}", d) for i, d in enumerate(durations)]
    by_id = {c.clip_id: c.duration for c in clips}

    candidates = generate_candidates(_ingest(*clips))

    for c in candidates:
        assert c.start + c.duration <= by_id[c.source_clip_id] + 1e-9


def test_very_short_clip_still_yields_at_least_one_candidate():
    candidates = generate_candidates(_ingest(_clip("clip_short", 1.0)))

    assert len(candidates) >= 1
    assert candidates[0].source_clip_id == "clip_short"
    assert candidates[0].start == 0.0
    assert candidates[0].duration == 1.0


def test_tiny_trailing_remainder_is_dropped():
    # 4.3s: windows 0-2, 2-4, then a 0.3s remainder < MIN_CANDIDATE_SEC -> dropped.
    candidates = generate_candidates(_ingest(_clip("clip_x", 4.3)))

    assert len(candidates) == 2
    assert [c.start for c in candidates] == [0.0, 2.0]
    assert all(c.duration == 2.0 for c in candidates)


def test_reasonable_trailing_remainder_is_kept_and_clamped():
    # 5.0s: windows 0-2, 2-4, then a 1.0s remainder >= MIN_CANDIDATE_SEC -> kept.
    candidates = generate_candidates(_ingest(_clip("clip_y", 5.0)))

    assert len(candidates) == 3
    assert [c.start for c in candidates] == [0.0, 2.0, 4.0]
    assert candidates[-1].duration == 1.0
    assert candidates[-1].start + candidates[-1].duration == 5.0


def test_empty_ingest_yields_empty_list():
    assert generate_candidates(_ingest()) == []
