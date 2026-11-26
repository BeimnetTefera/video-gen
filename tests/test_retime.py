"""Retime: the timeline grows to the narration's real lengths; nothing overlaps or rushes."""

import copy

import pytest
from fixed_script import use_fixed_script

from pipeline.core import retime
from pipeline.core import storyboard as sb


@pytest.fixture
def board():
    b = use_fixed_script(copy.deepcopy(sb.load()))
    b["narration_rules"] = {"pause_s": 0.6, "silences": [[48, 54]], "min_gap_s": 0}
    return b


def lengths(board, n=4.0):
    return {l["id"]: n for l in board["narration"]}


def test_long_lines_grow_their_shots_and_never_overlap(board):
    length = lengths(board, 9.0)
    timing, rows = retime.plan(board, length)
    starts = sorted((timing["lines"][i], i) for i in timing["lines"])
    for (a, i), (b, _) in zip(starts, starts[1:]):
        assert a + length[i] + retime.TAIL_S + retime.LEAD_S <= b + 1e-6
    assert timing["total"] > 85
    retime.apply(board, timing)
    assert not sb.validate(board).errors


def test_every_still_gets_the_minimum_and_no_shot_shrinks(board):
    old = {s["id"]: s["duration_s"] for s in board["shots"]}
    timing, _ = retime.plan(board, lengths(board, 1.0))
    for s in board["shots"]:
        d = timing["shots"][s["id"]][1]
        assert d >= old[s["id"]] - 1e-6
        if s["method"] in ("KB", "EDIT") and s["timeline"] != "end_card":
            assert d >= retime.MIN_STILL_S - 1e-6


def test_silent_shots_stay_silent_and_keep_their_length(board):
    timing, _ = retime.plan(board, lengths(board, 6.0))
    [(a1, b1)] = timing["silences"]
    assert b1 - a1 + retime.TAIL_S + retime.LEAD_S >= 6 - 1e-6
    for i, start in timing["lines"].items():
        for a, b in timing["silences"]:
            assert not (a < start < b)


def test_end_card_and_music_cues_move_with_the_film(board):
    timing, _ = retime.plan(board, lengths(board, 9.0))
    end_start = timing["shots"]["S14"][0]
    retime.apply(board, timing)
    assert board["end_card"]["lines"][0]["start_s"] == pytest.approx(end_start)
    assert board["music_cues"][-1]["end_s"] == pytest.approx(timing["total"])
    assert board["duration_target_s"] == timing["total"]


def test_unvoiced_lines_are_estimated(board):
    length, est = retime.lengths(board, {"lines": [{"id": "S01a", "duration_s": 2.0, "file": "x.wav"}]})
    assert length["S01a"] == 2.0 and "S01a" not in est and "S05" in est
