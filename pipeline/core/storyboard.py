"""Load, validate and save storyboard.json, the studio's only contract.

Validation runs in two layers:
1. Schema: shape and types, from schema/storyboard.schema.json.
2. Film rules the schema can't express: shot timings are continuous from 0,
   the film is 60-90 s, references point to real characters, cues fit the film.

Every command calls load() first, so a broken storyboard stops the studio
with a clear message before any model is called.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator

from pipeline import ROOT

STORYBOARD_PATH = ROOT / "storyboard.json"
SCHEMA_PATH = ROOT / "schema" / "storyboard.schema.json"
HISTORY_DIR = ROOT / "storyboard_history"

MIN_FILM_S, MAX_FILM_S = 60, 90   # the challenge's range: going over is a warning
HARD_MAX_FILM_S = 180               # beyond this the storyboard is refused
EPS = 1e-6  # tolerance when comparing float timings


@dataclass
class Issue:
    where: str     # e.g. "shots[3] (S04a).method"
    message: str

    def __str__(self) -> str:
        return f"{self.where}: {self.message}" if self.where else self.message


@dataclass
class Report:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


class StoryboardError(Exception):
    """Raised when storyboard.json can't be read or fails validation."""

    def __init__(self, path: Path, report: Report):
        self.path, self.report = path, report
        lines = [f"{path.name} is not valid ({len(report.errors)} problem(s)):"]
        lines += [f"  - {e}" for e in report.errors]
        super().__init__("\n".join(lines))


# ---------- reading ----------

def read_json(path: Path) -> dict:
    """Parse a JSON file, turning syntax errors into a readable StoryboardError."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise StoryboardError(Path(path), Report([Issue("", f"file not found: {path}")]))
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise StoryboardError(Path(path), Report([Issue(
            f"line {e.lineno}, column {e.colno}", f"invalid JSON: {e.msg}")]))


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


DEFAULT_PAUSE_S = 0.6


def migrate_narration(data: dict) -> dict:
    """Older storyboards kept one line inside each shot. Move them to the top-level `narration`
    list (id = the shot id, so their voice files keep their names). Idempotent."""
    if "narration" not in data:
        lines = []
        for s in data.get("shots", []):
            n = s.get("narration")
            if n:
                lines.append({"id": s["id"], "shot": s["id"], **{k: v for k, v in n.items()}})
            if "narration" in s:
                s["narration"] = None
        data["narration"] = sorted(lines, key=lambda l: l["start_s"])
    return data


def narration_lines(data: dict) -> list[dict]:
    """The narration lines in time order (the dicts themselves, so edits apply)."""
    migrate_narration(data)
    return sorted(data["narration"], key=lambda l: l["start_s"])


def narration_rules(data: dict) -> dict:
    r = data.get("narration_rules") or {}
    return {"pause_s": float(r.get("pause_s", DEFAULT_PAUSE_S)), "silences": [tuple(x) for x in r.get("silences", [])],
            "min_gap_s": float(r.get("min_gap_s", 0.0))}


def load(path: Path | None = None) -> dict:
    """Read and validate the storyboard. Raises StoryboardError if it fails."""
    path = Path(path or STORYBOARD_PATH)
    data = migrate_narration(read_json(path))
    report = validate(data)
    if not report.ok:
        raise StoryboardError(path, report)
    return data


# ---------- validation ----------

def _where(data: dict, parts) -> str:
    """Turn a JSON path like ['shots', 3, 'method'] into 'shots[3] (S04a).method'."""
    out, node = "", data
    for p in parts:
        if isinstance(p, int):
            out += f"[{p}]"
            try:
                node = node[p]
                if isinstance(node, dict) and "id" in node:
                    out += f" ({node['id']})"
            except (IndexError, KeyError, TypeError):
                pass
        else:
            out += f".{p}" if out else str(p)
            node = node.get(p) if isinstance(node, dict) else None
    return out


def _schema_message(err) -> str:
    v = err.validator
    if v == "required":
        missing = err.message.split("'")[1] if "'" in err.message else err.message
        return f"missing required field '{missing}'"
    if v == "enum":
        return f"{err.instance!r} is not allowed; use one of: {', '.join(map(str, err.validator_value))}"
    if v == "additionalProperties":
        return f"unknown field ({err.message.split('(')[-1].rstrip(')')})"
    if v == "type":
        return f"{err.instance!r} should be {err.validator_value}"
    if v == "oneOf" and err.path and err.path[-1] == "narration":
        return "narration must be null or {\"text\": ..., \"start_s\": ...}"
    return err.message


def schema_issues(data: dict) -> list[Issue]:
    validator = Draft202012Validator(load_schema())
    errors = sorted(validator.iter_errors(data), key=lambda e: list(map(str, e.absolute_path)))
    return [Issue(_where(data, e.absolute_path), _schema_message(e)) for e in errors]


def film_issues(data: dict) -> Report:
    """Rules about the film itself, checked only once the schema passes."""
    r = Report()
    shots = data["shots"]

    # Unique ids
    for kind, items in (("shot", shots), ("character", data["characters"])):
        seen = set()
        for it in items:
            if it["id"] in seen:
                r.errors.append(Issue(kind + "s", f"duplicate {kind} id {it['id']}"))
            seen.add(it["id"])

    # Continuous timeline from 0
    expected = 0.0
    for i, s in enumerate(shots):
        where = f"shots[{i}] ({s['id']}).start_s"
        if abs(s["start_s"] - expected) > EPS:
            gap = "gap" if s["start_s"] > expected else "overlap"
            r.errors.append(Issue(where, f"is {s['start_s']} but the previous shot ends at {expected} ({gap})"))
        expected = s["start_s"] + s["duration_s"]

    total = expected
    if not MIN_FILM_S - EPS <= total <= HARD_MAX_FILM_S + EPS:
        r.errors.append(Issue("shots", f"film is {total:g} s; it must be {MIN_FILM_S}-{HARD_MAX_FILM_S} s"))
    elif total > MAX_FILM_S + EPS:
        r.warnings.append(Issue("shots", f"film is {total:g} s, over the challenge's {MIN_FILM_S}-{MAX_FILM_S} s "
                                         "(the author's choice, D-87)"))
    if abs(total - data["duration_target_s"]) > 0.5:
        r.warnings.append(Issue("duration_target_s",
                                f"target is {data['duration_target_s']:g} s but shots add up to {total:g} s"))

    # Shot content rules
    char_ids = {c["id"] for c in data["characters"]}
    for i, s in enumerate(shots):
        tag = f"shots[{i}] ({s['id']})"
        for ref in s["references"]:
            if ref not in char_ids:
                r.errors.append(Issue(f"{tag}.references", f"{ref} is not a defined character"))
        if s["method"] in ("WAN", "KB") and not s["keyframe_prompt"]:
            r.errors.append(Issue(f"{tag}.keyframe_prompt", f"{s['method']} shots need a keyframe prompt"))
        if s["method"] == "WAN" and not s["motion_prompt"]:
            r.errors.append(Issue(f"{tag}.motion_prompt", "WAN shots need a motion prompt"))
        if s["method"] != "WAN" and s["motion_prompt"]:
            r.warnings.append(Issue(f"{tag}.motion_prompt", "only WAN shots use a motion prompt; it will be ignored"))
        n = s["narration"]
        if n and "narration" in data:
            r.errors.append(Issue(f"{tag}.narration", "narration lives in the top-level `narration` list; "
                                                      "set this to null"))
        if n and not 0 <= n["start_s"] < total:
            r.errors.append(Issue(f"{tag}.narration.start_s", f"{n['start_s']:g} is outside the film (0-{total:g} s)"))

    # Narration lines: unique ids, real shots, inside the film, in order, never starting in a silence
    if "narration" in data:
        ids = {s["id"] for s in shots}
        rules = narration_rules(data)
        seen: set[str] = set()
        prev = None
        for i, line in enumerate(data["narration"]):
            where = f"narration[{i}] ({line['id']})"
            if line["id"] in seen:
                r.errors.append(Issue(where, f"duplicate id {line['id']}"))
            seen.add(line["id"])
            if line["shot"] not in ids:
                r.errors.append(Issue(f"{where}.shot", f"{line['shot']} is not a shot"))
            if not 0 <= line["start_s"] < total:
                r.errors.append(Issue(f"{where}.start_s", f"{line['start_s']:g} is outside the film (0-{total:g} s)"))
            if prev is not None and line["start_s"] <= prev:
                r.errors.append(Issue(f"{where}.start_s", f"{line['start_s']:g} must be after the previous line "
                                                         f"({prev:g}); keep lines in time order"))
            prev = line["start_s"]
            for a, b in rules["silences"]:
                if a <= line["start_s"] < b:
                    r.errors.append(Issue(f"{where}.start_s", f"{line['start_s']:g} is inside the silence {a:g}-{b:g} s"))

    # Music cues: inside the film, in order, not overlapping
    prev_end = 0.0
    for i, c in enumerate(data["music_cues"]):
        where = f"music_cues[{i}]"
        if c["end_s"] <= c["start_s"]:
            r.errors.append(Issue(where, "end_s must be after start_s"))
        if c["start_s"] < prev_end - EPS:
            r.errors.append(Issue(where, f"starts at {c['start_s']:g}, before the previous cue ends ({prev_end:g})"))
        if c["end_s"] > total + EPS:
            r.errors.append(Issue(where, f"ends at {c['end_s']:g}, after the film ends ({total:g})"))
        prev_end = c["end_s"]

    # End card lines inside the film
    for i, line in enumerate(data["end_card"]["lines"]):
        where = f"end_card.lines[{i}]"
        if line["end_s"] <= line["start_s"]:
            r.errors.append(Issue(where, "end_s must be after start_s"))
        if line["end_s"] > total + EPS:
            r.errors.append(Issue(where, f"ends at {line['end_s']:g}, after the film ends ({total:g})"))

    # A generated or approved character must have its reference image on disk
    for i, c in enumerate(data["characters"]):
        if c["status"] in ("generated", "approved") and not (ROOT / c["reference"]).is_file():
            r.errors.append(Issue(f"characters[{i}] ({c['id']}).reference",
                                  f"{c['status']}, but {c['reference']} doesn't exist"))
    return r


def validate(data: dict) -> Report:
    """Schema first; film rules only if the shape is right."""
    issues = schema_issues(data)
    if issues:
        return Report(errors=issues)
    return film_issues(data)


def summary(data: dict) -> str:
    shots = data["shots"]
    total = shots[-1]["start_s"] + shots[-1]["duration_s"]
    lines = len(data["narration"]) if "narration" in data else sum(1 for s in shots if s["narration"])
    modes = " ".join(f"{k}={v['mode']}" for k, v in data["providers"].items())
    return (f"{len(shots)} shots · {total:g} s · {lines} narration lines · "
            f"{len(data['characters'])} characters · language {data['language']}\n"
            f"providers: {modes}")


# ---------- saving ----------

def save(data: dict, path: Path | None = None, history_dir: Path | None = None) -> Path | None:
    """Validate, keep a timestamped copy of the current file, then write.

    Returns the history copy's path (None if there was no previous file).
    Never writes an invalid storyboard.
    """
    path = Path(path or STORYBOARD_PATH)
    # History lives beside the file it backs up, so saving a copy elsewhere
    # (tests, an Amharic version) never touches the main history folder.
    history_dir = Path(history_dir or path.parent / HISTORY_DIR.name)
    report = validate(data)
    if not report.ok:
        raise StoryboardError(path, report)

    backup = None
    if path.exists():
        history_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = history_dir / f"{path.stem}_{stamp}.json"
        shutil.copy2(path, backup)

    # Write to a temp file and swap it in, so a crash never leaves half a file.
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return backup


# ---------- command ----------

def cmd_validate(args) -> int:
    path = Path(args.storyboard)
    try:
        data = load(path)
    except StoryboardError as e:
        print(e)
        return 1
    print(f"{path.name} is valid · {summary(data)}")
    for w in validate(data).warnings:
        print(f"  warning: {w}")
    # With voice files made, check the REAL durations too: no overlaps, nothing in a silence.
    from pipeline.audio import narration
    try:
        manifest = narration.write_manifest(data)
    except Exception:  # noqa: BLE001 - no narration yet / mock: the static checks above are all there is
        return 0
    if any(l["file"] for l in manifest["lines"]):
        rows, problems = narration.timing_report(data, manifest)
        print(narration.timing_table(rows))
        if problems:
            print("Narration timing FAILED:\n  " + "\n  ".join(problems))
            return 1
    return 0
