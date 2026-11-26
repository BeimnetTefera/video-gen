"""Step 9: moving shots (Ken Burns, Wan hand-off) and the Wan notebook."""

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from pipeline.cli import main
from pipeline.core import ffmpeg, merge, paths, runlog, tools
from pipeline.core import storyboard as sb
from pipeline.scenes import keyframes, motion, shots

REAL_ROOT = sb.ROOT
needs_ffmpeg = pytest.mark.skipif(not tools.which("ffmpeg"), reason="FFmpeg not installed")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    for name in ("KEYFRAMES", "SHOTS", "TMP"):
        monkeypatch.setattr(paths, name, tmp_path / "outputs" / name.lower())
    data = json.loads((REAL_ROOT / "storyboard.json").read_text(encoding="utf-8"))
    for _s in data["shots"]:   # the real project's own picture choices aren't part of these tests
        _s.pop("keyframe_image", None)
        _s.pop("clip_file", None)
        _s.pop("clip_in_s", None)
        _s.pop("dissolve_from_image", None)
        _s.pop("framing", None)
    data["providers"]["keyframes"]["mode"] = "mock"
    data["providers"]["mixer"]["params"]["sizes"] = {"9:16": [72, 128], "16:9": [128, 72]}  # tiny = fast
    data["providers"]["mixer"]["params"].pop("vertical", None)   # crop unless a test says otherwise
    for s in data["shots"]:
        s["status"] = "draft"
    (tmp_path / "references").mkdir()
    for c in data["characters"]:
        c["reference"], c["reference_crop"] = f"references/{c['id']}.png", None
        Image.new("RGB", (32, 32), (90, 90, 90)).save(tmp_path / c["reference"])
    (tmp_path / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def run(project, *args):
    return main(["--storyboard", str(project / "storyboard.json"), *args])


def board(project):
    return sb.load(project / "storyboard.json")


# --- pure functions ---

@pytest.mark.parametrize("dur,expected", [(4, 97), (5, 121), (6, 121), (0.1, 5), (2, 49)])
def test_wan_frames_are_4k_plus_1_and_capped(dur, expected):
    n = motion.wan_frames(dur, 24, 121)
    assert n == expected and (n - 1) % 4 == 0


def test_wan_shots_follow_priority_order(project):
    assert [s["id"] for s in motion.wan_shots(board(project))] == ["S01a", "S03", "S09", "S02", "S13a"]


@pytest.mark.parametrize("direction", ["in", "out", "left", "right", "up", "down", "none"])
def test_ken_burns_filter_has_every_part(direction):
    f = shots.ken_burns_filter({"direction": direction, "zoom": 1.1}, 1080, 1920, 96, 24)
    assert "zoompan=" in f and "s=1080x1920" in f and "d=96" in f and "fps=24" in f


# --- rendering ---

@needs_ffmpeg
def test_every_shot_gets_a_clip_of_the_right_shape(project):
    assert run(project, "keyframes", "--all") == 0
    assert run(project, "shots", "--all") == 0
    m = json.loads((paths.SHOTS / "manifest.json").read_text(encoding="utf-8"))
    assert m["complete"] and "S14" not in m["shots"]
    b = board(project)
    for sid, e in m["shots"].items():
        dur = next(s for s in b["shots"] if s["id"] == sid)["duration_s"]
        for ratio, c in e["clips"].items():
            assert c["source"] == "ken_burns"
            info = ffmpeg.probe(paths.SHOTS / c["file"])
            assert (info["width"], info["height"]) == tuple(shots.film_sizes(b)[ratio])
            assert info["fps"] == 24 and abs(info["duration"] - dur) < 0.05


@needs_ffmpeg
def test_no_keyframe_gives_a_placeholder_and_rerun_is_cached(project):
    assert run(project, "shots", "--shot", "S10a") == 0
    m = shots.write_manifest(board(project))
    assert {c["source"] for c in m["shots"]["S10a"]["clips"].values()} == {"placeholder"}
    runlog.RUNLOG_PATH.unlink()
    run(project, "shots", "--shot", "S10a")
    lines = [json.loads(l) for l in runlog.RUNLOG_PATH.read_text(encoding="utf-8").splitlines()]
    assert lines and all(l["cache_hit"] for l in lines)


@needs_ffmpeg
def test_merged_wan_clip_replaces_ken_burns_for_that_shot_only(project, tmp_path):
    run(project, "keyframes", "--shot", "S03")
    b = board(project)
    item = next(it for it in shots.plan(b, only="S03") if it.ratio == "16:9")
    assert item.source == "ken_burns" and item.wan_expected is not None
    # fake a short Wan clip (2 s at 480p-like size) and merge it the way a Kaggle download would arrive
    dl = tmp_path / "download" / "outputs" / "shots" / "wan"
    dl.mkdir(parents=True)
    ffmpeg.run(["-y", "-f", "lavfi", "-i", "testsrc=size=832x480:rate=24:duration=2",
                "-pix_fmt", "yuv420p", dl / item.wan_expected.name], "fake wan clip")
    r = merge.merge(tmp_path / "download")
    assert r["copied"] == [f"shots/{item.wan_expected.name}"] and item.wan_expected.is_file()
    run(project, "shots", "--shot", "S03")
    m = shots.write_manifest(board(project))
    assert m["shots"]["S03"]["clips"]["16:9"]["source"] == "wan"
    assert m["shots"]["S03"]["clips"]["9:16"]["source"] == "ken_burns"
    info = ffmpeg.probe(paths.SHOTS / m["shots"]["S03"]["clips"]["16:9"]["file"])
    assert abs(info["duration"] - 5.0) < 0.05 and (info["width"], info["height"]) == (128, 72)   # held last frame


def test_end_card_has_no_clip(project, capsys):
    assert run(project, "shots", "--shot", "S14") == 1
    assert "end card" in capsys.readouterr().out


def test_kaggle_pack_contains_storyboard_and_wan_keyframes(project):
    run(project, "keyframes", "--all")
    assert run(project, "shots", "--kaggle-pack") == 0
    names = zipfile.ZipFile(paths.TMP / "wan_input.zip").namelist()
    assert "storyboard.json" in names and "keyframes/manifest.json" in names
    assert len([n for n in names if n.endswith(".png")]) == 10      # 5 WAN shots x 2 ratios
    assert not any(n.startswith("keyframes/S05_") for n in names)    # KB shots aren't sent


# --- the notebook ---

def _builder():
    spec = importlib.util.spec_from_file_location("build_notebooks", REAL_ROOT / "notebooks" / "build_notebooks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_wan_notebook_is_up_to_date():
    mod = _builder()
    committed = (REAL_ROOT / "notebooks" / "wan_shots.ipynb").read_text(encoding="utf-8")
    assert committed == mod.render(mod.wan_notebook()), "run: python notebooks/build_notebooks.py"


def test_notebook_names_clips_exactly_like_the_pipeline(project, tmp_path):
    """Run the notebook's own hash and job cells against an unpacked kaggle-pack."""
    run(project, "keyframes", "--all")
    run(project, "shots", "--kaggle-pack")
    ds = tmp_path / "kaggle_input"
    zipfile.ZipFile(paths.TMP / "wan_input.zip").extractall(ds)
    nb = json.loads((REAL_ROOT / "notebooks" / "wan_shots.ipynb").read_text(encoding="utf-8"))
    src = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
    env = {}
    exec(src[0], env)                                                   # settings
    exec(src[1].replace("/kaggle/input", ds.as_posix()), env)           # find dataset
    exec(src[2], env)                                                   # pipeline hash code
    exec(src[3], env)                                                   # job list
    from_notebook = sorted(name for *_, name in env["jobs"])
    expected = sorted(it.wan_expected.name for it in shots.plan(board(project)) if it.wan_expected)
    assert from_notebook == expected and len(expected) == 10


@needs_ffmpeg
def test_fit_blur_builds_the_tall_clip_from_the_wide_one(project):
    b = board(project)
    b["providers"]["mixer"]["params"]["vertical"] = "fit_blur"
    sb.save(b, project / "storyboard.json")
    assert run(project, "keyframes", "--shot", "S07") == 0
    assert run(project, "shots", "--shot", "S07") == 0
    m = shots.write_manifest(board(project))
    clips = m["shots"]["S07"]["clips"]
    assert clips["9:16"]["source"] == "fit_blur" and clips["16:9"]["source"] == "ken_burns"
    info = ffmpeg.probe(paths.SHOTS / clips["9:16"]["file"])
    assert (info["width"], info["height"]) == (72, 128)
    wide = next(it for it in shots.plan(board(project), only="S07") if it.ratio == "16:9")
    tall = next(it for it in shots.plan(board(project), only="S07") if it.ratio == "9:16")
    assert tall.inputs["from"] == wide.path.name       # a new wide clip makes a new tall one


def test_unknown_vertical_mode_is_a_clear_error(project):
    b = board(project)
    b["providers"]["mixer"]["params"]["vertical"] = "stretch"
    with pytest.raises(shots.ShotsError, match="crop, fit_blur"):
        shots.plan(b)
