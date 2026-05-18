---
name: project-test-setup
description: Test framework, commands, and coverage structure for the beat-synced video editor
metadata:
  type: project
---

Python backend uses pytest (128 tests). Frontend uses plain Node assert (24 tests, no framework).

**Test commands:**
- Backend: `source .venv/bin/activate && pytest -v` (run from /Users/Satoshi/go/src/github.com/jjtny1/edit)
- Frontend: `node tests/test_frontend.js`
- FFmpeg integration tests are marked `@pytest.mark.ffmpeg` but NOT skip-filtered by default — they run in every `pytest` invocation.

**Test files:**
- tests/test_api.py — REST API contract (no real pipeline; job_runner.submit monkeypatched)
- tests/test_runner.py — Orchestration (all 5 stages monkeypatched with fakes)
- tests/test_ingest.py — Real ffprobe against fixture media
- tests/test_beats.py — Real librosa against fixture audio
- tests/test_candidates.py — Pure Python, no I/O
- tests/test_score.py — Pure Python with FakeScorer; no frame extraction
- tests/test_assemble.py — Pure filter unit tests + 2 real-ffmpeg integration tests
- tests/test_scorers.py — Stub and mocked OpenAI scorer
- tests/test_db.py — Real SQLite via tmp_path
- tests/test_config.py, test_dto.py — Pure unit

**Known gap:** No true end-to-end test exists (POST /jobs → real pipeline → downloadable mp4). The DESIGN.md test strategy calls for one. See [[e2e-gap]].

**Fixtures:** tests/fixtures/ contains sample_video.mp4 (5s, 320x240), sample_landscape.mp4 (5s, 640x360), sample_audio.mp3 (10s, 120 BPM metronome). All suitable for a real e2e test.
