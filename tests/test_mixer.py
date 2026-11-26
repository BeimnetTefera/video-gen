"""Step 10: assembly. The whole film runs end to end in mock mode, at a tiny frame size."""

import json
import re
import subprocess

import pytest
from fixed_script import use_fixed_script
from PIL import Image

from pipeline.cli import main
from pipeline.core import ffmpeg, paths, runlog, tools
from pipeline.core import storyboard as sb
from pipeline.mixer import assemble, text

REAL_ROOT = sb.ROOT
pytestmark = pytest.mark.skipif(not tools.which("ffmpeg"), reason="FFmpeg not installed")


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
    tiny = {"9:16": [72, 128], "16:9": [128, 72]}
    data["providers"]["mixer"]["params"]["sizes"] = tiny
    data["providers"]["music"]["params"].update(chosen=None, start_at_s=None, credit=None)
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


def measure_loudness(path):
    out = subprocess.run([ffmpeg.exe(), "-hide_banner", "-nostdin", "-i", str(path), "-af", "ebur128=peak=true",
                          "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    i = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", out.stderr)[-1])
    tp = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", out.stderr)[-1])
    return i, tp


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """One full mock run shared by the checks below (the slowest part of the suite)."""
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("film")
    for name in ("KEYFRAMES", "SHOTS", "TMP", "NARRATION", "SUBTITLES", "FILM", "MUSIC"):
        mp.setattr(paths, name, tmp / "outputs" / name.lower())
    mp.setattr(sb, "ROOT", tmp)
    mp.setattr(runlog, "RUNLOG_PATH", tmp / "runs.jsonl")
    from pipeline.core import config
    mp.setattr(config, "ENV_PATH", tmp / ".env")
    for k in config.KNOWN_KEYS:
        mp.delenv(k, raising=False)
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
    data["providers"]["mixer"]["params"]["sizes"] = {"9:16": [72, 128], "16:9": [128, 72]}
    data["providers"]["music"]["params"].update(chosen=None, start_at_s=None, credit=None)
    (tmp / "references").mkdir()
    for c in data["characters"]:
        c["reference"], c["reference_crop"] = f"references/{c['id']}.png", None
        Image.new("RGB", (32, 32), (90, 90, 90)).save(tmp / c["reference"])
    (tmp / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp / "EXPERIMENTS.md").write_text("# Experiments\n", encoding="utf-8")
    from pipeline.audio import music
    mp.setattr(music, "ROOT", tmp)   # choosing a score logs to EXPERIMENTS.md: keep it in the temp project
    sbp = str(tmp / "storyboard.json")
    assert main(["--storyboard", sbp, "music", "--mock"]) == 0              # mock voices are silent;
    assert main(["--storyboard", sbp, "music", "--choose", "mock-c1", "--reason", "test"]) == 0   # a bed to measure
    code = main(["--storyboard", sbp, "film"])
    yield tmp, code
    mp.undo()


def test_film_runs_end_to_end_in_mock_mode(built):
    tmp, code = built
    assert code == 0
    for ratio, (w, h) in {"9:16": (72, 128), "16:9": (128, 72)}.items():
        f = paths.FILM / f"the_20_birr_{ratio.replace(':', 'x')}.mp4"
        info = ffmpeg.probe(f)
        assert (info["width"], info["height"]) == (w, h) and info["fps"] == 24
        assert abs(info["duration"] - 85) < 0.15


def test_codecs_are_h264_and_aac(built):
    f = paths.FILM / "the_20_birr_16x9.mp4"
    out = subprocess.run([ffmpeg.exe("ffprobe"), "-v", "error", "-show_entries", "stream=codec_name",
                          "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.split()
    assert out == ["h264", "aac"]


def test_loudness_is_near_target(built):
    i, tp = measure_loudness(paths.FILM / "the_20_birr_16x9.mp4")
    assert abs(i - (-14)) <= 1.0, i
    assert tp <= -0.5, tp


def test_second_assemble_is_a_cache_hit(built, capsys):
    tmp, _ = built
    assert main(["--storyboard", str(tmp / "storyboard.json"), "assemble"]) == 0
    out = capsys.readouterr().out
    assert out.count("cache hit") == 2


def test_missing_clips_still_assemble_with_warnings(project, capsys):
    run(project, "narration")   # mock lengths may trip the timing check (exit 1); the files still exist
    assert run(project, "assemble") == 0
    out = capsys.readouterr().out
    assert "no clip, grey placeholder used" in out and "No score chosen" in out
    assert abs(ffmpeg.probe(paths.FILM / "the_20_birr_9x16.mp4")["duration"] - 85) < 0.15


def test_dissolves_do_not_move_shot_starts(project):
    """Each dissolve holds the outgoing frame, so the timeline length is the storyboard's."""
    b = board(project)
    inp = assemble.gather(b)
    args = assemble.picture_args(b, "16:9", inp, project / "x.wav", project / "o.mp4", project / "w")
    graph = args[args.index("-filter_complex") + 1]
    offsets = [float(x) for x in re.findall(r"xfade=transition=fade:duration=[\d.]+:offset=([\d.]+)", graph)]
    starts = {s["id"]: s["start_s"] for s in b["shots"]}
    dissolve_ids = [s["id"] for s in b["shots"] if s["transition_in"] == "dissolve"]
    assert offsets == [starts[i] for i in dissolve_ids]


def test_subtitles_sit_higher_in_vertical_frames():
    item = assemble.TextItem("hello", 1, 2, "subtitle")
    _, y_tall = assemble.text_layout(item, "9:16", 1080, 1920)
    _, y_wide = assemble.text_layout(item, "16:9", 1920, 1080)
    assert int(y_tall.split("-")[0]) / 1920 < int(y_wide.split("-")[0]) / 1080


def test_amharic_text_uses_an_ethiopic_font(tmp_path):
    assert text.is_ethiopic("ሃያ ብር") and not text.is_ethiopic("Twenty birr")
    w, h = text.render_block("ሃያ ብር", 1080, 48, tmp_path / "am.png")
    assert w > 0 and h > 0
