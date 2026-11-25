"""The author's direct edits: language, narration lines, end card."""

import copy

import pytest
from fixed_script import line, use_fixed_script

from pipeline.core import edits
from pipeline.core import storyboard as sb


@pytest.fixture
def board():
    return use_fixed_script(copy.deepcopy(sb.load()))   # never the film's current lines (F-09)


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
    assert line(board, "S06")["start_s"] == 34
    assert sb.validate(board).ok


def test_edit_rejects_empty_text_bad_time_and_silent_shot(board):
    with pytest.raises(edits.EditError, match="empty"):
        edits.edit_line(board, "S06", text="  ")
    with pytest.raises(edits.EditError, match="between 0 and 85"):
        edits.edit_line(board, "S06", start_s=90)
    with pytest.raises(edits.EditError, match="No narration line S02"):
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
    assert n == {"id": "N01", "shot": "S09", "start_s": 48.3, "text": "I sat up and began to fold it away."}
    assert line(board, "N01") is n and sb.validate(board).ok
    n2 = edits.add_line(board, "S09", "A second line over the same shot.", start_s=50.5)   # several per shot now
    assert n2["id"] == "N02" and [l["id"] for l in board["narration"]][-3:] == ["N01", "N02", "S11"]   # kept in time order


def test_add_line_with_translation_marks_it_the_authors(board):
    n = edits.add_line(board, "S09", "Words.", start_s=49, language="am", translation="ቃላት።")
    assert n["translations"] == {"am": "ቃላት።"} and n["translation_source"] == {"am": "author"}


@pytest.mark.parametrize("shot,text,start,msg", [
    ("S05", "x", 25, "already starts at 25"), ("S14", "x", None, "end card"),
    ("S09", "  ", None, "Write the line"), ("S09", "x", 999, "between 0 and"), ("S99", "x", None, "No shot")])
def test_add_line_refuses_bad_input(board, shot, text, start, msg):
    with pytest.raises(edits.EditError, match=msg):
        edits.add_line(board, shot, text, start)


def test_remove_line_but_never_the_last(board):
    edits.remove_line(board, "S11")
    assert not any(l["id"] == "S11" for l in board["narration"])
    with pytest.raises(edits.EditError, match="no narration"):
        edits.remove_line(board, "S11")
    for lid in [l["id"] for l in board["narration"]][:-1]:
        edits.remove_line(board, lid)
    last = board["narration"][0]["id"]
    with pytest.raises(edits.EditError, match="last narration line"):
        edits.remove_line(board, last)


def test_changing_english_flags_a_machine_translation(board):
    n = line(board, "S06")
    n["translations"], n["translation_source"] = {"am": "ሀ"}, {"am": "machine: m, 2026-11-25"}
    edits.edit_line(board, "S06", text="That night, we slept in a church.")
    assert "English changed" in n["translation_source"]["am"]
    n["translation_source"]["am"] = "author"
    edits.edit_line(board, "S06", text="That night, we found shelter.")
    assert n["translation_source"]["am"] == "author"                     # the author's own words aren't flagged


def test_start_inside_a_silence_is_refused(board):
    board["narration_rules"] = {"pause_s": 0.6, "silences": [[48, 54]]}
    with pytest.raises(edits.EditError, match="inside the silence"):
        edits.add_line(board, "S09", "x", start_s=50)
    with pytest.raises(edits.EditError, match="inside the silence"):
        edits.edit_line(board, "S08", start_s=49)
