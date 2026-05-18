"""StubScorer — the default, fully offline VisionScorer.

Produces a deterministic score per clip derived from a hash of the clip_id and
its frame count, mapped into [0, 1]. The same request always yields the same
score, so pipeline tests and offline runs are reproducible.
"""
from __future__ import annotations

import hashlib

from app.pipeline.dto import ClipScoreRequest
from app.pipeline.scorers.base import VisionScorer

# Hashing into a fixed-width bucket space keeps the mapping stable across runs.
_BUCKETS = 10_000


class StubScorer(VisionScorer):
    """A deterministic, network-free scorer for offline use and testing."""

    def score_clips(self, requests: list[ClipScoreRequest]) -> dict[str, float]:
        return {req.clip_id: self._score(req) for req in requests}

    @staticmethod
    def _score(request: ClipScoreRequest) -> float:
        """Derive a stable [0, 1] score from the request's identity."""
        seed = f"{request.clip_id}:{len(request.frame_paths)}".encode("utf-8")
        digest = hashlib.sha256(seed).hexdigest()
        return (int(digest, 16) % _BUCKETS) / (_BUCKETS - 1)
