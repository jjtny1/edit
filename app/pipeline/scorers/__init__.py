"""Vision scoring backends and the factory that selects one.

`get_scorer` picks the OpenAIScorer when an API key is available (explicit
override or `OPENAI_API_KEY` via settings) and otherwise the offline StubScorer.
"""
from __future__ import annotations

from app.config import settings
from app.pipeline.scorers.base import VisionScorer
from app.pipeline.scorers.openai import OpenAIScorer
from app.pipeline.scorers.stub import StubScorer

__all__ = ["VisionScorer", "StubScorer", "OpenAIScorer", "get_scorer"]


def get_scorer(api_key: str | None = None) -> VisionScorer:
    """Return the appropriate VisionScorer for the current configuration.

    An explicit `api_key` wins; otherwise the OpenAI key is read from the
    `settings` singleton. When neither is set, the offline StubScorer is
    returned.
    """
    key = api_key or settings.openai_api_key
    if key:
        return OpenAIScorer(api_key=key)
    return StubScorer()
