"""Pydantic response models for the REST API (WS-9).

Mirrors the frozen REST contract in docs/DESIGN.md. These models shape only
*responses* — request bodies are multipart form data and are parsed directly
by FastAPI's ``Form``/``File`` parameters in ``routes.py``.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel


class JobCreatedResponse(BaseModel):
    """Body returned by ``POST /jobs`` on success (HTTP 201)."""

    id: str
    status: str


class JobStatusResponse(BaseModel):
    """Body returned by ``GET /jobs/{id}`` (HTTP 200).

    ``output_url`` is ``/jobs/{id}/output`` only when ``status == "done"``,
    otherwise ``None``.
    """

    id: str
    status: str
    stage: Optional[str]
    progress: float
    target_duration: float
    beat_cadence: int
    warnings: List[str]
    error: Optional[str]
    output_url: Optional[str]
