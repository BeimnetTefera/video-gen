"""Status lifecycle and the status table.

    draft --generate--> generated --approve--> approved
                            |  ^                  |
                       redo v  | generate        | redo
                         needs_redo <-------------+

Generating sets "generated" (done by each module). approve and redo are set by
the user here. needs_redo also tells the next run to regenerate that item.
"""

from __future__ import annotations

import difflib
from pathlib import Path

from pipeline.core import paths, providers
from pipeline.core import storyboard as sb


class StatusError(Exception):
    pass


def find(board: dict, item_id: str) -> tuple[str, dict]:
    """Find a shot or character by id (case-insensitive)."""
    for kind, items in (("shot", board["shots"]), ("character", board["characters"])):
        for it in items:
            if it["id"].lower() == item_id.lower():
                return kind, it
    ids = [s["id"] for s in board["shots"]] + [c["id"] for c in board["characters"]]
    near = difflib.get_close_matches(item_id, ids, n=3)
    hint = f" Did you mean {', '.join(near)}?" if near else ""
    raise StatusError(f"No shot or character called '{item_id}'.{hint}")


def set_status(board: dict, item_id: str, action: str) -> tuple[str, str, str]:
    """Apply approve or redo in memory. Returns (id, old, new)."""
    kind, item = find(board, item_id)
    old = item["status"]
    if action == "approve":
        if old == "draft":
            raise StatusError(f"{item['id']} has nothing generated yet, so there is nothing to approve.")
        new = "approved"
    elif action == "redo":
        if old == "draft":
            raise StatusError(f"{item['id']} is still a draft; it will be generated on the next run anyway.")
        new = "needs_redo"
    else:
        raise ValueError(action)
    item["status"] = new
    return item["id"], old, new


def _change(args, action: str) -> int:
    board = args.board
    try:
        item_id, old, new = set_status(board, args.id, action)
    except StatusError as e:
        print(e)
        return 1
    if old == new:
        print(f"{item_id} is already {new}.")
        return 0
    sb.save(board, Path(args.storyboard))
    print(f"{item_id}: {old} -> {new}")
    if new == "needs_redo":
        print("It will be regenerated on the next run.")
    return 0


def cmd_approve(args) -> int:
    return _change(args, "approve")


def cmd_redo(args) -> int:
    return _change(args, "redo")


# ---------- what exists on disk ----------

def find_assets(board: dict, shot: dict) -> dict:
    """Which outputs exist for a shot, by file name prefix.

    Until the generating modules exist this checks for any file for the shot.
    From step 6/8 onward each module also checks the hash matches the current inputs.
    """
    sid = shot["id"]

    return {
        "keyframe": _current_keyframes(board, shot),
        "clip": _current_clips(board, shot),
        # the lines that play over this shot: "yes" when each has a voice file
        "narration": (None if not (mine := [l for l in sb.narration_lines(board) if l["shot"] == sid])
                      else all(any(paths.NARRATION.glob(f"{l['id']}_*.wav")) for l in mine)),
    }


def _current_keyframes(board: dict, shot: dict) -> list[str]:
    """Ratios whose keyframe matches the shot's current inputs (a stale hash doesn't count)."""
    from pipeline.scenes import keyframes  # late import: keyframes uses this module
    if not keyframes.needs_keyframe(shot):
        return []
    choice = providers.choose(board, "keyframes")
    items = keyframes.plan(board, choice, board["aspect_ratios"], only=shot["id"])
    return [it.ratio for it in items if it.path.is_file()]


def _current_clips(board: dict, shot: dict) -> list[str]:
    """Ratios whose clip matches the current inputs, e.g. ["9:16 kb", "16:9 wan"]."""
    from pipeline.scenes import shots  # late import: shots uses this module
    if not shots.needs_clip(shot):
        return []
    short = {"fit_blur": "blur", "manual": "own", "wan": "wan", "ken_burns": "kb", "placeholder": "mock"}
    return [f"{it.ratio} {short[it.source]}" for it in shots.plan(board, only=shot["id"]) if it.path.is_file()]


# ---------- the table ----------

def _mmss(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


def _ratios_cell(found: list[str], needed: bool) -> str:
    if not needed:
        return "n/a"
    return " ".join(found) if found else "-"


def status_table(board: dict) -> str:
    rows = [("shot", "time", "timeline", "method", "status", "keyframe", "clip", "narration")]
    for s in board["shots"]:
        a = find_assets(board, s)
        needs_kf = s["keyframe_prompt"] is not None
        narr = "n/a" if a["narration"] is None else ("yes" if a["narration"] else "missing")
        rows.append((
            s["id"], f"{_mmss(s['start_s'])}-{_mmss(s['start_s'] + s['duration_s'])}",
            s["timeline"], s["method"], s["status"],
            _ratios_cell(a["keyframe"], needs_kf), _ratios_cell(a["clip"], s["timeline"] != "end_card"), narr,
        ))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    fmt = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip()  # noqa: E731
    lines = [fmt(rows[0]), fmt(tuple("-" * w for w in widths))] + [fmt(r) for r in rows[1:]]

    lines.append("")
    lines.append("characters: " + "   ".join(f"{c['id']} {c['status']}" for c in board["characters"]))

    counts: dict[str, int] = {}
    for s in board["shots"]:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    order = ["draft", "generated", "approved", "needs_redo"]
    lines.append("shots: " + ", ".join(f"{counts[k]} {k}" for k in order if k in counts))

    modes = []
    for stage in providers.STAGES:
        c = providers.choose(board, stage)
        modes.append(f"{stage}={c.mode}" + ("*" if c.reason else ""))
    lines.append("modes: " + " ".join(modes))
    notes = [providers.choose(board, st).reason for st in providers.STAGES]
    lines += [f"  * {n}" for n in notes if n]
    return "\n".join(lines)


def cmd_status(args) -> int:
    print(status_table(args.board))
    return 0
