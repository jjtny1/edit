"""Candidate generation stage (WS-4).

Slices each ingested source clip into uniform fixed-interval candidate windows.
Pure Python: no ffmpeg, no I/O.
"""
from __future__ import annotations

from app.pipeline.dto import ClipCandidate, IngestResult

# Length of a full candidate window, in seconds.
CANDIDATE_WINDOW_SEC = 2.0

# A trailing partial window is kept only if it is at least this long.
MIN_CANDIDATE_SEC = 0.5


def generate_candidates(ingest: IngestResult) -> list[ClipCandidate]:
    """Slice every source clip into uniform fixed-interval candidates.

    Each source clip is cut into windows of ``CANDIDATE_WINDOW_SEC``. A trailing
    partial window is included only if it is at least ``MIN_CANDIDATE_SEC`` long;
    otherwise it is dropped. A clip shorter than one full window still yields a
    single candidate covering its whole duration. No candidate's
    ``start + duration`` exceeds its source clip's duration.

    Returns the flat list of candidates across all source clips, each with a
    globally unique, stable ``candidate_id``.
    """
    candidates: list[ClipCandidate] = []
    counter = 0

    for clip in ingest.clips:
        start = 0.0
        while start < clip.duration:
            remaining = clip.duration - start
            duration = min(CANDIDATE_WINDOW_SEC, remaining)

            # Drop a tiny trailing remainder, but never drop the only window
            # of a clip shorter than one full window.
            is_partial = duration < CANDIDATE_WINDOW_SEC
            if is_partial and start > 0.0 and duration < MIN_CANDIDATE_SEC:
                break

            candidates.append(
                ClipCandidate(
                    candidate_id=f"cand_{counter:04d}",
                    source_clip_id=clip.clip_id,
                    start=start,
                    duration=duration,
                )
            )
            counter += 1
            start += CANDIDATE_WINDOW_SEC

    return candidates
