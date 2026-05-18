"""Tests for the job runner / orchestration (WS-8).

These tests exercise ORCHESTRATION, not the real pipeline. Each pipeline stage
imported by ``runner.py`` is monkeypatched with a fast, deterministic fake so
the tests stay offline and never touch ffmpeg/librosa.
"""
from __future__ import annotations

import threading
import time

import pytest

from app.config import Settings
from app.db.jobs import create_job, get_job
from app.db.models import connect, init_db
from app.pipeline.dto import (
    BeatGrid,
    ClipCandidate,
    IngestResult,
    SourceClip,
    Timeline,
    TimelineSegment,
)
import app.jobs.runner as runner


# --- fakes -----------------------------------------------------------------


def _fake_ingest_result() -> IngestResult:
    """A tiny IngestResult with one source clip."""
    return IngestResult(
        audio_path="/tmp/a.mp3",
        audio_duration=10.0,
        clips=[
            SourceClip(
                clip_id="clip_00",
                path="/tmp/v0.mp4",
                duration=5.0,
                width=320,
                height=240,
            )
        ],
    )


def _fake_grid() -> BeatGrid:
    """A tiny BeatGrid with two cut points."""
    return BeatGrid(bpm=120.0, beat_times=[0.0, 0.5, 1.0], cut_times=[0.0, 1.0])


def _fake_candidates() -> list[ClipCandidate]:
    """A single ClipCandidate."""
    return [
        ClipCandidate(
            candidate_id="cand_00",
            source_clip_id="clip_00",
            start=0.0,
            duration=2.0,
        )
    ]


def _fake_timeline(warnings: list[str] | None = None) -> Timeline:
    """A minimal Timeline with one segment."""
    return Timeline(
        segments=[
            TimelineSegment(source_clip_id="clip_00", source_start=0.0, out_duration=1.0)
        ],
        total_duration=1.0,
        warnings=list(warnings or []),
    )


class _Recorder:
    """Patches the five pipeline stages and records call order + arguments."""

    def __init__(self, *, timeline: Timeline | None = None, fail_stage: str | None = None):
        self.timeline = timeline if timeline is not None else _fake_timeline()
        self.fail_stage = fail_stage
        self.calls: list[str] = []
        self.score_clip_paths: dict[str, str] | None = None
        self.assemble_output = "/abs/output/reel.mp4"

    def install(self, monkeypatch):
        """Monkeypatch each stage function on the runner module."""

        def fake_ingest(cfg):
            self.calls.append("ingest")
            if self.fail_stage == "ingest":
                raise RuntimeError("ingest boom")
            return _fake_ingest_result()

        def fake_detect_beats(ingest, cadence):
            self.calls.append("beats")
            if self.fail_stage == "beats":
                raise RuntimeError("beats boom")
            return _fake_grid()

        def fake_generate_candidates(ingest):
            self.calls.append("candidates")
            if self.fail_stage == "candidates":
                raise RuntimeError("candidates boom")
            return _fake_candidates()

        def fake_score_and_assign(candidates, grid, cfg, scorer, clip_paths=None):
            self.calls.append("score")
            self.score_clip_paths = clip_paths
            if self.fail_stage == "score":
                raise RuntimeError("score boom")
            return self.timeline

        def fake_assemble(timeline, ingest, cfg):
            self.calls.append("assemble")
            if self.fail_stage == "assemble":
                raise RuntimeError("assemble boom")
            return self.assemble_output

        monkeypatch.setattr(runner, "ingest", fake_ingest)
        monkeypatch.setattr(runner, "detect_beats", fake_detect_beats)
        monkeypatch.setattr(runner, "generate_candidates", fake_generate_candidates)
        monkeypatch.setattr(runner, "score_and_assign", fake_score_and_assign)
        monkeypatch.setattr(runner, "assemble", fake_assemble)
        return self


# --- fixtures --------------------------------------------------------------


@pytest.fixture
def db_path(tmp_storage):
    """An initialized temp database path inside the isolated storage root."""
    path = tmp_storage / "edit.db"
    init_db(path)
    return str(path)


def _make_job(db_path: str, *, target_duration: float = 10.0, beat_cadence: int = 2) -> str:
    """Create a queued job and return its id."""
    with connect(db_path) as conn:
        return create_job(
            conn,
            target_duration=target_duration,
            beat_cadence=beat_cadence,
            inputs={"videos": ["/tmp/v0.mp4"], "audio": "/tmp/a.mp3"},
        )


# --- stage ordering --------------------------------------------------------


def test_runs_stages_in_order(db_path, monkeypatch):
    """run_job executes the five stages in the DESIGN-locked order."""
    rec = _Recorder().install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)

    assert rec.calls == ["ingest", "beats", "candidates", "score", "assemble"]


def test_stage_and_progress_advance_monotonically(db_path, monkeypatch):
    """Each stage updates `stage` and progress increases monotonically to 1.0."""
    observed: list[tuple[str, float]] = []
    real_update_stage = runner.update_stage

    def spy_update_stage(conn, job_id, stage):
        real_update_stage(conn, job_id, stage)
        row = get_job(conn, job_id)
        observed.append((stage, row["progress"]))

    monkeypatch.setattr(runner, "update_stage", spy_update_stage)
    _Recorder().install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)

    stages = [s for s, _ in observed]
    assert stages == ["ingest", "beats", "candidates", "score", "assemble"]

    with connect(db_path) as conn:
        final = get_job(conn, job_id)
    progresses = [p for _, p in observed] + [final["progress"]]
    assert progresses == sorted(progresses)
    assert final["progress"] == 1.0


def test_status_running_then_done(db_path, monkeypatch):
    """A successful run ends with status=done, progress=1.0, output set."""
    _Recorder().install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)

    with connect(db_path) as conn:
        job = get_job(conn, job_id)
    assert job["status"] == "done"
    assert job["progress"] == 1.0
    assert job["stage"] == "assemble"
    assert job["output_path"]
    assert job["error"] is None


def test_score_receives_clip_paths_map(db_path, monkeypatch):
    """score_and_assign is passed a clip_id -> path map from the IngestResult."""
    rec = _Recorder().install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)

    assert rec.score_clip_paths == {"clip_00": "/tmp/v0.mp4"}


# --- failure handling ------------------------------------------------------


@pytest.mark.parametrize(
    "stage", ["ingest", "beats", "candidates", "score", "assemble"]
)
def test_stage_failure_marks_job_failed(db_path, monkeypatch, stage):
    """A raising stage marks the job failed; run_job itself does not raise."""
    _Recorder(fail_stage=stage).install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)  # must not raise

    with connect(db_path) as conn:
        job = get_job(conn, job_id)
    assert job["status"] == "failed"
    assert job["status"] != "done"
    assert job["error"] is not None
    # The persisted error names the failing stage but not the raw exception.
    assert stage in job["error"]


def test_stage_failure_error_is_sanitized(db_path, monkeypatch, caplog):
    """The persisted `error` is a generic message, never the raw exception text.

    A failing stage raises with a detailed message (here a faux ffmpeg stderr
    leaking an absolute path); the job row must store only a sanitized,
    stage-scoped message while the full detail goes to the server log.
    """
    import logging

    raw_detail = "ffmpeg: /Users/secret/storage/jobs/abc/inputs/video_00.mp4: invalid data"

    def exploding_score(candidates, grid, cfg, scorer, clip_paths=None):
        raise RuntimeError(raw_detail)

    _Recorder().install(monkeypatch)
    monkeypatch.setattr(runner, "score_and_assign", exploding_score)
    job_id = _make_job(db_path)

    with caplog.at_level(logging.ERROR):
        runner.run_job(job_id, db_path)

    with connect(db_path) as conn:
        job = get_job(conn, job_id)
    assert job["status"] == "failed"
    # Sanitized message: stage-scoped, no raw stderr / filesystem paths.
    assert job["error"] == "Processing failed during the score stage."
    assert raw_detail not in job["error"]
    assert "/Users/secret" not in job["error"]
    # Full detail is preserved server-side in the log.
    assert raw_detail in caplog.text


def test_failure_does_not_set_output(db_path, monkeypatch):
    """A failed run leaves output_path unset and progress below 1.0."""
    _Recorder(fail_stage="score").install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)

    with connect(db_path) as conn:
        job = get_job(conn, job_id)
    assert job["output_path"] is None
    assert job["progress"] < 1.0


# --- warnings --------------------------------------------------------------


def test_timeline_warnings_appended(db_path, monkeypatch):
    """Timeline.warnings are appended to the job row, in order."""
    warnings = ["short footage reused", "second warning"]
    _Recorder(timeline=_fake_timeline(warnings)).install(monkeypatch)
    job_id = _make_job(db_path)

    runner.run_job(job_id, db_path)

    with connect(db_path) as conn:
        job = get_job(conn, job_id)
    assert job["warnings"] == warnings
    assert job["status"] == "done"


# --- single-worker executor -----------------------------------------------


def test_runner_has_single_worker():
    """The JobRunner's executor is configured with exactly one worker."""
    jr = runner.JobRunner()
    try:
        assert jr._executor._max_workers == 1
    finally:
        jr.shutdown()


def test_jobs_do_not_run_concurrently(db_path, monkeypatch):
    """Two submitted jobs run one-at-a-time on the single-worker executor."""
    overlap = {"value": False}
    active = {"count": 0}
    lock = threading.Lock()

    def fake_ingest(cfg):
        with lock:
            active["count"] += 1
            if active["count"] > 1:
                overlap["value"] = True
        time.sleep(0.05)
        with lock:
            active["count"] -= 1
        return _fake_ingest_result()

    monkeypatch.setattr(runner, "ingest", fake_ingest)
    monkeypatch.setattr(runner, "detect_beats", lambda ing, cad: _fake_grid())
    monkeypatch.setattr(runner, "generate_candidates", lambda ing: _fake_candidates())
    monkeypatch.setattr(
        runner,
        "score_and_assign",
        lambda c, g, cfg, s, clip_paths=None: _fake_timeline(),
    )
    monkeypatch.setattr(runner, "assemble", lambda t, i, c: "/abs/out/reel.mp4")

    job_a = _make_job(db_path)
    job_b = _make_job(db_path)

    jr = runner.JobRunner()
    try:
        jr.submit(job_a, db_path)
        jr.submit(job_b, db_path)
        jr.shutdown()  # waits for both
    finally:
        pass

    assert overlap["value"] is False
    for job_id in (job_a, job_b):
        with connect(db_path) as conn:
            assert get_job(conn, job_id)["status"] == "done"
