"""Step 1: the CLI exposes every planned command."""

import subprocess
import sys

import pytest

from pipeline import ROOT
from pipeline.cli import COMMANDS, NOT_BUILT, build_parser, main

# The command list from PLAN.md step 1 and the skill's module map.
PLANNED = {
    "validate", "status", "approve", "redo", "smoke", "setup", "keys", "costs",
    "direct", "characters", "narration", "subtitles", "radio-cut", "music",
    "merge-kaggle", "keyframes", "shots", "assemble", "film",
    "studio",   # the web app, brought forward from step 13
    "translate",  # machine draft of the narration in another language (D-80)
    "kaggle",   # GPU notebooks on the user's Kaggle account (pipeline/core/kaggle_runner.py)
    "manual",
    "critic",   # generator -> vision critic -> redo loop for keyframes (pipeline/scenes/critic.py)
    "retime",   # timeline from the real narration lengths (pipeline/core/retime.py)   # import hand-made pictures and clips (pipeline/scenes/manual.py)
}


def test_every_planned_command_exists():
    assert {c.name for c in COMMANDS} == PLANNED


def test_help_lists_every_command():
    out = subprocess.run([sys.executable, "-m", "pipeline", "--help"],
                         capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0
    for name in PLANNED:
        assert name in out.stdout


@pytest.mark.parametrize("name", ["narration", "keyframes", "shots"])
def test_generating_commands_work_per_shot(name):
    args = build_parser().parse_args([name, "--shot", "S03", "--force"])
    assert args.shot == "S03" and args.force


def test_unbuilt_command_says_which_step(capsys):
    # every planned command is built now; check the mechanism with a stand-in
    from pipeline.cli import Command, _resolve
    assert _resolve(Command("future", "not yet", "core", "14"))(None) == NOT_BUILT
    assert "step 14" in capsys.readouterr().out
