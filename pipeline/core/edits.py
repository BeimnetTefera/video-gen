"""Direct edits by the author: language, narration lines, end-card lines.

Unlike the Director (an AI that proposes), these are the author's own words, so
they apply directly. They still go through storyboard.save(): validated (timings,
schema) and the previous version kept in storyboard_history/.
"""

from __future__ import annotations

import re

LANG = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
LANGUAGES = {"en": "English", "am": "Amharic (አማርኛ)"}


class EditError(Exception):
    pass


def set_language(board: dict, language: str, subtitle_language: str) -> list[str]:
    """Returns the shots that still need text in the narration language."""
    for code in (language, subtitle_language):
        if not LANG.match(code or ""):
            raise EditError(f"'{code}' isn't a language code like en or am.")
    board["language"], board["subtitle_language"] = language, subtitle_language
    return missing_translations(board, language)


def missing_translations(board: dict, language: str) -> list[str]:
    if language == "en":
        return []
    return [s["id"] for s in board["shots"]
            if s["narration"] and not (s["narration"].get("translations") or {}).get(language, "").strip()]


def edit_line(board: dict, shot_id: str, text: str | None = None, start_s: float | None = None,
              language: str | None = None, translation: str | None = None) -> dict:
    shot = next((s for s in board["shots"] if s["id"].lower() == shot_id.lower()), None)
    if not shot:
        raise EditError(f"No shot called {shot_id}.")
    if not shot["narration"]:
        raise EditError(f"{shot['id']} has no narration line.")
    n = shot["narration"]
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
        total = board["shots"][-1]["start_s"] + board["shots"][-1]["duration_s"]
        if not 0 <= float(start_s) < total:
            raise EditError(f"Start must be between 0 and {total:g} s.")
        n["start_s"] = round(float(start_s), 2)
    if language and language != "en" and translation is not None:
        n.setdefault("translations", {})[language] = translation.strip()
        if n["translations"][language]:
            n.setdefault("translation_source", {})[language] = "author"     # the author's own words now
        else:
            del n["translations"][language]
            (n.get("translation_source") or {}).pop(language, None)
    return n


def film_length(board: dict) -> float:
    last = board["shots"][-1]
    return last["start_s"] + last["duration_s"]


def add_line(board: dict, shot_id: str, text: str, start_s: float | None = None,
             language: str | None = None, translation: str | None = None) -> dict:
    """A new narration line on a shot that has none. Each shot carries at most one line
    (the storyboard's shape); the line may start anywhere in the film, usually inside its shot."""
    shot = next((s for s in board["shots"] if s["id"].lower() == shot_id.lower()), None)
    if not shot:
        raise EditError(f"No shot called {shot_id}.")
    if shot["timeline"] == "end_card":
        raise EditError("The end card has its own text (Film page), not narration.")
    if shot["narration"]:
        raise EditError(f"{shot['id']} already has a line. Edit it, or pick a shot without one.")
    if not (text or "").strip():
        raise EditError("Write the line first.")
    start = float(shot["start_s"] + 0.3 if start_s is None else start_s)
    if not 0 <= start < film_length(board):
        raise EditError(f"Start must be between 0 and {film_length(board):g} s.")
    shot["narration"] = {"text": text.strip(), "start_s": round(start, 2)}
    if language and language != "en" and (translation or "").strip():
        shot["narration"]["translations"] = {language: translation.strip()}
        shot["narration"]["translation_source"] = {language: "author"}
    return shot["narration"]


def remove_line(board: dict, shot_id: str) -> None:
    shot = next((s for s in board["shots"] if s["id"].lower() == shot_id.lower()), None)
    if not shot or not shot["narration"]:
        raise EditError(f"{shot_id} has no narration line.")
    if sum(1 for s in board["shots"] if s["narration"]) == 1:
        raise EditError("This is the last narration line; the film needs at least one.")
    shot["narration"] = None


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
