"""Step 6: narration, subtitles, radio cut. Mock TTS + faked Gemini; real FFmpeg if installed."""

import base64
import copy
import io
import json
import subprocess
import wave

import pytest

from pipeline.cli import main
from pipeline.core import paths, runlog, tools
from pipeline.core import storyboard as sb
from pipeline.audio import narration, radio_cut, subtitles, tts


@pytest.fixture
def outdirs(tmp_path, monkeypatch):
    for name in ("NARRATION", "SUBTITLES", "FILM"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    return tmp_path


# A fixed English script, so these tests don't depend on the film's current words or language (F-09).
SCRIPT = {"S01a": "Twenty birr.", "S01b": "That was all I had for my journey home.",
          "S05": "During my first year at Woldia University, conflict broke out. We had to leave.",
          "S06": "That night, we found shelter in a church.",
          "S07": "The following morning, a family welcomed five of us into their home.",
          "S08": "They didn't have much themselves. But they gave us their own sleeping space.",
          "S11": "I never forgot that moment."}


STARTS = {"S01a": 1, "S01b": 5, "S05": 25, "S06": 31, "S07": 37, "S08": 43, "S11": 59}


@pytest.fixture
def board():
    b = copy.deepcopy(sb.load())
    b["providers"]["narration"]["mode"] = "mock"
    b["language"], b["subtitle_language"] = "en", "en"
    b["providers"]["narration"]["params"].pop("addis", None)
    b["providers"]["narration"]["params"].pop("tempo", None)
    for s in b["shots"]:     # exactly the original seven lines, at their original times
        s["narration"] = ({"text": SCRIPT[s["id"]], "start_s": STARTS[s["id"]]} if s["id"] in SCRIPT else None)
    return b


def board_file(tmp_path, b):
    p = tmp_path / "storyboard.json"
    p.write_text(json.dumps(b), encoding="utf-8")
    return p


# --- narration (mock) ---

def test_mock_narration_one_wav_per_line_with_estimated_length(outdirs, board):
    made, _ = narration.generate(board)
    assert [m.item.shot_id for m in made] == ["S01a", "S01b", "S05", "S06", "S07", "S08", "S11"]
    s05 = next(m for m in made if m.item.shot_id == "S05")
    words = len(s05.item.text.split())
    assert s05.duration_s == pytest.approx(words / 2.3, abs=0.01)
    assert all(m.item.path.name.startswith(m.item.shot_id + "_") for m in made)


def test_second_run_all_cache_hits_and_text_change_regenerates_one(outdirs, board):
    narration.generate(board)
    again, _ = narration.generate(board)
    assert all(m.cache_hit for m in again)
    board["shots"][8]["narration"]["text"] = "Next morning, a family took five of us in."
    third, _ = narration.generate(board)
    assert [m.item.shot_id for m in third if not m.cache_hit] == ["S07"]


def test_voice_change_regenerates_everything(outdirs, board):
    narration.generate(board)
    board["providers"]["narration"]["params"]["voice"] = "Charon"
    assert not any(m.cache_hit for m in narration.generate(board)[0])


def test_manifest_has_real_durations_and_never_generates(outdirs, board):
    narration.generate(board, only="S05")
    m = narration.write_manifest(board)
    assert m["complete"] is False
    s05 = next(e for e in m["lines"] if e["shot_id"] == "S05")
    assert s05["file"] and s05["duration_s"] > 0 and s05["start_s"] == 25
    assert next(e for e in m["lines"] if e["shot_id"] == "S06")["file"] is None
    assert len(list((outdirs / "narration").glob("*.wav"))) == 1        # nothing else generated
    with pytest.raises(narration.NarrationError, match="missing for S01a"):
        narration.read_manifest()


def test_only_unknown_shot_explains(outdirs, board):
    with pytest.raises(narration.NarrationError, match="S02 has no narration line"):
        narration.generate(board, only="S02")


def test_other_language_needs_author_translation(outdirs, board):
    board["language"] = "am"
    with pytest.raises(narration.NarrationError, match="translate --to am"):   # D-80: points to the draft tool
        narration.generate(board)
    for s in board["shots"]:
        if s["narration"]:
            s["narration"]["translations"] = {"am": "ሃያ ብር"}
    made, _ = narration.generate(board)
    assert made[0].item.text == "ሃያ ብር"


def test_overrun_warning(outdirs, board, tmp_path, capsys):
    board["shots"][0]["narration"]["text"] = " ".join(["word"] * 20)   # ~8.7 s, next line at 5 s
    assert main(["--storyboard", str(board_file(tmp_path, board)), "narration"]) == 0
    assert "S01a runs" in capsys.readouterr().out


# --- subtitles ---

def test_chunks_respect_two_lines_of_40():
    long = "During my first year at Woldia University, conflict broke out. We had to leave."
    pieces = subtitles.chunks(long)
    assert len(pieces) >= 1
    for p in pieces:
        lines = p.split("\n")
        assert len(lines) <= 2 and all(len(l) <= 40 for l in lines)
    assert " ".join(p.replace("\n", " ") for p in pieces) == long


def test_cues_never_overlap_and_follow_manifest(outdirs, board):
    narration.generate(board)
    narration.write_manifest(board)
    items = subtitles.cues(narration.read_manifest())
    starts = [a for a, _, _ in items]
    assert starts == sorted(starts)
    for (a, b, _), (c, _, _) in zip(items, items[1:]):
        assert a < b <= c
    assert items[0][0] == 1.0          # "Twenty birr." at 0:01


def test_srt_format_and_file(outdirs, board):
    narration.generate(board)
    narration.write_manifest(board)
    path, unchanged = subtitles.build(board)
    text = path.read_text(encoding="utf-8")
    assert path.name == "subtitles_en.srt" and not unchanged
    assert text.startswith("1\n00:00:01,000 --> 00:00:0")
    assert "Twenty birr." in text
    assert subtitles.build(board)[1] is True                    # same content: cache hit
    assert [l["cache_hit"] for l in runlog.read() if l["stage"] == "subtitles"] == [False, True]


def test_stamp():
    assert subtitles.stamp(61.25) == "00:01:01,250"


# --- Gemini TTS (faked) ---

def wav_bytes(seconds=1.5):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b"\x01\x00" * int(24000 * seconds))
    return buf.getvalue()


class Resp:
    def __init__(self, status, body):
        self.status_code, self._b, self.text = status, body, json.dumps(body)

    def json(self):
        return self._b


def test_gemini_tts_request_and_reply(outdirs, board, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key-123456")
    board["providers"]["narration"]["mode"] = "real"
    sent = []

    def fake(url, json=None, headers=None, timeout=None):
        sent.append((url, json, headers))
        audio = base64.b64encode(wav_bytes(1.5)).decode()
        return Resp(200, {"steps": [{"type": "thought"},
                                    {"type": "model_output", "content": [{"type": "audio", "data": audio}]}]})
    monkeypatch.setattr(tts, "http", fake)
    made, note = narration.generate(board, only="S11")
    assert note is None and made[0].duration_s == 1.5
    url, body, headers = sent[0]
    assert url.endswith("/v1beta/interactions") and headers["x-goog-api-key"] == "fake-gemini-key-123456"
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["input"][0]["content"][0]["text"] == "I never forgot that moment."
    assert body["input"][0]["content"][0]["annotations"][0]["style"].startswith("calm, warm, slow")
    assert body["generation_config"]["speech_config"] == [{"voice": board["providers"]["narration"]["params"]["voice"]}]
    assert "fake-gemini-key-123456" not in runlog.RUNLOG_PATH.read_text(encoding="utf-8")


def test_gemini_tts_daily_quota_stops(outdirs, board, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key-123456")
    board["providers"]["narration"]["mode"] = "real"
    calls = []
    monkeypatch.setattr(tts, "http", lambda *a, **k: calls.append(1) or
                        Resp(429, {"error": {"message": "Quota exceeded for requests per day"}}))
    with pytest.raises(Exception, match="quota"):
        narration.generate(board, only="S11")
    assert len(calls) == 1


# --- radio cut (real FFmpeg) ---

needs_ffmpeg = pytest.mark.skipif(not tools.which("ffmpeg"), reason="FFmpeg not installed")


@needs_ffmpeg
def test_radio_cut_both_ratios(outdirs, board):
    narration.generate(board)
    narration.write_manifest(board)
    results = radio_cut.build(board)
    assert [r[0].name for r in results] == ["radio_cut_9x16.mp4", "radio_cut_16x9.mp4"]
    for out, dur, _ in results:
        assert dur == pytest.approx(85, abs=0.2)
        probe = subprocess.run([tools.which("ffprobe"), "-v", "error", "-show_entries",
                                "stream=codec_type,codec_name,width,height", "-of", "json", str(out)],
                               capture_output=True, text=True)
        kinds = {s["codec_type"]: s for s in json.loads(probe.stdout)["streams"]}
        assert kinds["video"]["codec_name"] == "h264" and kinds["audio"]["codec_name"] == "aac"
        assert kinds["subtitle"]["codec_name"] == "mov_text"
    assert (results[0][0].parent / "radio_cut_9x16.mp4").is_file()


def test_tone_follows_music_cues(board):
    expr = radio_cut.tone_volume_expr(board)
    assert "gte(t,21)*lt(t,48)*0.06" in expr and "gte(t,0)*lt(t,18)" not in expr   # silent cue omitted


def test_overrunning_line_never_makes_inverted_or_overlapping_cues():
    # Real data from 2026-11-25: S05 is 8.42 s long at 25 s, but S06 starts at 31 s.
    manifest = {"lines": [
        {"shot_id": "S05", "start_s": 25, "duration_s": 8.42,
         "text": "During my first year at Woldia University, conflict broke out. We had to leave."},
        {"shot_id": "S06", "start_s": 31, "duration_s": 4.2, "text": "That night, we found shelter in a church."}]}
    items = subtitles.cues(manifest)
    for a, b, _ in items:
        assert a < b
    for (_, b, _), (c, _, _) in zip(items, items[1:]):
        assert b <= c
    assert items[-2][1] <= 31 - subtitles.MIN_GAP_S
