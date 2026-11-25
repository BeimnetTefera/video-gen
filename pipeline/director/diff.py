"""A readable diff between two storyboards.

Shots and characters are matched by id, not position, so inserting a shot shows
as one added shot instead of every later shot "changing". Changes to memory
shots (the author's real events) are flagged for a careful read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MAX_VALUE = 90


@dataclass
class Change:
    path: str          # e.g. "S07.narration.text" or "providers.director.mode"
    old: Any
    new: Any
    memory: bool = False   # touches a shot with timeline "memory"

    @property
    def kind(self) -> str:
        if self.old is _MISSING:
            return "added"
        if self.new is _MISSING:
            return "removed"
        return "changed"


class _Missing:
    def __repr__(self):
        return "(none)"


_MISSING = _Missing()


def _walk(old: Any, new: Any, path: str, out: list[Change], memory: bool) -> None:
    if isinstance(old, dict) and isinstance(new, dict):
        for k in list(old) + [k for k in new if k not in old]:
            _walk(old.get(k, _MISSING), new.get(k, _MISSING), f"{path}.{k}" if path else k, out, memory)
    elif old != new:
        out.append(Change(path, old, new, memory))


def _by_id(old_list: list, new_list: list, prefix: str, out: list[Change], is_shot: bool,
           memory_shots: set | None = None) -> None:
    old_map = {x["id"]: x for x in old_list}
    new_map = {x["id"]: x for x in new_list}
    for i in list(old_map) + [i for i in new_map if i not in old_map]:
        o, n = old_map.get(i, _MISSING), new_map.get(i, _MISSING)
        mem = (is_shot and any(x is not _MISSING and x.get("timeline") == "memory" for x in (o, n))) or             bool(memory_shots and any(x is not _MISSING and x.get("shot") in memory_shots for x in (o, n)))
        label = f"{prefix}{i}"
        if o is _MISSING or n is _MISSING:
            out.append(Change(label, o, n, mem))
        else:
            _walk(o, n, label, out, mem)
    old_order = [x for x in old_map if x in new_map]
    new_order = [x for x in new_map if x in old_map]
    if old_order != new_order:
        out.append(Change(f"{prefix}order".rstrip("."), old_order, new_order, False))


def diff(old: dict, new: dict) -> list[Change]:
    out: list[Change] = []
    for key in list(old) + [k for k in new if k not in old]:
        o, n = old.get(key, _MISSING), new.get(key, _MISSING)
        if key == "shots" and isinstance(o, list) and isinstance(n, list):
            _by_id(o, n, "", out, is_shot=True)
        elif key == "narration" and isinstance(o, list) and isinstance(n, list):
            # lines over memory shots tell the real story: flag them like memory shots
            memory = {s["id"] for s in (old.get("shots") or []) + (new.get("shots") or [])
                      if s.get("timeline") == "memory"}
            _by_id(o, n, "narration.", out, is_shot=False, memory_shots=memory)
        elif key == "characters" and isinstance(o, list) and isinstance(n, list):
            _by_id(o, n, "characters.", out, is_shot=False)
        else:
            _walk(o, n, key, out, False)
    return out


def _short(v: Any) -> str:
    if isinstance(v, dict) and "id" in v:
        return f"shot {v['id']}" if "start_s" in v else f"character {v['id']}"
    s = repr(v)
    return s if len(s) <= MAX_VALUE else s[: MAX_VALUE - 3] + "..."


def format_diff(changes: list[Change]) -> str:
    if not changes:
        return "No changes."
    lines = []
    for c in changes:
        flag = "  [memory shot: check no facts were added]" if c.memory else ""
        if c.kind == "added":
            lines.append(f"+ {c.path}: {_short(c.new)}{flag}")
        elif c.kind == "removed":
            lines.append(f"- {c.path}: {_short(c.old)}{flag}")
        else:
            lines.append(f"~ {c.path}{flag}\n    was: {_short(c.old)}\n    now: {_short(c.new)}")
    shots = sorted({c.path.split(".")[0] for c in changes if c.path[:1] == "S"})
    lines.append("")
    lines.append(f"{len(changes)} change(s)" + (f" in {', '.join(shots)}" if shots else ""))
    if any(c.memory for c in changes):
        lines.append("Some changes touch memory shots, which show real events. Read them carefully.")
    return "\n".join(lines)
