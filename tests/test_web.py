"""Studio web app: API behaviour and safety. Uses a copy of the storyboard and temp outputs."""

import json

import pytest
from fixed_script import line, use_fixed_script
from fastapi.testclient import TestClient

from pipeline.core import catalog, config, paths
from pipeline.core import storyboard as sb
from pipeline.web import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    board = tmp_path / "storyboard.json"
    data = use_fixed_script(sb.load(sb.STORYBOARD_PATH))   # never the film's current lines
    for s in data["shots"]:
        s["status"] = "draft"   # the real storyboard moves on; these tests need a fresh one
        for k in ("keyframe_image", "framing", "clip_file", "clip_in_s", "dissolve_from_image"):
            s.pop(k, None)
    board.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(server, "STORYBOARD", board)
    monkeypatch.setattr(server, "VERSIONS", tmp_path / "versions")
    for name in ("NARRATION", "SUBTITLES", "FILM", "KEYFRAMES", "MUSIC", "SHOTS", "TMP"):
        monkeypatch.setattr(paths, name, tmp_path / name.lower())
    return TestClient(server.create_app())


def test_page_and_assets_load(client):
    assert "The 20 Birr Studio" in client.get("/").text
    assert client.get("/static/studio.js").status_code == 200
    assert client.get("/static/studio.css").status_code == 200


def test_state_has_everything_the_page_needs(client):
    s = client.get("/api/state").json()
    assert len(s["shots"]) == 20 and len(s["characters"]) == 4 and len(s["voice"]) == 7
    assert s["duration"] == 85 and len(s["modes"]) == 7
    assert s["characters"][0]["url"].startswith("/files/references/")


@pytest.mark.parametrize("path", ["/files/.env", "/files/../.env", "/files/pipeline/web/server.py",
                                  "/files/storyboard.json", "/files/outputs/../.env"])
def test_files_never_serves_secrets_or_code(client, path):
    assert client.get(path).status_code == 404


def test_files_serves_references(client):
    assert client.get("/files/references/R1_adult.jpg").status_code == 200


def test_key_save_rejects_failing_key_and_never_echoes(client, monkeypatch):
    monkeypatch.setattr(catalog, "run_test", lambda p, v: catalog.TestResult(False, "HTTP 400: key rejected"))
    r = client.post("/api/keys/text", json={"GEMINI_API_KEY": "AIzaFAKE-web-key-123456"})
    assert r.status_code == 400 and "nothing saved" in r.json()["error"]
    assert "AIzaFAKE" not in r.text and config.get_key("GEMINI_API_KEY") is None


def test_key_save_accepts_passing_key(client, monkeypatch):
    monkeypatch.setattr(catalog, "run_test", lambda p, v: catalog.TestResult(True, "HTTP 200, key accepted"))
    r = client.post("/api/keys/text", json={"GEMINI_API_KEY": "AIzaFAKE-web-key-123456"})
    assert r.json()["ok"] and "AIzaFAKE" not in r.text
    assert config.get_key("GEMINI_API_KEY") == "AIzaFAKE-web-key-123456"


def test_keys_listing_has_no_values(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFAKE-listed-key-999")
    r = client.get("/api/keys")
    assert "AIzaFAKE" not in r.text
    text_row = next(k for k in r.json() if k["category"] == "text")
    assert text_row["env"][0]["set"] is True


def test_modes_save_to_the_storyboard_copy(client):
    assert client.post("/api/modes", json={"music": "real"}).json()["ok"]
    assert sb.load(server.STORYBOARD)["providers"]["music"]["mode"] == "real"
    assert client.post("/api/modes", json={"music": "maybe"}).status_code == 400


def test_director_mock_proposes_no_changes(client):
    r = client.post("/api/director/propose", json={"instruction": "test"}).json()
    assert r["usable"] and r["proposed"] is None and r["diff"] == "No changes."


def test_director_save_validates(client):
    bad = sb.load(server.STORYBOARD)
    bad["shots"][0]["method"] = "WAM"
    r = client.post("/api/director/save", json={"storyboard": bad})
    assert r.status_code == 400 and "WAM" in r.json()["error"]


def test_status_change_on_draft_explains(client):
    r = client.post("/api/status/S03/approve")
    assert r.status_code == 400 and "nothing generated" in r.json()["error"]


def test_mock_narration_then_subtitles_through_api(client, monkeypatch):
    b = sb.load(server.STORYBOARD)
    b["providers"]["narration"]["mode"] = "mock"
    sb.save(b, server.STORYBOARD)
    r = client.post("/api/narration/generate", json={"shot": None, "force": False}).json()
    lines = b["narration"]
    assert len(r["lines"]) == len(lines)
    s = client.post("/api/subtitles").json()
    first = min(x["start_s"] for x in lines)
    assert s["srt"].startswith(f"1\n00:00:{int(first):02d},{round(first % 1 * 1000):03d}")


def test_daily_quota_is_explained_plainly(client, monkeypatch):
    from pipeline.core import retry
    from pipeline.audio import narration
    msg = ("Gemini TTS quota: Rate limit exceeded for model gemini-3.8-flash-tts "
           "(limit: 10 requests per day on Free Tier). Please retry in 19h16m49s or upgrade.")
    def boom(*a, **k):
        raise retry.QuotaExceeded(msg)
    monkeypatch.setattr(narration, "generate", boom)
    r = client.post("/api/narration/generate", json={"shot": None, "force": False})
    assert r.status_code == 400
    e = r.json()["error"]
    assert "free daily limit is used up (10 requests per day on Free Tier)" in e and "19h16m49s" in e


def test_language_line_and_endcard_through_api(client):
    r = client.post("/api/language", json={"language": "am", "subtitle_language": "en"}).json()
    assert r["missing"][0] == "S01a" and "Write the am text" in r["message"]
    assert client.post("/api/narration/line", json={"shot": "S06", "start_s": 34}).json()["ok"]
    assert client.post("/api/narration/line", json={"shot": "S01a", "language": "am", "translation": "ሃያ ብር።"}).json()["ok"]
    b = sb.load(server.STORYBOARD)
    assert b["language"] == "am" and line(b, "S01a")["translations"]["am"] == "ሃያ ብር።"
    assert line(b, "S06")["start_s"] == 34
    bad = client.post("/api/endcard", json={"lines": [{"text": "hi", "start_s": 77, "end_s": 85}]})
    assert bad.status_code == 400 and "disclosure" in bad.json()["error"]


def test_import_track_upload(client, tmp_path):
    import subprocess
    from pipeline.core import tools
    if not tools.which("ffmpeg"):
        pytest.skip("FFmpeg not installed")
    f = tmp_path / "t.mp3"
    subprocess.run([tools.which("ffmpeg"), "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2", str(f)],
                   check=True, stdin=subprocess.DEVNULL, timeout=60)
    with open(f, "rb") as fh:
        r = client.post("/api/music/import", files={"file": ("t.mp3", fh, "audio/mpeg")},
                        data={"title": "Quiet", "artist": "Someone", "url": "https://example.org", "license": "cc0"})
    assert r.status_code == 200, r.text
    tracks = client.get("/api/state").json()["music"]["tracks"]
    assert any(t["source"] == "import" and t["credit"]["title"] == "Quiet" for t in tracks)
    bad = client.post("/api/music/import", files={"file": ("x.txt", b"hello", "text/plain")},
                      data={"title": "a", "artist": "b", "license": "cc0"})
    assert bad.status_code == 400


def test_keyframes_generate_and_show_in_state(client):
    r = client.post("/api/keyframes/generate", json={"shot": "S03", "force": False})
    assert r.status_code == 200 and "2 generated" in r.json()["message"]
    s = next(x for x in client.get("/api/state").json()["shots"] if x["id"] == "S03")
    assert sorted(s["keyframes"]) == ["16:9", "9:16"]
    assert sorted(s["keyframe_urls"]) == ["16:9", "9:16"]   # urls are None here: tmp files are outside ROOT
    assert s["status"] == "generated"


def test_keyframe_for_end_card_is_a_clear_error(client):
    r = client.post("/api/keyframes/generate", json={"shot": "S14"})
    assert r.status_code == 400 and "no keyframe_prompt" in r.json()["error"]


def test_state_reports_clip_source_per_ratio(client):
    s = next(x for x in client.get("/api/state").json()["shots"] if x["id"] == "S03")
    assert set(s["clip_info"]) == {"9:16", "16:9"}
    assert all(c["source"] in ("fit_blur", "manual", "wan", "ken_burns", "placeholder") for c in s["clip_info"].values())
    end = next(x for x in client.get("/api/state").json()["shots"] if x["id"] == "S14")
    assert end["clip_info"] == {}


def test_kaggle_without_key_says_where_to_get_one(client, monkeypatch):
    for n in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        monkeypatch.delenv(n, raising=False)
    r = client.post("/api/kaggle/wan/send")
    assert r.status_code == 400 and "kaggle" in r.json()["error"].lower()
    assert client.post("/api/kaggle/nope/send").status_code == 400


def test_state_says_whether_the_film_is_up_to_date(client):
    st = client.get("/api/state").json()
    assert set(st["films_current"]) == {"9:16", "16:9"} and not any(st["films_current"].values())
    assert "tempo" in st["narration_settings"] and "addis_voice" in st["narration_settings"]


def _tiny(monkeypatch):
    b = sb.load(server.STORYBOARD)
    b["providers"]["keyframes"]["mode"] = "mock"
    b["providers"]["mixer"]["params"]["sizes"] = {"9:16": [72, 128], "16:9": [128, 72]}
    server.STORYBOARD.write_text(json.dumps(b), encoding="utf-8")


def test_crop_editor_apply_and_upload(client, monkeypatch):
    import io
    from pipeline.core import tools
    if not tools.which("ffmpeg"):
        pytest.skip("FFmpeg not installed")
    _tiny(monkeypatch)
    r = client.post("/api/keyframes/S03/frame", json={"ratio": "16:9", "x": 0.5, "y": 0.2, "scale": 0.7})
    assert r.status_code == 200, r.text
    ed = r.json()["editor"]
    assert ed["size"] == [1024, 1024] and not ed["uploaded"]
    assert ed["ratios"]["16:9"]["frame"] == {"x": 0.5, "y": 0.2, "scale": 0.7}
    assert "clip" in r.json()["message"]
    buf = io.BytesIO()
    from PIL import Image
    Image.new("RGB", (800, 600), (200, 30, 30)).save(buf, format="PNG")
    up = client.post("/api/keyframes/S03/upload", files={"file": ("mine.png", buf.getvalue(), "image/png")})
    assert up.status_code == 200, up.text
    assert up.json()["editor"]["uploaded"] and up.json()["editor"]["size"] == [800, 600]
    s = next(x for x in client.get("/api/state").json()["shots"] if x["id"] == "S03")
    assert s["own_image"] is True
    back = client.post("/api/keyframes/S03/use-generated")
    assert back.status_code == 200 and not back.json()["editor"]["uploaded"]
    bad = client.post("/api/keyframes/S14/frame", json={"ratio": "16:9", "x": 0.5, "y": 0.5})
    assert bad.status_code == 400


def test_scene_data_has_voice_and_subtitles_relative_to_the_shot(client):
    st = client.get("/api/state").json()
    for s in st["shots"]:
        assert set(s["scene"]) == {"audio", "subs"}
        for a in s["scene"]["audio"]:
            assert a["offset"] < s["duration_s"] and a["offset"] + a["duration"] > 0


def test_add_and_remove_a_narration_line_through_the_api(client):
    r = client.post("/api/narration/add", json={"shot": "S09", "text": "I sat up and began to fold it away.", "start_s": 48.5})
    assert r.status_code == 200, r.text and "N01" in r.json()["message"]
    st = client.get("/api/state").json()
    assert any(v["id"] == "N01" and v["shot"] == "S09" for v in st["voice"])
    assert client.post("/api/narration/add", json={"shot": "S09", "text": "again", "start_s": 48.5}).status_code == 400
    assert client.post("/api/narration/remove", json={"shot": "N01"}).status_code == 200
    assert not any(v["id"] == "N01" for v in client.get("/api/state").json()["voice"])


def test_cut_preview_apply_versions_and_vertical(client):
    st = client.get("/api/cut").json()
    assert st["versions"] == [] and st["vertical"] in ("crop", "fit_blur") and st["challenge_max"] == 90
    prev = client.post("/api/retime/preview", json={"opts": {"tempo": "", "lead": 0.5, "tail": 0.7}}).json()
    assert prev["rows"] and prev["total"] >= 60 and prev["estimated"]          # mock: nothing voiced yet
    r = client.post("/api/retime/apply", json={"opts": {}, "save_as": "long"})
    assert r.status_code == 400 and "not voiced yet" in r.json()["error"]       # never applies guesses
    assert client.post("/api/versions/save", json={"name": "now"}).json()["ok"]
    assert client.post("/api/versions/save", json={"name": "../x"}).status_code == 400
    vs = client.get("/api/cut").json()["versions"]
    assert [v["name"] for v in vs] == ["now"] and vs[0]["current"]
    assert client.post("/api/versions/use", json={"name": "now"}).json()["ok"]
    assert client.post("/api/film/vertical", json={"mode": "fit_blur"}).json()["ok"]
    assert client.get("/api/cut").json()["vertical"] == "fit_blur"
    assert client.post("/api/film/vertical", json={"mode": "stretch"}).status_code == 400
