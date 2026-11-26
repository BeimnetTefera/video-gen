"""Step 11: selective regeneration (the live demo), costs and smoke."""

import json

import pytest
from fixed_script import use_fixed_script
from PIL import Image

from pipeline.cli import main
from pipeline.core import paths, proof, runlog, tools
from pipeline.core import storyboard as sb
from pipeline.mixer import film

REAL_ROOT = sb.ROOT


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    for name in ("KEYFRAMES", "SHOTS", "TMP", "NARRATION", "SUBTITLES", "FILM", "MUSIC"):
        monkeypatch.setattr(paths, name, tmp_path / "outputs" / name.lower())
    data = use_fixed_script(sb.migrate_narration(json.loads((REAL_ROOT / "storyboard.json").read_text(encoding="utf-8"))))
    for _s in data["shots"]:   # the real project's own picture choices aren't part of these tests
        _s.pop("keyframe_image", None)
        _s.pop("clip_file", None)
        _s.pop("clip_in_s", None)
        _s.pop("dissolve_from_image", None)
        _s.pop("framing", None)
    for stage in data["providers"]:
        if stage != "mixer":
            data["providers"][stage]["mode"] = "mock"
    data["language"], data["subtitle_language"] = "en", "en"
    data["providers"]["mixer"]["params"]["sizes"] = {"9:16": [72, 128], "16:9": [128, 72]}
    data["providers"]["music"]["params"].update(chosen=None, start_at_s=None, credit=None)
    (tmp_path / "references").mkdir()
    for c in data["characters"]:
        c["reference"], c["reference_crop"] = f"references/{c['id']}.png", None
        Image.new("RGB", (32, 32), (90, 90, 90)).save(tmp_path / c["reference"])
    (tmp_path / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def film_run(project, *extra):
    before = len(runlog.read())
    assert main(["--storyboard", str(project / "storyboard.json"), "film", *extra]) == 0
    return runlog.read()[before:]


def regenerated(lines):
    return sorted({(l["stage"], l.get("shot_id") or (l.get("params") or {}).get("ratio") or "-")
                   for l in lines if not l.get("cache_hit") and l.get("status") in (None, "ok")})


@pytest.mark.skipif(not tools.which("ffmpeg"), reason="FFmpeg not installed")
def test_changing_one_line_regenerates_only_that_line_subtitles_and_the_mix(project, capsys):
    film_run(project)                                            # first run: everything is made
    second = film_run(project)
    assert regenerated(second) == [], regenerated(second)        # second run: all cache hits

    data = json.loads((project / "storyboard.json").read_text(encoding="utf-8"))
    next(l for l in data["narration"] if l["id"] == "S06")["text"] = "That night, we slept in a church."
    (project / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    capsys.readouterr()
    third = film_run(project, "--report")
    assert regenerated(third) == [("assemble", "16:9"), ("assemble", "9:16"), ("mix", "-"),
                                  ("narration", "S06"), ("subtitles", "-")]
    report = capsys.readouterr().out
    assert "Cache report (this run):" in report and "narration" in report and "S06" in report


def test_cache_report_counts_made_and_hits():
    lines = [{"module": "audio", "stage": "narration", "shot_id": "S05", "cache_hit": False, "status": "ok"},
             {"module": "audio", "stage": "narration", "shot_id": "S06", "cache_hit": True, "status": "ok"},
             {"module": "scenes", "stage": "shot", "shot_id": "S03", "cache_hit": True, "status": "ok"}]
    r = film.cache_report(lines)
    assert "total: 1 regenerated, 2 cache hits" in r and "S05" in r


def test_costs_counts_calls_hits_and_list_price(tmp_path, monkeypatch):
    lines = [
        {"module": "scenes", "stage": "keyframe", "model": "@cf/black-forest-labs/flux-2-klein-4b",
         "params": {"size": [1024, 1024], "references": ["R1", "R3"]}, "latency_s": 8.0, "status": "ok",
         "cache_hit": False},
        {"module": "scenes", "stage": "keyframe", "model": "@cf/black-forest-labs/flux-2-klein-4b",
         "params": {"size": [1024, 1024]}, "status": "ok", "cache_hit": True},
        {"module": "scenes", "stage": "wan_clip", "model": "Wan-AI/Wan2.2-TI2V-5B", "gpu_minutes": 12.0,
         "latency_s": 720, "status": "ok", "cache_hit": False},
        {"module": "scenes", "stage": "keyframe", "model": "@cf/black-forest-labs/flux-2-klein-4b",
         "status": "error", "cache_hit": False},
    ]
    rows = {(r["stage"]): r for r in proof.summarize(lines)}
    kf = rows["keyframe"]
    assert (kf["calls"], kf["hits"], kf["errors"]) == (1, 1, 1)
    assert kf["usd"] == pytest.approx((4 * 26.05 + 2 * 5.37) / 1000 * 0.011)
    assert rows["wan_clip"]["usd"] == pytest.approx(12 / 60 * 0.35)
    md = proof.costs_markdown(lines)
    assert "Actual cost: $0." in md and "| scenes | keyframe |" in md


def test_costs_command_writes_costs_md(tmp_path, monkeypatch):
    monkeypatch.setattr(proof, "ROOT", tmp_path)
    runlog.append(module="audio", stage="narration", model="mock", latency_s=0.1)
    assert main(["costs"]) == 0
    assert (tmp_path / "COSTS.md").read_text(encoding="utf-8").startswith("# Costs")


def test_smoke_skips_providers_without_keys_and_logs_the_rest(monkeypatch, capsys):
    assert main(["smoke"]) == 0                          # no keys in tests: only the local FFmpeg check runs
    out = capsys.readouterr().out
    assert "skip  Characters and keyframes (images): no key" in out
    lines = [l for l in runlog.read() if l["stage"] == "smoke"]
    assert lines and all(l["module"] == "core" for l in lines)
