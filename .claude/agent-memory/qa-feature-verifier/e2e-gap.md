---
name: e2e-gap
description: Missing true end-to-end test - the single most important coverage gap in the project
metadata:
  type: project
---

No end-to-end test exists that exercises the full path: POST /jobs (real files) → run_job with real pipeline stages → verify downloadable reel.mp4 is produced.

**Why it matters:** test_api.py stubs out job_runner.submit; test_runner.py monkeypatches all 5 pipeline stages. No single test exercises the complete real path. A wiring bug between runner and a real pipeline stage would go undetected.

**How to apply:** If an e2e test is requested or a gap filing is needed, this is the top priority. Fixtures already exist (sample_video.mp4, sample_audio.mp3). The test would: POST /jobs with real fixture bytes, call runner.run_job(job_id) directly (or let the thread finish), then assert the output mp4 exists and is valid via ffprobe. A target_duration of 5.0 with a metronome audio at 120 BPM would keep the test fast (< 30s).

**Links:** [[project-test-setup]]
