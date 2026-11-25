"""Step 3: status lifecycle, the status table, and the provider registry."""

import copy
import shutil

import pytest

from pipeline.cli import main
from pipeline.core import providers, status
from pipeline.core import storyboard as sb


@pytest.fixture
def board():
    return copy.deepcopy(sb.load())


@pytest.fixture
def board_file(tmp_path):
    path = tmp_path / "storyboard.json"
    shutil.copy(sb.STORYBOARD_PATH, path)
    return path


# --- status table ---

def test_status_lists_every_shot_as_draft(capsys):
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    rows = [l for l in out.splitlines() if l.startswith("S")]
    assert len(rows) == 20
    assert all(" draft " in r for r in rows)
    assert "shots: 20 draft" in out


# --- lifecycle ---

def test_cannot_approve_a_draft(board):
    with pytest.raises(status.StatusError, match="nothing generated"):
        status.set_status(board, "S03", "approve")


def test_generated_then_approve_then_redo(board):
    status.find(board, "S03")[1]["status"] = "generated"
    assert status.set_status(board, "s03", "approve") == ("S03", "generated", "approved")
    assert status.set_status(board, "S03", "redo") == ("S03", "approved", "needs_redo")


def test_unknown_id_suggests_close_match(board):
    with pytest.raises(status.StatusError, match="Did you mean S03"):
        status.find(board, "S3")


def test_approve_command_saves_and_keeps_history(board_file, board, capsys):
    real_history_before = set(sb.HISTORY_DIR.glob("*.json"))
    status.find(board, "S05")[1]["status"] = "generated"
    sb.save(board, board_file, board_file.parent / "h")
    assert main(["--storyboard", str(board_file), "approve", "S05"]) == 0
    assert "S05: generated -> approved" in capsys.readouterr().out
    assert status.find(sb.load(board_file), "S05")[1]["status"] == "approved"
    assert list((board_file.parent / "storyboard_history").glob("*.json"))   # backup beside the file
    assert set(sb.HISTORY_DIR.glob("*.json")) == real_history_before         # real history untouched


def test_redo_command_on_draft_explains(board_file, capsys):
    assert main(["--storyboard", str(board_file), "redo", "S05"]) == 1
    assert "still a draft" in capsys.readouterr().out


# --- providers ---

def test_all_stages_mock_by_default(board):
    assert all(providers.choose(board, s).mode == "mock" for s in providers.STAGES)


def test_real_without_key_falls_back_to_mock(board):
    board["providers"]["narration"]["mode"] = "real"
    c = providers.choose(board, "narration")
    assert c.requested == "real" and c.mode == "mock"
    assert "GEMINI_API_KEY" in c.reason and "pipeline setup" in c.reason


def test_real_with_key_stays_real(board, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-test-123")
    board["providers"]["narration"]["mode"] = "real"
    assert providers.choose(board, "narration").mode == "real"


def test_registry_returns_registered_provider(board, monkeypatch):
    monkeypatch.setattr(providers, "_REGISTRY", {})   # don't leak the fake into other tests

    @providers.register("mixer", "mock")
    class FakeMixer:
        def __init__(self, cfg):
            self.cfg = cfg
    c = providers.get(board, "mixer")
    assert isinstance(c.provider, FakeMixer) and c.provider.cfg["model"] == "ffmpeg"
