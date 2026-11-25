"""Amharic narration through Addis AI (network faked), English subtitles."""

import copy
import io
import json
import wave

import pytest

from pipeline.core import paths, retry
from pipeline.core import storyboard as sb
from pipeline.audio import narration, subtitles, tts

AMHARIC = {"S01a": "ሃያ ብር።", "S01b": "ወደ ቤቴ ለመመለስ ያለኝ ያ ብቻ ነበር።", "S05": "ሀ", "S06": "ለ",
           "S07": "ሐ", "S08": "መ", "S11": "ያንን ጊዜ ፈጽሞ አልረሳውም።"}   # test strings, not the film's lines


def wav_bytes(seconds=1.0, rate=44100):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


class Resp:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self.content, self.headers, self.text = status, body or {}, content, {}, ""

    def json(self):
        return self._body


@pytest.fixture
def outdirs(tmp_path, monkeypatch):
    for name in ("NARRATION", "SUBTITLES", "FILM"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    return tmp_path


@pytest.fixture
def board():
    b = copy.deepcopy(sb.load())
    b["providers"]["narration"]["mode"] = "real"
    b["language"], b["subtitle_language"] = "am", "en"
    for s in b["shots"]:
        if s["narration"]:
            s["narration"]["translations"] = {"am": AMHARIC[s["id"]]}
    return b


@pytest.fixture
def fake_addis(monkeypatch):
    monkeypatch.setenv("ADDIS_API_KEY", "sk_test_123456789")
    calls = []

    def post(url, json=None, timeout=None, headers=None):
        calls.append({"url": url, "json": json, "headers": headers})
        return Resp(200, {"data": {"id": "clip1", "audio_url": "https://files.example/clip1.wav"}})
    monkeypatch.setattr(tts, "http", post)
    monkeypatch.setattr(tts, "http_get", lambda url, timeout=None: Resp(200, content=wav_bytes(1.5)))
    return calls


def test_amharic_lines_go_to_addis_with_the_amharic_voice(outdirs, board, fake_addis):
    made, note = narration.generate(board)
    assert note is None and len(made) == 7
    first = fake_addis[0]
    assert first["url"].endswith("/api/v1/voice/generations")
    assert first["headers"]["x-api-key"] == "sk_test_123456789"
    assert first["json"]["language"] == "am" and first["json"]["voice_id"] == "am-hamen"
    assert first["json"]["text"] == AMHARIC["S01a"] and first["json"]["output_format"] == "wav_44100"
    assert all(m.duration_s == pytest.approx(1.5, abs=0.01) for m in made)
    assert made[0].item.inputs["model"].startswith("addis:")


def test_subtitles_stay_english_with_amharic_timing(outdirs, board, fake_addis):
    narration.generate(board)
    narration.write_manifest(board)
    srt = subtitles.build(board)[0].read_text(encoding="utf-8")
    assert "Twenty birr." in srt and "ሃያ" not in srt


def test_switching_language_never_reuses_the_other_languages_file(outdirs, board, fake_addis, monkeypatch):
    am = {m.item.shot_id: m.item.path.name for m in narration.generate(board)[0]}
    board["language"] = "en"
    board["providers"]["narration"]["mode"] = "mock"
    en = {m.item.shot_id: m.item.path.name for m in narration.generate(board)[0]}
    assert all(am[k] != en[k] for k in am)


def test_without_key_amharic_falls_back_to_mock_and_says_where(outdirs, board, monkeypatch):
    monkeypatch.delenv("ADDIS_API_KEY", raising=False)
    made, note = narration.generate(board)
    assert "ADDIS_API_KEY" in note and "addisassistant.com" in note
    assert made[0].item.inputs["model"] == "mock"


def test_used_up_balance_is_a_clean_quota_stop(outdirs, board, monkeypatch):
    monkeypatch.setenv("ADDIS_API_KEY", "sk_test_123456789")
    monkeypatch.setattr(tts, "http", lambda *a, **k: Resp(402, {"error": {"message": "Insufficient balance"}}))
    with pytest.raises(retry.QuotaExceeded, match="balance"):
        narration.generate(board, only="S01a")


def test_mp3_reply_is_converted_to_wav(outdirs, board, fake_addis, monkeypatch, tmp_path):
    from pipeline.core import ffmpeg, tools
    if not tools.which("ffmpeg"):
        pytest.skip("FFmpeg not installed")
    mp3 = tmp_path / "x.mp3"
    ffmpeg.run(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", "libmp3lame", mp3], "mp3")
    monkeypatch.setattr(tts, "http_get", lambda url, timeout=None: Resp(200, content=mp3.read_bytes()))
    made, _ = narration.generate(board, only="S01a")
    assert made[0].item.path.read_bytes()[:4] == b"RIFF" and made[0].duration_s == pytest.approx(1.0, abs=0.1)
