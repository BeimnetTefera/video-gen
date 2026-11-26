"""Step 2: the contract. Each test breaks the storyboard on purpose and checks
that validation catches it with a message a person can act on."""

import copy
import json

import pytest

from pipeline.cli import main
from pipeline.core import storyboard as sb


@pytest.fixture
def board():
    return copy.deepcopy(sb.load())


def errors(data):
    return [str(e) for e in sb.validate(data).errors]


# --- the real storyboard ---

def test_real_storyboard_is_valid():
    data = sb.load()
    report = sb.validate(data)
    assert report.ok, report.errors
    assert report.warnings == []


def test_real_storyboard_matches_claude_md(board):
    shots = board["shots"]
    assert len(shots) == 20
    assert shots[-1]["start_s"] + shots[-1]["duration_s"] == 85
    assert len(board["narration"]) >= 1 and all(s["narration"] is None for s in shots)   # the author's lines
    assert [s["id"] for s in shots if s["method"] == "WAN"] == ["S01a", "S02", "S03", "S09", "S13a"]
    assert all(p["mode"] in ("mock", "real") for p in board["providers"].values())   # the author's choice
    assert {c["id"] for c in board["characters"]} == {"R1", "R2", "R3", "R4"}


# --- schema layer ---

def test_missing_required_field(board):
    del board["shots"][3]["method"]
    assert errors(board) == ["shots[3] (S03): missing required field 'method'"]


def test_wrong_enum_value(board):
    board["shots"][0]["method"] = "WAM"
    (msg,) = errors(board)
    assert "shots[0] (S01a).method" in msg and "use one of: WAN, KB, EDIT" in msg


def test_unknown_field_rejected(board):
    board["shots"][0]["colour"] = "blue"
    assert "unknown field" in errors(board)[0]


def test_invalid_json_reports_line(tmp_path):
    bad = tmp_path / "storyboard.json"
    bad.write_text('{\n  "title": "x",\n}', encoding="utf-8")
    with pytest.raises(sb.StoryboardError, match=r"line 2, column \d+: invalid JSON"):
        sb.load(bad)


# --- film rules ---

def test_gap_in_timeline(board):
    board["shots"][1]["start_s"] = 7
    assert any("S01b).start_s" in e and "gap" in e for e in errors(board))


def test_overlap_in_timeline(board):
    board["shots"][1]["start_s"] = 5
    assert any("overlap" in e for e in errors(board))


def test_film_over_90_is_a_warning_and_over_180_an_error(board):
    board["shots"][-1]["duration_s"] = 20   # 77 + 20 = 97 s: allowed, but flagged
    board["duration_target_s"] = 97
    assert not any("must be" in e for e in errors(board))
    assert any("over the challenge's 60-90 s" in str(w) for w in sb.validate(board).warnings)
    board["shots"][-1]["duration_s"] = 110  # 187 s
    assert any("must be 60-180 s" in e for e in errors(board))


def test_unknown_character_reference(board):
    board["shots"][0]["references"] = ["R9"]
    assert any("R9 is not a defined character" in e for e in errors(board))


def test_wan_shot_needs_motion_prompt(board):
    board["shots"][0]["motion_prompt"] = None
    assert any("WAN shots need a motion prompt" in e for e in errors(board))


def test_music_cue_past_end(board):
    board["music_cues"][-1]["end_s"] = 99
    assert any("after the film ends" in e for e in errors(board))


def test_approved_character_needs_image(board):
    board["characters"][0]["status"] = "approved"
    board["characters"][0]["reference"] = "references/definitely_missing.png"
    assert any("definitely_missing.png doesn't exist" in e for e in errors(board))


# --- saving keeps history and refuses bad data ---

def test_save_keeps_history(tmp_path, board):
    path, hist = tmp_path / "storyboard.json", tmp_path / "history"
    assert sb.save(board, path, hist) is None          # first save: nothing to back up
    board["title"] = "The 20 Birr (v2)"
    backup = sb.save(board, path, hist)
    assert json.loads(backup.read_text(encoding="utf-8"))["title"] == "The 20 Birr"
    assert sb.load(path)["title"] == "The 20 Birr (v2)"


def test_save_refuses_invalid(tmp_path, board):
    path = tmp_path / "storyboard.json"
    sb.save(board, path, tmp_path / "h")
    board["shots"][0]["method"] = "WAM"
    with pytest.raises(sb.StoryboardError):
        sb.save(board, path, tmp_path / "h")
    assert sb.load(path)["shots"][0]["method"] == "WAN"   # file untouched


# --- every command validates first ---

def test_commands_stop_on_broken_storyboard(tmp_path, board, capsys):
    del board["title"]
    bad = tmp_path / "storyboard.json"
    bad.write_text(json.dumps(board), encoding="utf-8")
    assert main(["--storyboard", str(bad), "keyframes", "--all"]) == 1
    assert "missing required field 'title'" in capsys.readouterr().out


def test_validate_command_ok(capsys):
    assert main(["validate"]) == 0
    assert "storyboard.json is valid" in capsys.readouterr().out
