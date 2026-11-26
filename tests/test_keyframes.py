"""Step 8: keyframes. Runs in a temporary copy of the project; the network is faked."""

import base64
import io
import json

import pytest
from PIL import Image

from pipeline.cli import main
from pipeline.core import config, imagegen, paths, retry, runlog
from pipeline.core import storyboard as sb
from pipeline.scenes import keyframes

REAL_ROOT = sb.ROOT


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    monkeypatch.setattr(paths, "KEYFRAMES", tmp_path / "outputs" / "keyframes")
    data = json.loads((REAL_ROOT / "storyboard.json").read_text(encoding="utf-8"))
    for _s in data["shots"]:   # the real project's own picture choices aren't part of these tests
        _s.pop("keyframe_image", None)
        _s.pop("clip_file", None)
        _s.pop("clip_in_s", None)
        _s.pop("dissolve_from_image", None)
        _s.pop("framing", None)
    data["providers"]["keyframes"]["mode"] = "mock"
    for s in data["shots"]:
        s["status"] = "draft"
    (tmp_path / "references").mkdir()
    for c in data["characters"]:
        c["reference"] = f"references/{c['id']}.png"
        c["reference_crop"] = None
        Image.new("RGB", (64, 48), (len(c["id"]) * 40, 90, 120)).save(tmp_path / c["reference"])
    (tmp_path / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def run(project, *args):
    return main(["--storyboard", str(project / "storyboard.json"), *args])


def board(project):
    return sb.load(project / "storyboard.json")


def shot(project, sid):
    return next(s for s in board(project)["shots"] if s["id"] == sid)


def kf_files(project, pattern="*.png"):
    return sorted(p.name for p in (project / "outputs" / "keyframes").glob(pattern))


# --- prompt ---

def test_prompt_is_built_from_shot_characters_style_and_constraints(project):
    b = board(project)
    s = next(x for x in b["shots"] if x["id"] == "S02")
    p = keyframes.build_prompt(b, s)
    assert p.startswith(s["keyframe_prompt"].rstrip("."))
    assert s["camera"] in p
    r1, r3 = (next(c for c in b["characters"] if c["id"] == i) for i in ("R1", "R3"))
    assert r1["description"] in p and r3["description"] in p
    assert "reference image 1" in p and "reference image 2" in p
    assert b["style_blocks"]["present"] in p and b["style_blocks"]["flashback"] not in p
    assert b["style_blocks"]["global_constraints"] in p


def test_memory_shots_use_the_flashback_style(project):
    b = board(project)
    s = next(x for x in b["shots"] if x["id"] == "S08")
    p = keyframes.build_prompt(b, s)
    assert b["style_blocks"]["flashback"] in p and b["style_blocks"]["present"] not in p


def test_shot_without_characters_has_no_character_block(project):
    b = board(project)
    p = keyframes.build_prompt(b, next(x for x in b["shots"] if x["id"] == "S10a"))
    assert "Characters:" not in p


# --- generate (mock) ---

def test_all_makes_both_ratios_for_every_shot_with_a_prompt(project):
    assert run(project, "keyframes", "--all") == 0
    b = board(project)
    with_prompt = [s for s in b["shots"] if s["keyframe_prompt"]]
    files = kf_files(project)
    assert len(files) == 2 * len(with_prompt)
    for s in with_prompt:
        assert any(f.startswith(f"{s['id']}_9x16_") for f in files)
        assert any(f.startswith(f"{s['id']}_16x9_") for f in files)
        assert s["status"] == "generated"
    assert shot(project, "S14")["status"] == "draft"          # end card: no keyframe
    img = Image.open(project / "outputs" / "keyframes" / next(f for f in files if "_9x16_" in f))
    assert img.size == (576, 1024)                                         # crop of a 1024 master
    assert len(list((project / "outputs" / "keyframes" / "masters").glob("*.png"))) == len(with_prompt)


def test_second_run_is_all_cache_hits(project):
    run(project, "keyframes", "--all")
    runlog.RUNLOG_PATH.unlink()
    run(project, "keyframes", "--all")
    lines = [json.loads(l) for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()]
    assert lines and all(l["cache_hit"] for l in lines)
    assert all(l["module"] == "scenes" and l["stage"] in ("keyframe", "keyframe_crop") for l in lines)


def test_editing_one_shot_regenerates_only_that_shot(project):
    run(project, "keyframes", "--all")
    data = json.loads((project / "storyboard.json").read_text(encoding="utf-8"))
    next(s for s in data["shots"] if s["id"] == "S05")["keyframe_prompt"] += ", a dusty road"
    (project / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    runlog.RUNLOG_PATH.unlink()
    run(project, "keyframes", "--all")
    fresh = [json.loads(l) for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()]
    assert {l["shot_id"] for l in fresh if not l["cache_hit"]} == {"S05"}


def test_changing_a_reference_image_invalidates_its_shots(project):
    run(project, "keyframes", "--all")
    Image.new("RGB", (64, 48), (1, 2, 3)).save(project / "references" / "R3.png")
    runlog.RUNLOG_PATH.unlink()
    run(project, "keyframes", "--all")
    fresh = {json.loads(l)["shot_id"] for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()
             if not json.loads(l)["cache_hit"]}
    b = board(project)
    assert fresh == {s["id"] for s in b["shots"] if "R3" in s["references"] and s["keyframe_prompt"]}


def test_single_ratio_and_single_shot(project):
    assert run(project, "keyframes", "--shot", "S03", "--ratio", "16:9") == 0
    assert [f[:9] for f in kf_files(project)] == ["S03_16x9_"]


def test_approved_shots_are_skipped_on_all(project, capsys):
    run(project, "keyframes", "--shot", "S03")
    assert run(project, "approve", "S03") == 0
    runlog.RUNLOG_PATH.unlink()
    run(project, "keyframes", "--all")
    assert "Skipped (already approved): S03" in capsys.readouterr().out
    ids = {json.loads(l)["shot_id"] for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()}
    assert "S03" not in ids
    assert shot(project, "S03")["status"] == "approved"


def test_shot_without_prompt_and_character_id_are_clear_errors(project, capsys):
    assert run(project, "keyframes", "--shot", "S14") == 1
    assert "no keyframe_prompt" in capsys.readouterr().out
    assert run(project, "keyframes", "--shot", "R1") == 1
    assert "character" in capsys.readouterr().out


def test_manifest_lists_current_files_and_ignores_stale_ones(project):
    run(project, "keyframes", "--shot", "S03")
    stale = project / "outputs" / "keyframes" / "S04a_9x16_000000000000.png"
    stale.write_bytes(b"old")
    m = json.loads((project / "outputs" / "keyframes" / "manifest.json").read_text(encoding="utf-8"))
    assert m["shots"]["S03"]["files"]["9:16"].startswith("S03_9x16_")
    m = keyframes.write_manifest(board(project))
    assert m["shots"]["S04a"]["files"]["9:16"] is None and m["complete"] is False


# --- real mode (network faked) ---

class FakeResp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.headers, self.text = status, body or {}, {}, ""

    def json(self):
        return self._body


def png_b64(size=(32, 32)):
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def real(project, monkeypatch):
    monkeypatch.setenv("CF_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CF_API_TOKEN", "tok")
    data = json.loads((project / "storyboard.json").read_text(encoding="utf-8"))
    data["providers"]["keyframes"]["mode"] = "real"
    (project / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    return project


def test_real_sends_references_size_and_seed(real, monkeypatch):
    calls = []

    def fake(url, timeout, **kw):
        calls.append(kw)
        return FakeResp(200, {"success": True, "result": {"image": png_b64()}})
    monkeypatch.setattr(imagegen, "http", fake)
    assert run(real, "keyframes", "--shot", "S02", "--ratio", "9:16") == 0
    assert len(calls) == 1                                               # one master per shot
    f = calls[0]["files"]
    assert f["width"][1] == "1024" and f["height"][1] == "1024" and f["seed"][1] == str(shot(real, "S02")["seed"])
    assert {"input_image_0", "input_image_1"} <= set(f) and "input_image_2" not in f


def test_quota_stops_cleanly_and_resumes_from_cache(real, monkeypatch, capsys):
    n = {"ok": 0}

    def fake(url, timeout, **kw):
        if n["ok"] >= 3:
            return FakeResp(429, {"errors": [{"message": "daily free allocation of 10,000 neurons used"}]})
        n["ok"] += 1
        return FakeResp(200, {"success": True, "result": {"image": png_b64()}})
    monkeypatch.setattr(imagegen, "http", fake)
    monkeypatch.setattr(retry.time, "sleep", lambda s: None)
    assert run(real, "keyframes", "--all") == 0
    out = capsys.readouterr().out
    assert "Stopped:" in out and "still to make" in out
    assert len(kf_files(real)) == 6                                       # 3 masters, 2 crops each

    n["ok"] = -1000   # allowance reset
    runlog.RUNLOG_PATH.unlink()
    assert run(real, "keyframes", "--all") == 0
    lines = [json.loads(l) for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()]
    assert sum(l["cache_hit"] for l in lines) == 9                        # 3 masters + 6 crops
    assert keyframes.write_manifest(board(real))["complete"]


def test_real_without_key_falls_back_to_mock(project, monkeypatch, capsys):
    data = json.loads((project / "storyboard.json").read_text(encoding="utf-8"))
    data["providers"]["keyframes"]["mode"] = "real"
    (project / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(config, "get_key", lambda name, env_path=None: None)
    assert run(project, "keyframes", "--shot", "S03") == 0
    assert "Running in mock mode" in capsys.readouterr().out


def test_reference_crop_sends_one_panel_and_changes_the_hash(real, monkeypatch):
    sent = []

    def fake(url, timeout, **kw):
        sent.append(Image.open(io.BytesIO(kw["files"]["input_image_0"][1])).size)
        return FakeResp(200, {"success": True, "result": {"image": png_b64()}})
    monkeypatch.setattr(imagegen, "http", fake)
    Image.new("RGB", (300, 100), (9, 9, 9)).save(real / "references" / "R1.png")   # a 3-panel sheet
    run(real, "keyframes", "--shot", "S01a", "--ratio", "16:9")
    before = kf_files(real)
    data = json.loads((real / "storyboard.json").read_text(encoding="utf-8"))
    next(c for c in data["characters"] if c["id"] == "R1")["reference_crop"] = [0, 0, 1 / 3, 1]
    (real / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    run(real, "keyframes", "--shot", "S01a", "--ratio", "16:9")
    assert sent == [(300, 100), (100, 100)]
    assert len(set(kf_files(real)) - set(before)) == 1      # new hash, new file


def test_both_ratios_are_crops_of_the_same_master(project):
    run(project, "keyframes", "--shot", "S03")
    kdir = project / "outputs" / "keyframes"
    master = Image.open(next((kdir / "masters").glob("S03_master_*.png"))).convert("RGB")
    for ratio in ("9:16", "16:9"):
        crop = Image.open(next(kdir.glob(f"S03_{ratio.replace(':', 'x')}_*.png"))).convert("RGB")
        box = keyframes.crop_box(master.width, ratio, keyframes.DEFAULT_FOCUS[ratio])
        assert list(crop.getdata()) == list(master.crop(box).getdata())


def test_framing_moves_the_crop_and_only_that_crop(project):
    run(project, "keyframes", "--shot", "S02")
    before = set(kf_files(project))
    data = json.loads((project / "storyboard.json").read_text(encoding="utf-8"))
    next(s for s in data["shots"] if s["id"] == "S02")["framing"] = {"9:16": 0.2}
    (project / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    runlog.RUNLOG_PATH.unlink()
    run(project, "keyframes", "--shot", "S02")
    fresh = [json.loads(l) for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()
             if not json.loads(l)["cache_hit"]]
    assert [(l["stage"], l["params"]["ratio"]) for l in fresh] == [("keyframe_crop", "9:16")]  # master reused
    assert keyframes.crop_box(1024, "9:16", 0.2) == (0, 0, 576, 1024)                      # clamped to the edge
    assert len(set(kf_files(project)) - before) == 1


# --- crop editor and the author's own pictures ---

def test_crop_box_for_any_shape_and_size():
    assert keyframes.crop_box_wh(1024, 1024, "16:9") == (0, 224, 1024, 800)             # centred band
    assert keyframes.crop_box_wh(1920, 1080, "16:9") == (0, 0, 1920, 1080)              # already 16:9
    assert keyframes.crop_box_wh(1920, 1080, "9:16", x=0) == (0, 0, 608, 1080)          # pushed to the left edge
    l, t, r, b = keyframes.crop_box_wh(1024, 1024, "9:16", x=0.5, y=0.5, scale=0.5)
    assert (r - l, b - t) == (288, 512) and (l, t) == (368, 256)                         # half size, centred
    l, t, r, b = keyframes.crop_box_wh(1024, 1024, "16:9", scale=0.01)
    assert r - l == round(1024 * 0.3)                                                    # never below 30%


def test_old_single_number_framing_still_gives_the_same_boxes(project):
    b = board(project)
    s = next(x for x in b["shots"] if x["id"] == "S02")
    s["framing"] = {"9:16": 0.2}
    assert keyframes.frame_for(s, "9:16") == {"x": 0.2, "y": 0.5, "scale": 1.0}
    assert keyframes.crop_box_wh(1024, 1024, "9:16", **keyframes.frame_for(s, "9:16")) == \
        keyframes.crop_box(1024, "9:16", 0.2)


def test_set_frame_recrops_only_that_ratio(project):
    run(project, "keyframes", "--shot", "S03")
    b = board(project)
    keyframes.set_frame(b, "S03", "16:9", x=0.5, y=0.1, scale=0.6)
    sb.save(b, project / "storyboard.json")
    runlog.RUNLOG_PATH.unlink()
    run(project, "keyframes", "--shot", "S03")
    fresh = [json.loads(l) for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()
             if not json.loads(l)["cache_hit"]]
    assert [(l["stage"], l["params"]["ratio"]) for l in fresh] == [("keyframe_crop", "16:9")]
    newest = sorted((project / "outputs" / "keyframes").glob("S03_16x9_*.png"), key=lambda p: p.stat().st_mtime)[-1]
    crop = Image.open(newest)
    assert crop.size == (614, 346)                                                     # 60% of 1024x576


def test_uploaded_image_becomes_the_original_without_any_model_call(project, monkeypatch):
    import io
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (10, 200, 30)).save(buf, format="JPEG")
    b = board(project)
    path = keyframes.save_upload(b, "S05", buf.getvalue())
    assert path.name.startswith("S05_upload_") and b["shots"][[s["id"] for s in b["shots"]].index("S05")]["keyframe_image"]
    def no_model(*a, **k):
        raise AssertionError("the image model must not be called for an uploaded picture")
    monkeypatch.setattr(imagegen, "run", no_model)
    out = keyframes.generate(b, only="S05")
    sizes = {m.ratio: Image.open(m.path).size for m in out.made}
    assert sizes == {"16:9": (1600, 900), "9:16": (506, 900)}
    info = keyframes.editor_info(b, "S05")
    assert info["uploaded"] and info["size"] == [1600, 900]
    keyframes.use_generated(b, "S05")
    assert "keyframe_image" not in next(s for s in b["shots"] if s["id"] == "S05")


def test_upload_rejects_non_images(project):
    with pytest.raises(keyframes.KeyframeError, match="isn't an image"):
        keyframes.save_upload(board(project), "S05", b"not an image")
