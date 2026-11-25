"""Finding local tools even when the terminal's PATH is stale (Windows)."""

import pytest

from pipeline.core import setup, tools


@pytest.fixture(autouse=True)
def fresh_cache():
    tools.which.cache_clear()
    yield
    tools.which.cache_clear()


def test_override_wins(tmp_path, monkeypatch):
    fake = tmp_path / "my-ffmpeg.exe"
    fake.write_bytes(b"")
    monkeypatch.setenv("FFMPEG_BINARY", str(fake))
    assert tools.which("ffmpeg") == str(fake)


def test_found_via_saved_path_when_process_path_is_stale(tmp_path, monkeypatch):
    bindir = tmp_path / "ffmpeg" / "bin"
    bindir.mkdir(parents=True)
    exe = bindir / "ffmpeg.exe"
    exe.write_bytes(b"")
    monkeypatch.delenv("FFMPEG_BINARY", raising=False)
    monkeypatch.setenv("PATH", "")                                   # stale terminal: nothing on PATH
    monkeypatch.setenv("PATHEXT", ".EXE")
    monkeypatch.setattr(tools, "_registry_path", lambda: [str(bindir)])   # but the saved PATH has it
    monkeypatch.setattr(tools, "_winget_dirs", lambda name: [])
    assert tools.which("ffmpeg") is not None


def test_missing_tool_is_none(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(tools, "_registry_path", lambda: [])
    monkeypatch.setattr(tools, "_winget_dirs", lambda name: [])
    assert tools.which("definitely-not-a-tool-xyz") is None


def test_optional_provider_without_key_is_not_a_failure():
    rows = setup.key_rows()
    hf = next(r for r in rows if r["optional"] and "HF_TOKEN" in r["found"])
    table = setup.format_table(rows)
    assert "optional, not set" in table
    assert "huggingface.co/settings/tokens" not in table.split("To unlock real mode:")[-1]
    assert hf["found"] == {"HF_TOKEN": False}
