"""Direct edits by the author: language, narration lines, end-card lines.

Unlike the Director (an AI that proposes), these are the author's own words, so
they apply directly. They still go through storyboard.save(): validated (timings,
schema) and the previous version kept in storyboard_history/.
"""

from __future__ import annotations

import re

from pipeline.core import storyboard as sb

LANG = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
LANGUAGES = {"en": "English", "am": "Amharic (አማርኛ)"}


class EditError(Exception):
    pass


def set_language(board: dict, language: str, subtitle_language: str) -> list[str]:
    """Returns the lines that still need text in the narration language."""
    for code in (language, subtitle_language):
        if not LANG.match(code or ""):
            raise EditError(f"'{code}' isn't a language code like en or am.")
    board["language"], board["subtitle_language"] = language, subtitle_language
    return missing_translations(board, language)


def missing_translations(board: dict, language: str) -> list[str]:
    if language == "en":
        return []
    return [l["id"] for l in sb.narration_lines(board)
            if not (l.get("translations") or {}).get(language, "").strip()]


def find_line(board: dict, line_id: str) -> dict:
    line = next((l for l in sb.narration_lines(board) if l["id"].lower() == line_id.lower()), None)
    if not line:
        raise EditError(f"No narration line {line_id}.")
    return line


def _sort(board: dict) -> None:
    board["narration"].sort(key=lambda l: l["start_s"])


def film_length(board: dict) -> float:
    last = board["shots"][-1]
    return last["start_s"] + last["duration_s"]


def _check_start(board: dict, start: float) -> float:
    start = round(float(start), 2)
    if not 0 <= start < film_length(board):
        raise EditError(f"Start must be between 0 and {film_length(board):g} s.")
    for a, b in sb.narration_rules(board)["silences"]:
        if a <= start < b:
            raise EditError(f"{start:g} s is inside the silence {a:g}-{b:g} s, where there is no narration.")
    return start


def edit_line(board: dict, shot_id: str, text: str | None = None, start_s: float | None = None,
              language: str | None = None, translation: str | None = None) -> dict:
    """Edit a narration line by its id (older storyboards: the shot id)."""
    n = find_line(board, shot_id)
    if text is not None:
        if not text.strip():
            raise EditError("A narration line can't be empty.")
        if text.strip() != n["text"]:
            # A machine translation of the old English no longer matches: flag it (the author's own
            # translation is left as it is; they know what they wrote).
            for lang, src in (n.get("translation_source") or {}).items():
                if src.startswith("machine") and "English changed" not in src:
                    n["translation_source"][lang] = src + " (English changed since: draft again)"
        n["text"] = text.strip()
    if start_s is not None:
        new = _check_start(board, start_s)
        if any(l is not n and abs(l["start_s"] - new) < 1e-6 for l in board["narration"]):
            raise EditError(f"Another line already starts at {new:g} s.")
        n["start_s"] = new
        _sort(board)
    if language and language != "en" and translation is not None:
        n.setdefault("translations", {})[language] = translation.strip()
        if n["translations"][language]:
            n.setdefault("translation_source", {})[language] = "author"     # the author's own words now
        else:
            del n["translations"][language]
            (n.get("translation_source") or {}).pop(language, None)
    return n


def next_id(board: dict) -> str:
    nums = [int(m.group(1)) for l in sb.narration_lines(board) if (m := re.fullmatch(r"N(\d+)", l["id"]))]
    return f"N{(max(nums) + 1) if nums else 1:02d}"


def add_line(board: dict, shot_id: str, text: str, start_s: float | None = None,
             language: str | None = None, translation: str | None = None) -> dict:
    """A new narration line over a shot, starting where the author says (default 0.3 s into the shot).
    Lines are independent of shot boundaries; a shot may have several."""
    shot = next((s for s in board["shots"] if s["id"].lower() == shot_id.lower()), None)
    if not shot:
        raise EditError(f"No shot called {shot_id}.")
    if shot["timeline"] == "end_card":
        raise EditError("The end card has its own text (Film page), not narration.")
    if not (text or "").strip():
        raise EditError("Write the line first.")
    start = _check_start(board, shot["start_s"] + 0.3 if start_s is None else start_s)
    sb.migrate_narration(board)
    if any(abs(l["start_s"] - start) < 1e-6 for l in board["narration"]):
        raise EditError(f"Another line already starts at {start:g} s.")
    line = {"id": next_id(board), "shot": shot["id"], "start_s": start, "text": text.strip()}
    if language and language != "en" and (translation or "").strip():
        line["translations"] = {language: translation.strip()}
        line["translation_source"] = {language: "author"}
    board["narration"].append(line)
    _sort(board)
    return line


def remove_line(board: dict, shot_id: str) -> None:
    line = next((l for l in sb.narration_lines(board) if l["id"].lower() == shot_id.lower()), None)
    if not line:
        raise EditError(f"{shot_id} has no narration line.")
    if len(board["narration"]) == 1:
        raise EditError("This is the last narration line; the film needs at least one.")
    board["narration"].remove(line)


def set_end_card(board: dict, lines: list[dict]) -> None:
    clean = []
    for l in lines:
        text = str(l.get("text", "")).strip()
        if not text:
            continue
        item = {"text": text, "start_s": float(l["start_s"]), "end_s": float(l["end_s"])}
        if l.get("role") in ("message", "disclosure", "credit"):
            item["role"] = l["role"]
        clean.append(item)
    if not clean:
        raise EditError("The end card needs at least one line.")
    if not any(l.get("role") == "disclosure" for l in clean):
        raise EditError("Keep the AI disclosure line: the film must say it was made with AI.")
    board["end_card"]["lines"] = clean
