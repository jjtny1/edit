"""The VisionScorer abstract base class — the seam for clip scoring backends.

Concrete scorers (StubScorer, OpenAIScorer) implement `score_clips`. Keeping
this an ABC lets the pipeline swap backends without touching stage code, and
leaves room for future providers (e.g. Gemini) without an interface change.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.pipeline.dto import ClipScoreRequest


class VisionScorer(ABC):
    """Scores clips for visual interest given frames extracted from each clip."""

    @abstractmethod
    def score_clips(self, requests: list[ClipScoreRequest]) -> dict[str, float]:
        """Map each request's clip_id to a visual-interest score in [0, 1].

        One multi-image call per clip. Implementations must return an entry for
        every requested clip_id.
        """
        raise NotImplementedError
