"""The author's direct edits: language, narration lines, end card."""

import copy

import pytest

from pipeline.core import edits
from pipeline.core import storyboard as sb


@pytest.fixture
def board():
    b = copy.deepcopy(sb.load())
    for s in b["shots"]:          # the real storyboard may already hold translations (F-09)
        if s["narration"]:
            s["narration"].pop("translations", None)
            s["narration"].pop("translation_source", None)
    return b


def test_switching_to_amharic_lists_lines_needing_words(board):
    missing = edits.set_language(board, "am", "en")
    assert missing == ["S01a", "S01b", "S05", "S06", "S07", "S08", "S11"]
    edits.edit_line(board, "S01a", language="am", translation="ሃያ ብር።")
    assert "S01a" not in edits.missing_translations(board, "am")
    assert sb.validate(board).ok


def test_bad_language_code(board):
    with pytest.raises(edits.EditError):
        edits.set_language(board, "Amharic", "en")


def test_edit_text_and_start(board):
    edits.edit_line(board, "S06", start_s=34)
    edits.edit_line(board, "s05", text="During my first year at Woldia University, conflict broke out.")
    s06 = next(s for s in board["shots"] if s["id"] == "S06")
    assert s06["narration"]["start_s"] == 34
    assert sb.validate(board).ok


def test_edit_rejects_empty_text_bad_time_and_silent_shot(board):
    with pytest.raises(edits.EditError, match="empty"):
        edits.edit_line(board, "S06", text="  ")
    with pytest.raises(edits.EditError, match="between 0 and 85"):
        edits.edit_line(board, "S06", start_s=90)
    with pytest.raises(edits.EditError, match="no narration"):
        edits.edit_line(board, "S02", text="x")


def test_end_card_must_keep_disclosure(board):
    lines = [dict(l) for l in board["end_card"]["lines"]]
    with pytest.raises(edits.EditError, match="disclosure"):
        edits.set_end_card(board, [l for l in lines if l.get("role") != "disclosure"])
    lines[1]["text"] = "Start with what you have, wherever you are."
    edits.set_end_card(board, lines)
    assert board["end_card"]["lines"][1]["text"].endswith("wherever you are.")
    assert sb.validate(board).ok
