---
name: project-environment
description: Build/test environment for the beat-synced video editor project (edit/)
metadata:
  type: project
---

The `edit/` repo is a beat-synced vertical video editor (FastAPI + librosa + ffmpeg).
Architecture and the 11 workstreams are in `docs/DESIGN.md`.

**Why:** WS-0 (foundations) is built; Waves 1-4 build on the frozen DTOs in
`app/pipeline/dto.py` and the REST contract in DESIGN.md.

**How to apply:**
- Test runner: `.venv/bin/pytest` from repo root. A `.venv` virtualenv holds all deps.
- Python is 3.9.6 — `dto.py` and `config.py` rely on `from __future__ import annotations`
  for `list[str]` / `str | None` syntax. Keep that import in any new module using PEP 604/585 generics.
- `ffmpeg` / `ffprobe` are at `/opt/homebrew/bin` (installed via `brew install ffmpeg`).
- Tiny offline test media lives in `tests/fixtures/`: `sample_video.mp4` (5s 320x240),
  `sample_landscape.mp4` (5s 640x360), `sample_audio.mp3` (10s, 120 BPM metronome clicks).
- `tests/conftest.py` provides `tmp_storage` (sets `EDIT_STORAGE_ROOT`) plus
  `sample_video_path` / `sample_landscape_path` / `sample_audio_path` fixtures.
- `Settings` (`app/config.py`) is a frozen dataclass; storage root overridable via
  `EDIT_STORAGE_ROOT` env var. Construct a fresh `Settings()` after setting the env var.
- WS-8 done: `app/jobs/runner.py` has `run_job(job_id, db_path=None)` (catches all
  stage exceptions, never raises) and `JobRunner` (single-worker ThreadPoolExecutor)
  plus a module-level `job_runner` singleton for WS-9 to import. sqlite3 connections
  are per-thread, so `run_job` opens its own connection on the worker thread.
- Orchestration tests monkeypatch the five stage functions imported into
  `runner.py` (`runner.ingest`, `runner.detect_beats`, etc.) with fast fakes.
- WS-9 done: `app/api/routes.py` (APIRouter), `app/api/schemas.py` (Pydantic v2
  response models), `app/main.py` (`create_app()` + module-level `app`). FastAPI
  0.128 / Pydantic 2.13. CORS uses `allow_origin_regex` for localhost:*.
  Routes construct a fresh `Settings()` per request so the `tmp_storage` env
  override is picked up (the module-level `settings` snapshot would not be).
  `app/api/routes.py` exposes `MAX_FILE_SIZE_BYTES` as a module constant so API
  tests can lower the upload cap via monkeypatch. API tests monkeypatch
  `routes.job_runner.submit` with a no-op so `POST /jobs` never runs the pipeline.
- Pytest markers (`pytest.ini`): `ffmpeg` (shells out to real ffmpeg/ffprobe)
  and `slow` (full-pipeline e2e). `conftest.py` has a
  `pytest_collection_modifyitems` hook that auto-skips `ffmpeg`-marked tests
  when ffmpeg/ffprobe are absent from PATH — so any new ffmpeg-dependent test
  must carry `@pytest.mark.ffmpeg` to stay portable.
- `tests/test_e2e.py` is the true end-to-end test: real `POST /jobs` upload +
  real pipeline via `runner.run_job(job_id, db_path=...)` synchronously +
  real `GET /output`, then ffprobes the 1080x1920 mp4. Verified the whole
  system wires together and produces a valid reel.
