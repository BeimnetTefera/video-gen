"""Keyframes: one still per shot, in each aspect ratio, from a prompt built in code.

    prompt = shot.keyframe_prompt + camera + character blocks (for shot.references)
             + style block (present or flashback) + global constraints

Each keyframe is conditioned on the reference images of the characters in the
shot (FLUX.2 klein takes up to 4: input_image_0..3), and named by a hash of
everything that affects it, so editing one shot regenerates only that shot.

9:16 and 16:9 are generated as separate images, never cropped from each other.
Shots without a keyframe_prompt (the end card) are skipped.

A manifest (outputs/keyframes/manifest.json) records the current file for every
shot and ratio. The Mixer reads that, not this module.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pipeline.core import cache, imagegen, paths, retry
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.core.status import StatusError, find

MANIFEST = "manifest.json"

# Draft sizes keep each call cheap; final sizes are for the approved frames.
# Both are multiples of 16 and can be overridden in providers.keyframes.params.sizes.
DEFAULT_SIZES = {
    "draft": {"9:16": [576, 1024], "16:9": [1024, 576]},
    "final": {"9:16": [1088, 1920], "16:9": [1920, 1088]},
}

STYLE_FOR_TIMELINE = {"present": "present", "memory": "flashback"}


class KeyframeError(Exception):
    pass


def _root() -> Path:
    return sb.ROOT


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


def sizes(cfg: dict) -> dict[str, list[int]]:
    tier = "draft" if cfg["params"].get("draft", True) else "final"
    custom = (cfg["params"].get("sizes") or {}).get(tier) or {}
    return {**DEFAULT_SIZES[tier], **custom}


# ---------- plan ----------

@dataclass
class Planned:
    shot: dict
    ratio: str
    prompt: str
    width: int
    height: int
    references: list[Path]
    crops: list
    inputs: dict
    path: Path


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
    size_for = sizes(cfg)
    model = cfg["model"] if choice.mode == "real" else "mock"
    items = []
    for shot in shots:
        prompt = build_prompt(board, shot)
        chars = shot_characters(board, shot)
        refs = [_root() / c["reference"] for c in chars]
        crops = [c.get("reference_crop") for c in chars]
        for ratio in ratios:
            w, h = size_for[ratio]
            inputs = {"prompt": prompt, "model": model, "seed": shot["seed"], "size": [w, h],
                      "params": {k: v for k, v in cfg["params"].items() if k not in ("draft", "sizes")},
                      "references": refs}
            if any(crops):   # only in the hash when used, so existing uncropped frames stay valid
                inputs["reference_crops"] = crops
            path = cache.output_path(out_dir, f"{shot['id']}_{paths.ratio_tag(ratio)}", inputs, "png")
            items.append(Planned(shot, ratio, prompt, w, h, refs, crops, inputs, path))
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


def generate(board: dict, only: str | None = None, ratio: str = "both", force: bool = False,
             out_dir: Path | None = None) -> Outcome:
    """Generate keyframes. Updates shot status in memory; the caller saves the board.

    Approved shots are skipped unless --force or a single --shot is asked for.
    A used-up daily quota stops the run cleanly; what's done stays cached.
    """
    choice = registry.get(board, "keyframes")
    ratios = board["aspect_ratios"] if ratio == "both" else [ratio]
    items = plan(board, choice, ratios, only, out_dir)
    made, skipped, stopped = [], [], None
    for it in items:
        shot = it.shot
        if shot["status"] == "approved" and not force and not only:
            if shot["id"] not in skipped:
                skipped.append(shot["id"])
            continue
        missing = [p.name for p in it.references if not p.is_file()]
        if missing and choice.mode == "real":
            raise KeyframeError(f"{shot['id']}: reference image missing: {', '.join(missing)}. "
                                "Run: python -m pipeline characters --import")
        req = imagegen.ImageRequest(it.prompt, it.width, it.height, shot["seed"],
                                    label=f"{shot['id']} {it.ratio}", references=it.references,
                                    reference_crops=it.crops)
        log = {"module": "scenes", "stage": "keyframe", "shot_id": shot["id"], "model": it.inputs["model"],
               "params": {"ratio": it.ratio, "size": [it.width, it.height],
                          "references": shot["references"], **it.inputs["params"]},
               "seed": shot["seed"]}
        try:
            res = cache.get_or_generate(it.path, lambda tmp, req=req, log=log:
                                        imagegen.run(choice.provider, req, tmp, log),
                                        log=log, force=force or shot["status"] == "needs_redo")
        except retry.QuotaExceeded as e:
            stopped = str(e)
            break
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
        print(f"{m.shot_id:5} {m.ratio:5} {'cache hit' if m.cache_hit else 'generated':9}  "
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
