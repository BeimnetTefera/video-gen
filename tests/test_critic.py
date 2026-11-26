"""Keyframe critic loop: generate -> judge -> redo. Images are mock; the critic is faked."""

import json

import pytest
from PIL import Image

from pipeline.cli import main
from pipeline.core import paths, runlog
from pipeline.core import storyboard as sb
from pipeline.scenes import critic, keyframes

REAL_ROOT = sb.ROOT


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    monkeypatch.setattr(paths, "KEYFRAMES", tmp_path / "outputs" / "keyframes")
    monkeypatch.setattr(paths, "OUTPUTS", tmp_path / "outputs")
    data = json.loads((REAL_ROOT / "storyboard.json").read_text(encoding="utf-8"))
    for s in data["shots"]:
        for k in ("keyframe_image", "clip_file", "clip_in_s", "dissolve_from_image", "framing"):
            s.pop(k, None)
        s["status"] = "draft"
    data["providers"]["keyframes"]["mode"] = "mock"
    (tmp_path / "references").mkdir()
    for c in data["characters"]:
        c["reference"] = f"references/{c['id']}.png"
        c["reference_crop"] = None
        Image.new("RGB", (64, 48), (90, 90, 120)).save(tmp_path / c["reference"])
    (tmp_path / "storyboard.json").write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def board(project):
    return sb.load(project / "storyboard.json")


def shot(b, sid):
    return next(s for s in b["shots"] if s["id"] == sid)


class ScriptedCritic:
    """Fails the first `fails` pictures (beard + text), then passes everything."""
    mode = "real"

    def __init__(self, fails):
        self.cfg = {"model": "fake-critic", "params": {}}
        self.fails, self.calls = fails, 0

    def judge(self, items, image, refs, log):
        self.calls += 1
        bad = self.calls <= self.fails
        checks = [{"id": it["id"], "pass": not (bad and it["id"] in ("no_text", "identity_R2")),
                   "reason": "x"} for it in items]
        return critic.Verdict.from_reply(items, {"checks": checks, "fix": "clean-shaven face" if bad else ""},
                                         "fake-critic")


# --- checklist and verdict ---

def test_checklist_has_identity_per_character_and_dignity_only_when_the_mother_is_in(project):
    b = board(project)
    ids = [c["id"] for c in critic.checklist(b, shot(b, "S12a"))]
    assert {"content", "identity_R1", "identity_R3", "no_text", "anatomy", "style", "dignity"} <= set(ids)
    assert "dignity" not in [c["id"] for c in critic.checklist(b, shot(b, "S09"))]


def test_overall_pass_is_computed_from_blocking_checks_not_the_models_opinion():
    items = [{"id": "no_text", "blocking": True, "q": ""}, {"id": "composition", "blocking": False, "q": ""}]
    v = critic.Verdict.from_reply(items, {"passed": True, "checks": [
        {"id": "no_text", "pass": False, "reason": "a 100 on the note"},
        {"id": "composition", "pass": True}]}, "m")
    assert not v.passed and v.failed == ["no_text"]
    advisory_only = critic.Verdict.from_reply(items, {"checks": [
        {"id": "no_text", "pass": True}, {"id": "composition", "pass": False}]}, "m")
    assert advisory_only.passed and advisory_only.score == 0.5


def test_a_check_the_model_skips_counts_as_failed():
    items = [{"id": "anatomy", "blocking": True, "q": ""}]
    v = critic.Verdict.from_reply(items, {"checks": []}, "m")
    assert not v.passed and "did not answer" in v.checks[0]["reason"]


# --- loop ---

def test_loop_redoes_with_the_critics_fix_and_stops_on_pass(project):
    b = board(project)
    c = ScriptedCritic(fails=1)
    attempts = critic.improve(b, shot(b, "S09"), c, max_attempts=3)
    assert [a.verdict.passed for a in attempts] == [False, True]
    assert attempts[0].added == "" and attempts[1].added == "clean-shaven face"
    assert attempts[1].seed == attempts[0].seed + critic.SEED_STEP
    assert critic.best(attempts).n == 2


def test_first_attempt_is_the_normal_keyframe(project):
    b = board(project)
    choice = keyframes.registry.choose(b, "keyframes")
    s = shot(b, "S09")
    m_inputs, _, _ = keyframes.master_inputs(b, s, choice, keyframes.build_prompt(b, s))
    a1 = critic.improve(b, s, ScriptedCritic(fails=0), max_attempts=3)
    assert len(a1) == 1 and a1[0].seed == s["seed"]
    assert m_inputs["prompt"] == keyframes.build_prompt(b, s)


def test_loop_stops_at_the_limit_and_keeps_the_best(project):
    b = board(project)
    attempts = critic.improve(b, shot(b, "S09"), ScriptedCritic(fails=99), max_attempts=2)
    assert len(attempts) == 2 and not critic.best(attempts).verdict.passed


def test_verdicts_are_cached_by_image_content(project):
    b = board(project)
    c = ScriptedCritic(fails=0)
    critic.improve(b, shot(b, "S09"), c, max_attempts=3)
    critic.improve(b, shot(b, "S09"), c, max_attempts=3)
    assert c.calls == 1
    assert any(e.get("stage") == "critic" and e.get("cache_hit") for e in runlog.read())


# --- command ---

def test_command_runs_in_mock_mode_and_writes_a_report(project, capsys):
    assert main(["--storyboard", str(project / "storyboard.json"), "critic", "--shots", "S09,S12c"]) == 0
    out = capsys.readouterr().out
    assert "mock mode" in out and "After the loop: 2/2" in out
    report = json.loads((project / "outputs" / "critic" / "loop_report.json").read_text(encoding="utf-8"))
    assert set(report["shots"]) == {"S09", "S12c"}
    assert (project / "outputs" / "critic" / "S09_sheet.png").is_file()
