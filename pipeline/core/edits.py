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
