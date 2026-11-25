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
    b["providers"]["narration"]["params"].pop("addis", None)      # the real project may have chosen a voice
    b["providers"]["narration"]["params"].pop("tempo", None)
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
    first = next(s for s in board["shots"] if s["narration"])["narration"]["text"]
    assert first.split()[0] in srt and "ሃያ" not in srt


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


# --- translate (the language model faked) ---

from pipeline.audio import translate as tr   # noqa: E402
from pipeline.core import edits   # noqa: E402


class FakeModel:
    mode, replies = "real", []

    def __init__(self, cfg):
        self.cfg = cfg

    def ask(self, convo, board, stage):
        FakeModel.seen.append(self.cfg["model"])
        r = FakeModel.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def en_board(monkeypatch):
    b = copy.deepcopy(sb.load())
    b["providers"]["director"].update(mode="real")
    b["providers"]["director"]["params"]["fallback_models"] = ["backup-flash"]
    for s in b["shots"]:
        if s["narration"]:
            s["narration"].pop("translations", None)
            s["narration"].pop("translation_source", None)
    monkeypatch.setenv("GEMINI_API_KEY", "g" * 20)
    from pipeline.core import providers
    monkeypatch.setitem(providers._REGISTRY, ("director", "real"), FakeModel)
    FakeModel.seen = []
    return b


def all_lines(b, text="ሀ"):
    return json.dumps({"translations": {s["id"]: f"{text} {s['id']}" for s in b["shots"] if s["narration"]}})


def test_translate_fills_every_line_marks_it_machine_and_keeps_english(en_board):
    english = {s["id"]: s["narration"]["text"] for s in en_board["shots"] if s["narration"]}
    FakeModel.replies = [all_lines(en_board)]
    done, source = tr.translate(en_board, "am")
    assert len(done) == 7 and source.startswith("machine: ")
    for s in en_board["shots"]:
        if s["narration"]:
            assert s["narration"]["translations"]["am"] == f"ሀ {s['id']}"
            assert s["narration"]["translation_source"]["am"].startswith("machine")
            assert s["narration"]["text"] == english[s["id"]]          # subtitles stay as they were
    sb.validate(en_board)


def test_busy_model_falls_back_and_records_which_one(en_board):
    FakeModel.replies = [RuntimeError("Gemini HTTP 503: high demand"), all_lines(en_board)]
    _, source = tr.translate(en_board, "am")
    assert FakeModel.seen == [en_board["providers"]["director"]["model"], "backup-flash"]
    assert "backup-flash" in source


def test_partial_reply_saves_nothing(en_board):
    FakeModel.replies = [json.dumps({"translations": {"S01a": "ሀ"}})]
    with pytest.raises(tr.TranslateError, match="skipped"):
        tr.translate(en_board, "am")
    assert not any((s["narration"] or {}).get("translations") for s in en_board["shots"])


def test_authors_edit_replaces_the_machine_mark(en_board):
    FakeModel.replies = [all_lines(en_board)]
    tr.translate(en_board, "am")
    edits.edit_line(en_board, "S11", language="am", translation="ያንን ጊዜ አልረሳውም።")
    n = next(s for s in en_board["shots"] if s["id"] == "S11")["narration"]
    assert n["translation_source"]["am"] == "author"
    FakeModel.replies = []
    assert tr.translate(en_board, "am") == ({}, "nothing to translate")      # nothing left; --force to redo


# --- tone: voice, pace, request ids ---

def test_request_id_changes_with_every_setting(board, monkeypatch):
    monkeypatch.setenv("ADDIS_API_KEY", "sk_test_123456789")
    cfg = copy.deepcopy(board["providers"]["narration"])
    a = tts.AddisTTS(cfg, "am").body("ሀ")
    cfg["params"]["addis"] = {"speed": 0.9}
    b = tts.AddisTTS(cfg, "am").body("ሀ")
    cfg["params"]["addis"] = {"voices": {"am": "am-yohanes-calm"}}
    c = tts.AddisTTS(cfg, "am").body("ሀ")
    assert len({a["client_request_id"], b["client_request_id"], c["client_request_id"]}) == 3   # F-26
    assert c["voice_id"] == "am-yohanes-calm"


def test_pace_is_in_the_hash_and_changes_the_length(outdirs, board, fake_addis):
    from pipeline.core import tools
    if not tools.which("ffmpeg"):
        pytest.skip("FFmpeg not installed")
    normal = narration.generate(board, only="S11")[0][0]
    board["providers"]["narration"]["params"]["tempo"] = 0.8
    slow = narration.generate(board, only="S11")[0][0]
    assert slow.item.path != normal.item.path and slow.item.inputs["tempo"] == 0.8
    assert slow.duration_s == pytest.approx(1.5 / 0.8, abs=0.05)               # 1.5 s line, 20% slower


def test_pace_of_one_keeps_existing_files_valid(outdirs, board, fake_addis):
    before = narration.plan(board)[0][0].path
    board["providers"]["narration"]["params"]["tempo"] = 1.0
    assert narration.plan(board)[0][0].path == before


def test_translate_one_line_sends_the_rest_as_context(en_board):
    FakeModel.replies = [all_lines(en_board)]
    tr.translate(en_board, "am")
    edits.edit_line(en_board, "S06", text="That night, we slept in a church.")
    asked = []
    class Spy(FakeModel):
        def ask(self, convo, board, stage):
            asked.append(convo.turns[-1][1])
            return json.dumps({"translations": {"S06": "አዲስ"}})
    from pipeline.core import providers
    providers._REGISTRY[("director", "real")] = Spy
    done, _ = tr.translate(en_board, "am", only="S06")
    assert done == {"S06": "አዲስ"}
    assert "S06 (at" in asked[0] and "For context only" in asked[0] and "S11:" in asked[0]
    n = next(s for s in en_board["shots"] if s["id"] == "S06")["narration"]
    assert "English changed" not in n["translation_source"]["am"]


def test_stale_lines_are_redone_without_force(en_board):
    FakeModel.replies = [all_lines(en_board)]
    tr.translate(en_board, "am")
    edits.edit_line(en_board, "S07", text="The next morning, a family took five of us in.")
    assert [s["id"] for s in tr.lines_to_translate(en_board, "am")] == ["S07"]
