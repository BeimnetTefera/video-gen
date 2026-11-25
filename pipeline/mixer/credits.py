"""End-card credits and the AI disclosure, derived from what the film actually uses.

The disclosure must stay true: if the chosen score is an imported track rather
than AI-generated, "AI-generated ... music" would be false. And anyone else's
work in the film must be credited by name, link and licence. The Mixer renders
these lines on the end card; the Studio shows a preview.
"""

from __future__ import annotations

from pipeline.audio import music


def ai_parts(board: dict) -> list[str]:
    parts = ["images", "video", "voice"]
    pick = music.chosen(board)
    if pick is None or pick.ai:          # nothing chosen yet: the plan is AI music
        parts.append("music")
    return parts


def disclosure(board: dict) -> str:
    parts = ai_parts(board)
    listed = ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"This film was made with AI-generated {listed}."


def music_credit(board: dict) -> str | None:
    c = board["providers"]["music"]["params"].get("credit")
    pick = music.chosen(board)
    if pick is not None and not pick.ai and not c:
        c = pick.credit
    if not c:
        return None
    line = f"Music: “{c['title']}” by {c['artist']} · {c.get('license_name') or c.get('license')}"
    if c.get("url"):
        line += f" · {c['url']}"
    return line


def end_card(board: dict) -> list[dict]:
    """The end-card lines to render: the author's lines, disclosure kept true, credits added."""
    lines = []
    for l in board["end_card"]["lines"]:
        l = dict(l)
        if l.get("role") == "disclosure":
            l["text"] = disclosure(board)
        lines.append(l)
    credit = music_credit(board)
    if credit and not any(l.get("role") == "credit" for l in lines):
        disc = next((l for l in lines if l.get("role") == "disclosure"), lines[-1])
        lines.append({"text": credit, "start_s": disc["start_s"], "end_s": disc["end_s"], "role": "credit"})
    return lines
