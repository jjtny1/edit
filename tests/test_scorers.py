"""Tests for the VisionScorer ABC, StubScorer, OpenAIScorer, and factory (WS-5).

All tests run fully offline: the OpenAI client is mocked, never called over the
network.
"""
from __future__ import annotations

from unittest import mock

import pytest

from app.config import Settings
from app.pipeline.dto import ClipScoreRequest
from app.pipeline.scorers import get_scorer
from app.pipeline.scorers.base import VisionScorer
from app.pipeline.scorers.openai import OpenAIScorer
from app.pipeline.scorers.stub import StubScorer


# --- VisionScorer ABC ------------------------------------------------------

def test_vision_scorer_cannot_be_instantiated():
    with pytest.raises(TypeError):
        VisionScorer()  # abstract


def test_concrete_scorers_are_vision_scorers():
    assert isinstance(StubScorer(), VisionScorer)
    assert isinstance(OpenAIScorer(api_key="sk-test"), VisionScorer)


# --- StubScorer ------------------------------------------------------------

def _requests():
    return [
        ClipScoreRequest(clip_id="clip-a", frame_paths=["/f0.jpg"]),
        ClipScoreRequest(clip_id="clip-b", frame_paths=["/f0.jpg", "/f1.jpg"]),
        ClipScoreRequest(clip_id="clip-c", frame_paths=[]),
    ]


def test_stub_scorer_covers_every_request():
    scores = StubScorer().score_clips(_requests())
    assert set(scores) == {"clip-a", "clip-b", "clip-c"}


def test_stub_scorer_scores_are_in_unit_range():
    scores = StubScorer().score_clips(_requests())
    for value in scores.values():
        assert 0.0 <= value <= 1.0


def test_stub_scorer_is_deterministic():
    scorer = StubScorer()
    first = scorer.score_clips(_requests())
    second = scorer.score_clips(_requests())
    assert first == second


def test_stub_scorer_score_depends_on_request():
    scorer = StubScorer()
    a = scorer.score_clips([ClipScoreRequest(clip_id="x", frame_paths=["/f.jpg"])])
    b = scorer.score_clips([ClipScoreRequest(clip_id="y", frame_paths=["/f.jpg"])])
    assert a["x"] != b["y"]


def test_stub_scorer_handles_empty_batch():
    assert StubScorer().score_clips([]) == {}


# --- OpenAIScorer ----------------------------------------------------------

def _mock_client_returning(ratings):
    """Build a mock OpenAI client whose completions return the given ratings.

    `ratings` is a list: one entry per expected call. An entry that is an
    Exception is raised on that call; otherwise it is the text rating.
    """
    client = mock.MagicMock()
    calls = []

    def _create(**kwargs):
        rating = ratings[len(calls)]
        calls.append(kwargs)
        if isinstance(rating, Exception):
            raise rating
        response = mock.MagicMock()
        response.choices = [mock.MagicMock()]
        response.choices[0].message.content = rating
        return response

    client.chat.completions.create.side_effect = _create
    client._calls = calls
    return client


def test_openai_scorer_sends_one_request_per_clip():
    client = _mock_client_returning(["80", "40"])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    with mock.patch.object(OpenAIScorer, "_encode_image", return_value="DATA"):
        scorer.score_clips([
            ClipScoreRequest(clip_id="a", frame_paths=["/f0.jpg"]),
            ClipScoreRequest(clip_id="b", frame_paths=["/f0.jpg", "/f1.jpg"]),
        ])
    assert client.chat.completions.create.call_count == 2


def test_openai_scorer_sends_expected_image_count():
    client = _mock_client_returning(["50", "50"])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    with mock.patch.object(OpenAIScorer, "_encode_image", return_value="DATA"):
        scorer.score_clips([
            ClipScoreRequest(clip_id="a", frame_paths=["/f0.jpg"]),
            ClipScoreRequest(clip_id="b", frame_paths=["/f0.jpg", "/f1.jpg", "/f2.jpg"]),
        ])

    def _image_count(kwargs):
        content = kwargs["messages"][0]["content"]
        return sum(1 for part in content if part.get("type") == "image_url")

    assert _image_count(client._calls[0]) == 1
    assert _image_count(client._calls[1]) == 3


def test_openai_scorer_parses_and_normalizes_rating():
    client = _mock_client_returning(["75"])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    with mock.patch.object(OpenAIScorer, "_encode_image", return_value="DATA"):
        scores = scorer.score_clips([
            ClipScoreRequest(clip_id="a", frame_paths=["/f0.jpg"]),
        ])
    assert scores["a"] == pytest.approx(0.75)


def test_openai_scorer_clamps_out_of_range_ratings():
    client = _mock_client_returning(["250", "-30"])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    with mock.patch.object(OpenAIScorer, "_encode_image", return_value="DATA"):
        scores = scorer.score_clips([
            ClipScoreRequest(clip_id="hi", frame_paths=["/f0.jpg"]),
            ClipScoreRequest(clip_id="lo", frame_paths=["/f0.jpg"]),
        ])
    assert scores["hi"] == 1.0
    assert scores["lo"] == 0.0


def test_openai_scorer_falls_back_to_neutral_on_api_error():
    client = _mock_client_returning([RuntimeError("api down"), "90"])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    with mock.patch.object(OpenAIScorer, "_encode_image", return_value="DATA"):
        scores = scorer.score_clips([
            ClipScoreRequest(clip_id="boom", frame_paths=["/f0.jpg"]),
            ClipScoreRequest(clip_id="ok", frame_paths=["/f0.jpg"]),
        ])
    assert scores["boom"] == 0.5
    assert scores["ok"] == pytest.approx(0.9)


def test_openai_scorer_falls_back_on_unparseable_rating():
    client = _mock_client_returning(["not a number"])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    with mock.patch.object(OpenAIScorer, "_encode_image", return_value="DATA"):
        scores = scorer.score_clips([
            ClipScoreRequest(clip_id="weird", frame_paths=["/f0.jpg"]),
        ])
    assert scores["weird"] == 0.5


def test_openai_scorer_handles_empty_batch():
    client = _mock_client_returning([])
    scorer = OpenAIScorer(api_key="sk-test", client=client)
    assert scorer.score_clips([]) == {}


# --- factory ---------------------------------------------------------------

def test_get_scorer_returns_stub_when_no_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(get_scorer(), StubScorer)


def test_get_scorer_returns_openai_when_env_key_set(monkeypatch):
    # The `settings` singleton is frozen at import time, so patch the module's
    # `settings` reference with a snapshot that carries the key.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-from-env")
    monkeypatch.setattr("app.pipeline.scorers.settings", Settings())
    assert isinstance(get_scorer(), OpenAIScorer)


def test_get_scorer_honors_explicit_key_override(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    scorer = get_scorer(api_key="sk-explicit")
    assert isinstance(scorer, OpenAIScorer)
