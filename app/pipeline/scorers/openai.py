"""OpenAIScorer — a VisionScorer backed by the OpenAI multimodal chat API.

For each clip it sends a single chat completion containing the clip's 1-3
frames (base64 data URLs) and asks the model to rate visual interest 0-100.
The reply is parsed and normalized into [0, 1]. Any per-clip failure (API
error or unparseable reply) falls back to a neutral 0.5 so one bad clip never
aborts the batch.
"""
from __future__ import annotations

import base64
import os
import re

from app.pipeline.dto import ClipScoreRequest
from app.pipeline.scorers.base import VisionScorer

_MODEL = "gpt-4o-mini"
_NEUTRAL_SCORE = 0.5
_PROMPT = (
    "Rate the visual interest of this video clip from 0 to 100, where 0 is "
    "dull and 100 is highly engaging. Reply with only the integer."
)
_RATING_RE = re.compile(r"-?\d+")


class OpenAIScorer(VisionScorer):
    """Scores clips by asking an OpenAI vision model to rate them 0-100."""

    def __init__(self, api_key: str | None = None, client=None) -> None:
        """Build a scorer.

        `client` is an injection seam for tests; when omitted a real OpenAI
        client is constructed lazily from the provided (or env) API key.
        """
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._client = client

    @property
    def client(self):
        """The OpenAI client, constructed on first use."""
        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(api_key=self._api_key)
        return self._client

    def score_clips(self, requests: list[ClipScoreRequest]) -> dict[str, float]:
        return {req.clip_id: self._score_one(req) for req in requests}

    def _score_one(self, request: ClipScoreRequest) -> float:
        """Score a single clip, falling back to neutral on any failure."""
        try:
            response = self.client.chat.completions.create(
                model=_MODEL,
                messages=[{"role": "user", "content": self._content(request)}],
            )
            text = response.choices[0].message.content
            return self._parse_rating(text)
        except Exception:
            return _NEUTRAL_SCORE

    @staticmethod
    def _content(request: ClipScoreRequest) -> list[dict]:
        """Build the multimodal message content: prompt text + frame images."""
        content: list[dict] = [{"type": "text", "text": _PROMPT}]
        for frame_path in request.frame_paths:
            data_url = f"data:image/jpeg;base64,{OpenAIScorer._encode_image(frame_path)}"
            content.append({"type": "image_url", "image_url": {"url": data_url}})
        return content

    @staticmethod
    def _encode_image(frame_path: str) -> str:
        """Read a frame file and return its base64-encoded contents."""
        with open(frame_path, "rb") as handle:
            return base64.b64encode(handle.read()).decode("ascii")

    @staticmethod
    def _parse_rating(text: str) -> float:
        """Parse a 0-100 rating from model text and clamp it into [0, 1]."""
        match = _RATING_RE.search(text or "")
        if match is None:
            return _NEUTRAL_SCORE
        rating = int(match.group()) / 100.0
        return max(0.0, min(1.0, rating))
