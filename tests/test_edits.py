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


# --- adding and removing lines ---

def test_add_line_to_a_shot_without_one(board):
    n = edits.add_line(board, "S09", "I sat up and began to fold it away.")
    s09 = next(s for s in board["shots"] if s["id"] == "S09")
    assert n == {"text": "I sat up and began to fold it away.", "start_s": 48.3} and s09["narration"] is n
    assert sb.validate(board).ok


def test_add_line_with_translation_marks_it_the_authors(board):
    n = edits.add_line(board, "S09", "Words.", start_s=49, language="am", translation="ቃላት።")
    assert n["translations"] == {"am": "ቃላት።"} and n["translation_source"] == {"am": "author"}


@pytest.mark.parametrize("shot,text,start,msg", [
    ("S05", "x", None, "already has a line"), ("S14", "x", None, "end card"),
    ("S09", "  ", None, "Write the line"), ("S09", "x", 999, "between 0 and"), ("S99", "x", None, "No shot")])
def test_add_line_refuses_bad_input(board, shot, text, start, msg):
    with pytest.raises(edits.EditError, match=msg):
        edits.add_line(board, shot, text, start)


def test_remove_line_but_never_the_last(board):
    edits.remove_line(board, "S11")
    assert next(s for s in board["shots"] if s["id"] == "S11")["narration"] is None
    with pytest.raises(edits.EditError, match="no narration"):
        edits.remove_line(board, "S11")
    for sid in [s["id"] for s in board["shots"] if s["narration"]][:-1]:
        edits.remove_line(board, sid)
    last = next(s["id"] for s in board["shots"] if s["narration"])
    with pytest.raises(edits.EditError, match="last narration line"):
        edits.remove_line(board, last)


def test_changing_english_flags_a_machine_translation(board):
    n = next(s for s in board["shots"] if s["id"] == "S06")["narration"]
    n["translations"], n["translation_source"] = {"am": "ሀ"}, {"am": "machine: m, 2026-11-25"}
    edits.edit_line(board, "S06", text="That night, we slept in a church.")
    assert "English changed" in n["translation_source"]["am"]
    n["translation_source"]["am"] = "author"
    edits.edit_line(board, "S06", text="That night, we found shelter.")
    assert n["translation_source"]["am"] == "author"                     # the author's own words aren't flagged
