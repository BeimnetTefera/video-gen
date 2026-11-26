"""A fixed narration script for tests, so they never depend on the film's current words.

The original seven English lines, as top-level narration lines with id = the shot id
(the shape older storyboards migrate to), English narration and subtitles, default
voice settings, and no timing rules.
"""

SCRIPT = {"S01a": "Twenty birr.", "S01b": "That was all I had for my journey home.",
          "S05": "During my first year at Woldia University, conflict broke out. We had to leave.",
          "S06": "That night, we found shelter in a church.",
          "S07": "The following morning, a family welcomed five of us into their home.",
          "S08": "They didn't have much themselves. But they gave us their own sleeping space.",
          "S11": "I never forgot that moment."}
STARTS = {"S01a": 1, "S01b": 5, "S05": 25, "S06": 31, "S07": 37, "S08": 43, "S11": 59}


def use_fixed_script(board: dict) -> dict:
    board["language"], board["subtitle_language"] = "en", "en"
    for s in board["shots"]:
        s["narration"] = None
    board["narration"] = [{"id": sid, "shot": sid, "start_s": STARTS[sid], "text": SCRIPT[sid]} for sid in SCRIPT]
    board.pop("narration_rules", None)
    p = board["providers"]["narration"]["params"]
    p.pop("addis", None)
    p.pop("tempo", None)
    p.pop("fallback_models", None)
    return board


def line(board: dict, line_id: str) -> dict:
    return next(l for l in board["narration"] if l["id"] == line_id)
