---
name: project-edit-overview
description: Structure and known smells of the beat-synced video editor (app/ + web/)
metadata:
  type: project
---

Local-first FastAPI + vanilla-JS beat-synced video editor. Pipeline: ingest -> beats -> candidates -> score -> assemble. Built by 11 parallel agents (WS-0..WS-10) against docs/DESIGN.md.

**Why:** Parallel authorship means cross-module duplication and inconsistent conventions are the expected defect class, not logic bugs.

**How to apply:** When reviewing this repo, prioritize cross-module duplication:
- `Settings()` is re-instantiated per-call in routes.py, runner.py, scorers/__init__.py instead of importing the `settings` singleton from app/config.py. The dataclass is `frozen=True` with env-read `default_factory` fields — fresh instances are functionally equivalent but the singleton exists and is the intended API. Recommend importing `settings` except where tests need a fresh snapshot (then inject).
- subprocess+ffprobe/ffmpeg helpers (`_run_ffmpeg`, `_probe`, frame extraction in score.py) are independently re-implemented in ingest.py, score.py, assemble.py. No shared `app/pipeline/ffmpeg.py`.
- Per-module exception classes (IngestError, AssembleError, _ValidationError); beats.py uses bare RuntimeError instead. No common pipeline base exception.
