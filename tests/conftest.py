"""Every test runs isolated: no real keys, no writes to the real runs.jsonl."""

import pytest

from pipeline.core import config, runlog


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for name in config.KNOWN_KEYS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setattr(runlog, "RUNLOG_PATH", tmp_path / "runs.jsonl")
    return tmp_path
