"""Score + assignment stage (WS-6).

Scores clip candidates for visual interest, then greedily assigns the
best-scoring unused candidate to each beat-cut interval, trimming each to the
exact interval length. When the distinct candidate pool is exhausted before the
target duration is met, candidates are reused with a non-fatal warning. The
resulting timeline is truncated to ``target_duration``.

Only frame extraction shells out to ``ffmpeg``; everything else is pure Python.
Frame extraction is isolated in ``_extract_frames`` so unit tests can skip it
by passing no ``clip_paths``.
"""
from __future__ import annotations

import os

from app.pipeline.ffmpeg import FFMPEG, run, safe_path
from app.pipeline.dto import (
    BeatGrid,
    ClipCandidate,
    ClipScoreRequest,
    JobConfig,
    Timeline,
    TimelineSegment,
)
from app.pipeline.scorers.base import VisionScorer

# Cap on candidates handed to the (potentially paid) scorer. Excess candidates
# are kept usable but receive a neutral score instead of a scorer call.
MAX_SCORED_CANDIDATES = 60

# Score assigned to un-scored (capped-out) candidates.
NEUTRAL_SCORE = 0.5

# Number of frames sampled per candidate for the scorer.
FRAMES_PER_CANDIDATE = 3

# Floating-point slack when comparing durations.
_EPS = 1e-9

_REUSE_WARNING = (
    "Not enough distinct footage; clips were reused to fill the target duration."
)
_NO_CANDIDATES_WARNING = "No clip candidates available; timeline is empty."
_NO_INTERVALS_WARNING = "No beat-cut intervals available; timeline is empty."
_UNFILLED_WARNING = "Could not fill the full target duration from available footage."


def score_and_assign(
    candidates: list[ClipCandidate],
    grid: BeatGrid,
    cfg: JobConfig,
    scorer: VisionScorer,
    clip_paths: dict[str, str] | None = None,
) -> Timeline:
    """Score candidates and assign them to beat intervals, producing a Timeline.

    Args:
        candidates: uniform candidate slices from the candidate stage.
        grid: beat grid whose consecutive ``cut_times`` form the cut intervals.
        cfg: job config; ``target_duration`` bounds the timeline length.
        scorer: vision scorer; called once with a batch of requests.
        clip_paths: optional ``source_clip_id -> file path`` map. When provided,
            real frames are extracted; otherwise requests carry empty frame
            lists (sufficient for offline/stub scoring).

    Returns:
        A ``Timeline`` whose segment ``out_duration``s sum to ``total_duration``
        and never exceed ``cfg.target_duration``, plus any non-fatal warnings.
    """
    warnings: list[str] = []

    if not candidates:
        return Timeline(segments=[], total_duration=0.0, warnings=[_NO_CANDIDATES_WARNING])

    intervals = _cut_intervals(grid)
    if not intervals:
        return Timeline(segments=[], total_duration=0.0, warnings=[_NO_INTERVALS_WARNING])

    scores = _score_candidates(candidates, cfg, scorer, clip_paths)

    # Candidates ranked best-first; ties broken by candidate_id for determinism.
    ranked = sorted(
        candidates, key=lambda c: (-scores[c.candidate_id], c.candidate_id)
    )

    segments, reused, unfilled = _assign(ranked, intervals, cfg.target_duration)

    if reused:
        warnings.append(_REUSE_WARNING)
    if unfilled:
        warnings.append(_UNFILLED_WARNING)

    total = sum(s.out_duration for s in segments)
    return Timeline(segments=segments, total_duration=total, warnings=warnings)


def _cut_intervals(grid: BeatGrid) -> list[float]:
    """Return the length of each consecutive pair of ``cut_times``."""
    cuts = grid.cut_times
    return [
        cuts[i + 1] - cuts[i]
        for i in range(len(cuts) - 1)
        if cuts[i + 1] - cuts[i] > _EPS
    ]


def _score_candidates(
    candidates: list[ClipCandidate],
    cfg: JobConfig,
    scorer: VisionScorer,
    clip_paths: dict[str, str] | None,
) -> dict[str, float]:
    """Score up to ``MAX_SCORED_CANDIDATES`` candidates; cap excess to neutral.

    Builds exactly one ``ClipScoreRequest`` per scored candidate and calls the
    scorer once with the whole batch.
    """
    scored = candidates[:MAX_SCORED_CANDIDATES]
    excess = candidates[MAX_SCORED_CANDIDATES:]

    requests = [
        ClipScoreRequest(
            clip_id=c.candidate_id,
            frame_paths=_extract_frames(c, cfg, clip_paths),
        )
        for c in scored
    ]
    result = scorer.score_clips(requests) if requests else {}

    scores: dict[str, float] = {
        c.candidate_id: float(result.get(c.candidate_id, NEUTRAL_SCORE))
        for c in scored
    }
    for c in excess:
        scores[c.candidate_id] = NEUTRAL_SCORE
    return scores


def _extract_frames(
    candidate: ClipCandidate,
    cfg: JobConfig,
    clip_paths: dict[str, str] | None,
) -> list[str]:
    """Extract up to ``FRAMES_PER_CANDIDATE`` frames from a candidate's window.

    Returns the written frame paths. When the source clip path is unknown
    (no ``clip_paths`` entry), returns an empty list — the stub scorer does not
    need real frames, which keeps this stage unit-testable without media.
    """
    if not clip_paths:
        return []
    source_path = clip_paths.get(candidate.source_clip_id)
    if not source_path:
        return []

    out_dir = os.path.join(cfg.work_dir, "frames", candidate.candidate_id)
    os.makedirs(out_dir, exist_ok=True)

    # Sample frames evenly inside [start, start + duration].
    n = max(1, min(FRAMES_PER_CANDIDATE, int(candidate.duration) + 1))
    paths: list[str] = []
    for i in range(n):
        offset = candidate.start + candidate.duration * (i + 0.5) / n
        frame_path = os.path.join(out_dir, f"frame_{i:02d}.jpg")
        run(
            FFMPEG,
            [
                "-y", "-loglevel", "error",
                "-ss", f"{offset:.3f}", "-i", safe_path(source_path),
                "-frames:v", "1", safe_path(frame_path),
            ],
            context=f"extract frame for {candidate.candidate_id}",
        )
        paths.append(frame_path)
    return paths


def _assign(
    ranked: list[ClipCandidate],
    intervals: list[float],
    target_duration: float,
) -> tuple[list[TimelineSegment], bool, bool]:
    """Greedily place candidates into intervals up to ``target_duration``.

    Returns ``(segments, reused, unfilled)`` where ``reused`` is True if any
    candidate had to be placed more than once, and ``unfilled`` is True if the
    target duration could not be reached from available footage.
    """
    segments: list[TimelineSegment] = []
    used: set[str] = set()
    placed = 0.0
    reused = False
    interval_idx = 0

    # Loop intervals, cycling back to the first when the grid is shorter than
    # the target, so a short grid still fills toward the target.
    while placed < target_duration - _EPS:
        if interval_idx >= len(intervals):
            interval_idx = 0
        length = intervals[interval_idx]
        interval_idx += 1

        out_duration = min(length, target_duration - placed)

        pick = _best_fitting(ranked, used, length)
        if pick is None:
            # No unused candidate fits; allow reuse before giving up.
            pick = _best_fitting(ranked, set(), length)
            if pick is None:
                # Not even a reused candidate fits this interval.
                break
            used.clear()
            reused = True

        if pick.candidate_id in used:
            reused = True
        used.add(pick.candidate_id)

        segments.append(
            TimelineSegment(
                source_clip_id=pick.source_clip_id,
                source_start=pick.start,
                out_duration=out_duration,
            )
        )
        placed += out_duration

        # Once every candidate is used, reset the pool to permit reuse.
        if len(used) == len(ranked) and placed < target_duration - _EPS:
            used.clear()
            reused = True

    unfilled = placed < target_duration - _EPS
    return segments, reused, unfilled


def _best_fitting(
    ranked: list[ClipCandidate],
    used: set[str],
    length: float,
) -> ClipCandidate | None:
    """Return the highest-ranked unused candidate long enough to cover ``length``."""
    for candidate in ranked:
        if candidate.candidate_id in used:
            continue
        if candidate.duration >= length - _EPS:
            return candidate
    return None
