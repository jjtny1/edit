"""Tests for env-driven Settings (WS-0)."""
import importlib

from app import config as config_module
from app.config import Settings


def test_settings_storage_paths():
    s = Settings()
    assert s.storage_root.name == "storage"
    assert s.db_path.name == "edit.db"
    assert s.db_path.parent == s.storage_root


def test_settings_upload_limits():
    s = Settings()
    assert s.max_file_size_bytes == 500 * 1024 * 1024
    assert s.max_video_count == 10


def test_settings_accepted_mime_types():
    s = Settings()
    assert "video/mp4" in s.accepted_video_mime_types
    assert "video/quicktime" in s.accepted_video_mime_types
    assert "audio/mpeg" in s.accepted_audio_mime_types
    assert "audio/wav" in s.accepted_audio_mime_types


def test_settings_duration_bounds():
    s = Settings()
    assert s.target_duration_min == 5.0
    assert s.target_duration_max == 120.0


def test_settings_default_beat_cadence():
    s = Settings()
    assert s.default_beat_cadence == 2


def test_openai_api_key_none_when_unset(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    s = Settings()
    assert s.openai_api_key is None


def test_openai_api_key_read_from_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123")
    s = Settings()
    assert s.openai_api_key == "sk-test-123"


def test_storage_root_overridable_by_env(monkeypatch, tmp_path):
    monkeypatch.setenv("EDIT_STORAGE_ROOT", str(tmp_path))
    s = Settings()
    assert s.storage_root == tmp_path
    assert s.db_path == tmp_path / "edit.db"


def test_job_dir_helpers(tmp_path, monkeypatch):
    monkeypatch.setenv("EDIT_STORAGE_ROOT", str(tmp_path))
    s = Settings()
    assert s.job_inputs_dir("abc") == tmp_path / "jobs" / "abc" / "inputs"
    assert s.job_work_dir("abc") == tmp_path / "jobs" / "abc" / "work"
    assert s.job_output_dir("abc") == tmp_path / "jobs" / "abc" / "output"


def test_module_exposes_settings_singleton():
    importlib.reload(config_module)
    assert isinstance(config_module.settings, config_module.Settings)
