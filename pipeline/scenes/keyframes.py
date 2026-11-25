"""Keyframes: one picture per shot, framed for each aspect ratio.

    prompt = shot.keyframe_prompt + camera + character blocks (for shot.references)
             + style block (present or flashback) + global constraints

Each shot gets ONE square master image from the image model, conditioned on the
reference images of its characters (FLUX.2 klein takes up to 4: input_image_0..3).
The 9:16 and 16:9 keyframes are crops of that same master, so both versions of
the film show the same picture; only the framing changes (CLAUDE.md section 5).
The crop is centred unless the shot says otherwise (`framing`).

    outputs/keyframes/masters/S03_master_<hash>.png     the generated image
    outputs/keyframes/S03_9x16_<hash>.png                its vertical crop
    outputs/keyframes/S03_16x9_<hash>.png                its horizontal crop

Everything is named by a hash of what affects it, so editing one shot
regenerates only that shot. Shots without a keyframe_prompt (the end card) are
skipped. A manifest (outputs/keyframes/manifest.json) records the current file
for every shot and ratio; the Mixer and the Kaggle notebook read that.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from pipeline.core import cache, imagegen, paths, retry
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.core.status import StatusError, find

MANIFEST = "manifest.json"

# Side of the square master. Draft keeps each call cheap; final is for approved frames.
# Crops: 16:9 = side x side*9/16, 9:16 = side*9/16 x side (1024 -> 1024x576 and 576x1024).
MASTER_SIDE = {"draft": 1024, "final": 1536}
RATIO_SHAPE = {"16:9": (16, 9), "9:16": (9, 16)}
CROP_VERSION = 1

STYLE_FOR_TIMELINE = {"present": "present", "memory": "flashback"}


class KeyframeError(Exception):
    pass


def _root() -> Path:
    return sb.ROOT


def masters_dir() -> Path:
    return paths.KEYFRAMES / "masters"


# ---------- prompt ----------

def needs_keyframe(shot: dict) -> bool:
    return bool(shot.get("keyframe_prompt"))


def shot_characters(board: dict, shot: dict) -> list[dict]:
    by_id = {c["id"]: c for c in board["characters"]}
    missing = [r for r in shot["references"] if r not in by_id]
    if missing:
        raise KeyframeError(f"{shot['id']} uses {', '.join(missing)}, which is not in characters.")
    return [by_id[r] for r in shot["references"]][:imagegen.MAX_REFERENCES]


def build_prompt(board: dict, shot: dict) -> str:
    """The full keyframe prompt. Same function for every shot; no hand-written prompts."""
    styles = board["style_blocks"]
    style = styles[STYLE_FOR_TIMELINE.get(shot["timeline"], "present")]
    parts = [shot["keyframe_prompt"].rstrip(". ") + ".", f"Camera: {shot['camera']}."]
    chars = shot_characters(board, shot)
    if chars:
        blocks = [f"{c['label']} ({c['description']}), as in reference image {i + 1}"
                  for i, c in enumerate(chars)]
        parts.append("Characters: " + "; ".join(blocks) + ".")
    parts.append(style.rstrip(".") + ".")
    parts.append(styles["global_constraints"].rstrip(".") + ".")
    return " ".join(parts)


def master_side(cfg: dict) -> int:
    tier = "draft" if cfg["params"].get("draft", True) else "final"
    return int((cfg["params"].get("master_side") or {}).get(tier, MASTER_SIDE[tier]))


def crop_box(side: int, ratio: str, focus: float = 0.5) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of a ratio's crop inside a square master.
    focus slides the crop: x centre for 9:16, y centre for 16:9 (0 = left/top, 1 = right/bottom)."""
    a, b = RATIO_SHAPE[ratio]
    if a >= b:                                   # wide: full width, a band of the height
        w, h = side, round(side * b / a)
        top = round(min(max(focus * side - h / 2, 0), side - h))
        return 0, top, w, top + h
    w, h = round(side * a / b), side             # tall: full height, a column of the width
    left = round(min(max(focus * side - w / 2, 0), side - w))
    return left, 0, left + w, h


# Default crop centres. 16:9 sits a little above the middle: in a square frame people's heads
# are in the upper part, and a centred band cuts them off (seen in the first masters, D-76).
DEFAULT_FOCUS = {"9:16": 0.5, "16:9": 0.42}


def focus_for(shot: dict, ratio: str) -> float:
    return float((shot.get("framing") or {}).get(ratio, DEFAULT_FOCUS[ratio]))


# ---------- plan ----------

@dataclass
class Planned:
    shot: dict
    ratio: str
    prompt: str
    width: int                # of this ratio's crop
    height: int
    references: list[Path]
    crops: list
    inputs: dict              # what the crop depends on (includes the master's name)
    path: Path                # this ratio's keyframe
    master_inputs: dict
    master: Path
    side: int
    box: tuple[int, int, int, int]


def plan(board: dict, choice: registry.Choice, ratios: list[str], only: str | None = None,
         out_dir: Path | None = None) -> list[Planned]:
    out_dir = Path(out_dir or paths.KEYFRAMES)
    if only:
        kind, shot = find(board, only)
        if kind != "shot":
            raise StatusError(f"{only} is a character. Use: python -m pipeline characters --id {only}")
        if not needs_keyframe(shot):
            raise KeyframeError(f"{shot['id']} has no keyframe_prompt ({shot['camera']}); nothing to generate.")
        shots = [shot]
    else:
        shots = [s for s in board["shots"] if needs_keyframe(s)]

    cfg = choice.config
    side = master_side(cfg)
    model = cfg["model"] if choice.mode == "real" else "mock"
    params = {k: v for k, v in cfg["params"].items() if k not in ("draft", "sizes", "master_side")}
    items = []
    for shot in shots:
        prompt = build_prompt(board, shot)
        chars = shot_characters(board, shot)
        refs = [_root() / c["reference"] for c in chars]
        crops = [c.get("reference_crop") for c in chars]
        m_inputs = {"prompt": prompt, "model": model, "seed": shot["seed"], "size": [side, side],
                    "params": params, "references": refs}
        if any(crops):
            m_inputs["reference_crops"] = crops
        master = cache.output_path(out_dir / "masters", f"{shot['id']}_master", m_inputs, "png")
        for ratio in ratios:
            box = crop_box(side, ratio, focus_for(shot, ratio))
            inputs = {"master": master.name, "ratio": ratio, "box": list(box), "crop": CROP_VERSION}
            path = cache.output_path(out_dir, f"{shot['id']}_{paths.ratio_tag(ratio)}", inputs, "png")
            items.append(Planned(shot, ratio, prompt, box[2] - box[0], box[3] - box[1], refs, crops,
                                 inputs, path, m_inputs, master, side, box))
    return items


# ---------- generate ----------

@dataclass
class Made:
    shot_id: str
    ratio: str
    path: Path
    cache_hit: bool


@dataclass
class Outcome:
    made: list[Made]
    skipped: list[str]          # approved shots left alone
    stopped: str | None         # why the run stopped early (quota), else None
    note: str | None            # mock fallback reason, if any


def _crop(master: Path, box: tuple[int, int, int, int], out: Path) -> dict:
    Image.open(master).convert("RGB").crop(box).save(out, format="PNG")
    return {}


def generate(board: dict, only: str | None = None, ratio: str = "both", force: bool = False,
             out_dir: Path | None = None) -> Outcome:
    """Generate one master per shot, then crop it per ratio. Updates shot status in memory;
    the caller saves the board. Approved shots are skipped unless --force or a single --shot.
    A used-up daily quota stops the run cleanly; what's done stays cached."""
    choice = registry.get(board, "keyframes")
    ratios = board["aspect_ratios"] if ratio == "both" else [ratio]
    items = plan(board, choice, ratios, only, out_dir)
    made, skipped, stopped = [], [], None
    masters_done: set[str] = set()
    for it in items:
        shot = it.shot
        if shot["status"] == "approved" and not force and not only:
            if shot["id"] not in skipped:
                skipped.append(shot["id"])
            continue
        redo = force or shot["status"] == "needs_redo"
        if shot["id"] not in masters_done:
            missing = [p.name for p in it.references if not p.is_file()]
            if missing and choice.mode == "real":
                raise KeyframeError(f"{shot['id']}: reference image missing: {', '.join(missing)}. "
                                    "Run: python -m pipeline characters --import")
            req = imagegen.ImageRequest(it.prompt, it.side, it.side, shot["seed"],
                                        label=f"{shot['id']} master", references=it.references,
                                        reference_crops=it.crops)
            log = {"module": "scenes", "stage": "keyframe", "shot_id": shot["id"],
                   "model": it.master_inputs["model"],
                   "params": {"ratio": "master", "size": [it.side, it.side], "references": shot["references"],
                              **it.master_inputs["params"]},
                   "seed": shot["seed"]}
            try:
                cache.get_or_generate(it.master, lambda tmp, req=req, log=log:
                                      imagegen.run(choice.provider, req, tmp, log), log=log, force=redo)
            except retry.QuotaExceeded as e:
                stopped = str(e)
                break
            masters_done.add(shot["id"])
        log = {"module": "scenes", "stage": "keyframe_crop", "shot_id": shot["id"], "model": "crop",
               "params": {"ratio": it.ratio, "box": list(it.box)}, "seed": shot["seed"]}
        res = cache.get_or_generate(it.path, lambda tmp, it=it: _crop(it.master, it.box, tmp), log=log, force=redo)
        made.append(Made(shot["id"], it.ratio, res.path, res.cache_hit))
        if not (res.cache_hit and shot["status"] == "approved"):
            shot["status"] = "generated"
    return Outcome(made, skipped, stopped, choice.reason)


# ---------- manifest ----------

def write_manifest(board: dict, out_dir: Path | None = None) -> dict:
    """The current keyframe for every shot and ratio, or null if it isn't made yet.
    Never generates anything; safe to call from the Studio at any time."""
    out_dir = Path(out_dir or paths.KEYFRAMES)
    choice = registry.choose(board, "keyframes")
    entries = {}
    for it in plan(board, choice, board["aspect_ratios"], out_dir=out_dir):
        e = entries.setdefault(it.shot["id"], {"status": it.shot["status"], "method": it.shot["method"],
                                               "master": it.master.name if it.master.is_file() else None,
                                               "files": {}})
        e["files"][it.ratio] = it.path.name if it.path.is_file() else None
    manifest = {"mode": choice.mode, "complete": all(f for e in entries.values() for f in e["files"].values()),
                "shots": entries}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


# ---------- command ----------

def cmd_keyframes(args) -> int:
    board, path = args.board, Path(args.storyboard)
    try:
        out = generate(board, only=args.shot, ratio=args.ratio, force=args.force)
    except (KeyframeError, StatusError) as e:
        print(e)
        return 1
    except Exception as e:  # provider failure after retries: keep what's done
        sb.save(board, path)
        write_manifest(board)
        print(f"Keyframes failed: {type(e).__name__}: {e}\nFrames already made are cached. Details in runs.jsonl.")
        return 1
    sb.save(board, path)
    manifest = write_manifest(board)
    if out.note:
        print(out.note)
    for m in out.made:
        print(f"{m.shot_id:5} {m.ratio:5} {'cache hit' if m.cache_hit else 'cropped':9}  "
              f"{m.path.relative_to(_root()).as_posix() if m.path.is_relative_to(_root()) else m.path}")
    if out.skipped:
        print(f"Skipped (already approved): {', '.join(out.skipped)}. Use --force or --shot ID to remake one.")
    missing = [f"{sid} {r}" for sid, e in manifest["shots"].items() for r, f in e["files"].items() if not f]
    if out.stopped:
        print(f"\nStopped: {out.stopped}\n{len(missing)} keyframes still to make. Run the same command "
              "after the allowance resets; finished frames are cached and skipped.")
        return 0
    if missing:
        print(f"Still missing: {', '.join(missing)}")
    print("Review the frames, then: python -m pipeline approve S03  (or redo S03)")
    return 0
