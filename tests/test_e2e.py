"""End-to-end happy-path test for the beat-synced video editor.

Unlike ``test_api.py`` (HTTP only, runner stubbed) and ``test_runner.py``
(orchestration only, every pipeline stage faked), this test wires the WHOLE
system together: a real ``POST /jobs`` upload, the REAL five-stage pipeline
(``ingest -> beats -> candidates -> score -> assemble``) shelling out to real
ffmpeg/ffprobe/librosa with the offline ``StubScorer``, and a real
``GET /jobs/{id}/output`` download — then probes the produced mp4.

The pipeline is run synchronously via ``runner.run_job`` (rather than the
background executor) so the terminal state is observable deterministically.
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
import app.jobs.runner as runner

_FFPROBE = shutil.which("ffprobe") or "ffprobe"


def _probe(path) -> dict:
    """Return ffprobe's JSON metadata for ``path``."""
    completed = subprocess.run(
        [
            _FFPROBE,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_full_pipeline_produces_vertical_reel(
    tmp_storage,
    monkeypatch,
    sample_video_path,
    sample_landscape_path,
    sample_audio_path,
):
    """A real upload, run through the real pipeline, yields a 1080x1920 mp4.

    Steps mirror the frozen REST contract end to end:
      1. POST /jobs with the real fixture bytes -> 201 + job id.
      2. Run the real pipeline synchronously (StubScorer, no OPENAI_API_KEY).
      3. Job reaches a terminal status; assert it is ``done`` (surfacing the
         persisted ``error`` if it failed, so a regression is debuggable).
      4. GET /jobs/{id} -> status done, progress 1.0, output_url set.
      5. GET /jobs/{id}/output -> 200, video/mp4, non-empty body.
      6. ffprobe the downloaded mp4: exactly 1080x1920, has audio, ~5s.
    """
    # Force the offline StubScorer path: no OpenAI key in the environment.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    # The pipeline runs in-process here, so stub the background executor to a
    # no-op; run_job is invoked synchronously below for a deterministic result.
    import app.api.routes as routes

    monkeypatch.setattr(routes.job_runner, "submit", lambda job_id, db_path=None: None)

    from app.main import create_app

    app = create_app()
    with TestClient(app) as client:
        # --- 1. POST /jobs with the real fixture bytes ----------------------
        files = [
            ("videos", ("sample_video.mp4", io.BytesIO(sample_video_path.read_bytes()), "video/mp4")),
            ("videos", ("sample_landscape.mp4", io.BytesIO(sample_landscape_path.read_bytes()), "video/mp4")),
            ("audio", ("sample_audio.mp3", io.BytesIO(sample_audio_path.read_bytes()), "audio/mpeg")),
        ]
        resp = client.post(
            "/jobs",
            files=files,
            data={"target_duration": "5.0", "beat_cadence": "2"},
        )
        assert resp.status_code == 201, resp.text
        job_id = resp.json()["id"]
        assert job_id

        # --- 2-3. Run the REAL pipeline; assert it ends ``done`` ------------
        settings = Settings()
        db_path = str(settings.db_path)
        runner.run_job(job_id, db_path=db_path)

        status_resp = client.get(f"/jobs/{job_id}")
        assert status_resp.status_code == 200
        status = status_resp.json()
        assert status["status"] == "done", (
            f"pipeline did not finish cleanly: status={status['status']!r} "
            f"stage={status['stage']!r} error={status['error']!r}"
        )

        # --- 4. GET /jobs/{id} terminal payload ----------------------------
        assert status["progress"] == 1.0
        assert status["output_url"] == f"/jobs/{job_id}/output"

        # --- 5. GET /jobs/{id}/output --------------------------------------
        output_resp = client.get(f"/jobs/{job_id}/output")
        assert output_resp.status_code == 200
        assert output_resp.headers["content-type"] == "video/mp4"
        assert len(output_resp.content) > 0

    # --- 6. ffprobe the downloaded mp4 -------------------------------------
    out_path = tmp_storage.parent / "downloaded_reel.mp4"
    out_path.write_bytes(output_resp.content)

    meta = _probe(out_path)
    video_streams = [s for s in meta["streams"] if s.get("codec_type") == "video"]
    audio_streams = [s for s in meta["streams"] if s.get("codec_type") == "audio"]

    assert len(video_streams) == 1
    assert (video_streams[0]["width"], video_streams[0]["height"]) == (1080, 1920)
    assert len(audio_streams) == 1

    duration = float(meta["format"]["duration"])
    assert duration == pytest.approx(5.0, abs=0.7)
