"""Step 4: the Director. Gemini is faked with scripted replies; no key or network."""

import copy
import json
import shutil

import pytest
from fixed_script import line, use_fixed_script

from pipeline.cli import main
from pipeline.core import runlog
from pipeline.core import storyboard as sb
from pipeline.director import direct, providers
from pipeline.director.diff import diff, format_diff

FAKE_KEY = "AIzaFAKE-director-key-123"


@pytest.fixture
def board_file(tmp_path):
    path = tmp_path / "storyboard.json"
    data = use_fixed_script(sb.load(sb.STORYBOARD_PATH))      # never the film's current lines
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def real_board(board_file, monkeypatch):
    """Storyboard with the Director in real mode and a (fake) key present."""
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    board = sb.load(board_file)
    board["providers"]["director"]["mode"] = "real"
    sb.save(board, board_file)
    return board_file


class FakeResp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def gemini(monkeypatch):
    """Queue replies the fake Gemini will send, in order. Records requests."""
    queue, sent = [], []

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.append({"url": url, "body": json, "headers": headers})
        status, payload = queue.pop(0)
        if status != 200:
            return FakeResp(status, payload)
        text = payload if isinstance(payload, str) else globals()["json"].dumps(payload)
        return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})
    monkeypatch.setattr(providers, "http", fake_post)
    return queue, sent


def edited(board_file, fn, summary="done", questions=()):
    """A Director reply: the storyboard with fn applied."""
    b = sb.load(board_file)
    fn(b)
    return {"storyboard": b, "summary": summary, "questions": list(questions)}


def yes(_):
    return "yes"


def no(_):
    return "no"


# --- mock mode (the Done-when check without a key) ---

def test_mock_edit_returns_unchanged_and_logs(board_file, capsys):
    before = board_file.read_text(encoding="utf-8")
    assert main(["--storyboard", str(board_file), "direct", "--edit", "test"]) == 0
    out = capsys.readouterr().out
    assert "Mock mode" in out and "No changes." in out
    assert board_file.read_text(encoding="utf-8") == before
    (line,) = runlog.read()
    assert line["module"] == "director" and line["stage"] == "edit" and line["model"] == "mock"


def test_real_without_key_falls_back_and_says_why(board_file, capsys):
    board = sb.load(board_file)
    board["providers"]["director"]["mode"] = "real"
    sb.save(board, board_file)
    main(["--storyboard", str(board_file), "direct", "--edit", "test"])
    out = capsys.readouterr().out
    assert "GEMINI_API_KEY is missing" in out and "aistudio.google.com/apikey" in out


# --- real mode, faked Gemini ---

def shorten_s07(b):
    line(b, "S07")["text"] = "Next morning, a family took five of us in."


def test_edit_shows_diff_and_saves_only_on_yes(real_board, gemini, capsys):
    queue, sent = gemini
    queue.append((200, edited(real_board, shorten_s07, "Shortened S07.")))
    board = sb.load(real_board)

    assert direct.run_edit(board, "shorten the narration in S07", real_board, confirm=no) == 0
    out = capsys.readouterr().out
    assert "~ narration.S07.text" in out and "Next morning" in out
    assert "memory shot" in out                       # S07 is a real event: flagged
    assert "Not saved" in out
    assert line(sb.load(real_board), "S07")["text"].startswith("The following morning")

    queue.append((200, edited(real_board, shorten_s07)))
    direct.run_edit(sb.load(real_board), "shorten the narration in S07", real_board, confirm=yes)
    assert line(sb.load(real_board), "S07")["text"] == "Next morning, a family took five of us in."
    assert list((real_board.parent / "storyboard_history").glob("*.json"))   # old version kept

    # the request: key in header only, schema and instruction included, JSON mode on
    req = sent[0]
    assert FAKE_KEY not in req["url"] and req["headers"]["x-goog-api-key"] == FAKE_KEY
    assert req["url"].endswith("/models/gemini-3.8-flash:generateContent")
    assert req["body"]["generationConfig"]["responseMimeType"] == "application/json"
    prompt = req["body"]["contents"][0]["parts"][0]["text"]
    assert "shorten the narration in S07" in prompt and '"$schema"' in prompt
    assert "Never add" in req["body"]["systemInstruction"]["parts"][0]["text"]


def test_invalid_reply_gets_one_repair_then_succeeds(real_board, gemini, capsys):
    queue, sent = gemini
    queue.append((200, "this is not json"))
    queue.append((200, edited(real_board, shorten_s07)))
    direct.run_edit(sb.load(real_board), "shorten S07", real_board, confirm=yes)
    assert len(sent) == 2
    repair = sent[1]["body"]["contents"]
    assert [t["role"] for t in repair] == ["user", "model", "user"]
    assert "not valid JSON" in repair[2]["parts"][0]["text"]
    assert "Saved" in capsys.readouterr().out


def test_schema_breaking_reply_is_never_saved(real_board, gemini, capsys):
    queue, _ = gemini
    def gap(b):
        b["shots"][1]["start_s"] = 7          # breaks continuity
    queue += [(200, edited(real_board, gap)), (200, edited(real_board, gap))]
    before = real_board.read_text(encoding="utf-8")
    assert direct.run_edit(sb.load(real_board), "x", real_board, confirm=yes) == 1
    assert "couldn't be used" in capsys.readouterr().out
    assert real_board.read_text(encoding="utf-8") == before


def test_questions_are_shown(real_board, gemini, capsys):
    queue, _ = gemini
    queue.append((200, edited(real_board, lambda b: None, "Need details.",
                              ["What was the family's home like inside?"])))
    direct.run_edit(sb.load(real_board), "add what the family said", real_board, confirm=yes)
    out = capsys.readouterr().out
    assert "? What was the family's home like inside?" in out and "No changes." in out


def test_bad_key_fails_fast_and_is_logged_without_key(real_board, gemini):
    queue, sent = gemini
    queue.append((400, {"error": {"message": f"API key not valid ({FAKE_KEY})"}}))
    with pytest.raises(Exception, match="HTTP 400"):
        direct.run_edit(sb.load(real_board), "x", real_board, confirm=yes)
    assert len(sent) == 1                              # permanent error: no retries
    text = runlog.RUNLOG_PATH.read_text(encoding="utf-8")
    assert '"status": "error"' in text and FAKE_KEY not in text


def test_transient_error_is_retried(real_board, gemini, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    queue, sent = gemini
    queue += [(503, {"error": {"message": "overloaded"}}), (200, edited(real_board, shorten_s07))]
    direct.run_edit(sb.load(real_board), "x", real_board, confirm=yes)
    assert len(sent) == 2
    assert [l["status"] for l in runlog.read()] == ["retry", "ok"]


# --- interview ---

def test_interview_mock(board_file, capsys):
    answers = iter(["me", "it happened", "", "students", "moved", "en"])
    assert direct.run_new(sb.load(board_file), board_file, ask=lambda q: next(answers), confirm=no) == 0
    assert "No changes." in capsys.readouterr().out


# --- diff ---

def test_diff_matches_shots_by_id():
    a = sb.load()
    b = copy.deepcopy(a)
    new_shot = copy.deepcopy(b["shots"][2]) | {"id": "S02b"}
    b["shots"].insert(3, new_shot)
    changes = diff(a, b)
    assert [(c.path, c.kind) for c in changes] == [("S02b", "added")]   # later shots NOT reported
    assert format_diff(changes).startswith("+ S02b: shot S02b")


def test_diff_flags_memory_only_for_memory_shots():
    a = sb.load()
    b = copy.deepcopy(a)
    b["shots"][0]["camera"] = "wide"            # S01a: present
    b["shots"][6]["camera"] = "wide"            # S05: memory
    flags = {c.path: c.memory for c in diff(a, b)}
    assert flags == {"S01a.camera": False, "S05.camera": True}


def test_cli_reports_failure_cleanly(real_board, gemini, capsys):
    queue, _ = gemini
    queue.append((400, {"error": {"message": f"API key not valid ({FAKE_KEY})"}}))
    assert main(["--storyboard", str(real_board), "direct", "--edit", "x"]) == 1
    out = capsys.readouterr().out
    assert "The Director call failed: Gemini HTTP 400" in out and "Nothing was saved" in out
    assert FAKE_KEY not in out and "Traceback" not in out
