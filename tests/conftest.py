"""Shared pytest fixtures for all workstreams.

Provides an isolated temp storage root and paths to the tiny media assets in
`tests/fixtures/`, so the whole suite runs offline and fast.
"""
import shutil
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def pytest_collection_modifyitems(config, items):
    """Skip tests marked ``ffmpeg`` when ffmpeg/ffprobe are not on PATH.

    The marked tests shell out to real ffmpeg/ffprobe binaries; on a host that
    lacks them they cannot run, so they are skipped (not failed) for
    portability.
    """
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    skip_ffmpeg = pytest.mark.skip(reason="ffmpeg/ffprobe not available on PATH")
    for item in items:
        if "ffmpeg" in item.keywords:
            item.add_marker(skip_ffmpeg)


@pytest.fixture
def tmp_storage(tmp_path, monkeypatch):
    """An isolated temp storage directory wired into config.Settings.

    Sets `EDIT_STORAGE_ROOT` and rebinds the module-level `settings` singleton
    (and every module that imported it by reference) to a fresh snapshot
    pointing at the temp directory, so tests stay isolated from real storage.
    Yields the storage root path.
    """
    storage = tmp_path / "storage"
    storage.mkdir()
    monkeypatch.setenv("EDIT_STORAGE_ROOT", str(storage))

    from app import config

    fresh = config.Settings()
    # Rebind the singleton everywhere it was imported by reference. The frozen
    # singleton is captured at import time, so per-test isolation requires
    # repointing each holder of the name.
    for module in ("app.config", "app.main", "app.api.routes", "app.jobs.runner"):
        mod = __import__(module, fromlist=["settings"])
        if hasattr(mod, "settings"):
            monkeypatch.setattr(mod, "settings", fresh)

    yield storage


@pytest.fixture
def sample_video_path() -> Path:
    """Path to the ~5s 320x240 test video."""
    path = FIXTURES_DIR / "sample_video.mp4"
    assert path.is_file() and path.stat().st_size > 0
    return path


@pytest.fixture
def sample_landscape_path() -> Path:
    """Path to the ~5s 16:9 (640x360) landscape test video."""
    path = FIXTURES_DIR / "sample_landscape.mp4"
    assert path.is_file() and path.stat().st_size > 0
    return path


@pytest.fixture
def sample_audio_path() -> Path:
    """Path to the ~10s metronome audio clip (120 BPM clicks)."""
    path = FIXTURES_DIR / "sample_audio.mp3"
    assert path.is_file() and path.stat().st_size > 0
    return path
