"""Shots: one moving clip per shot and aspect ratio, always.

For each shot the best available source wins:

    0. manual      the author's own clip (shot.clip_file, e.g. made in Veo)
    1. wan         a Wan 2.2 clip made on Kaggle and merged into outputs/shots/wan/
                   (WAN shots only, and only if its hash matches the current keyframe)
    2. ken_burns   a slow FFmpeg zoompan move over the current keyframe
    3. placeholder a Ken Burns move over a grey labelled still, when no keyframe exists

Every clip is normalised to the film's size, 24 fps and the shot's exact length,
with no audio, so the Mixer only has to join them. Clips are named by a hash of
their source file and settings: remake one keyframe and only that shot's clip
is rebuilt. The end card has no clip; the Mixer draws it.

A manifest (outputs/shots/manifest.json) records, per shot and ratio, the clip
and its source. The Mixer reads that, not this module.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

from pipeline.core import cache, ffmpeg, imagegen, paths
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.core.status import StatusError, find
from pipeline.scenes import keyframes, motion

MANIFEST = "manifest.json"
DEFAULT_SIZES = {"9:16": [1080, 1920], "16:9": [1920, 1080]}
UPSCALE = 2            # zoompan works on a 2x larger still, so slow moves don't judder
ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-an"]
RENDER_VERSION = 1     # bump when the render recipe changes, so cached clips are rebuilt


class ShotsError(Exception):
    pass


def _root() -> Path:
    return sb.ROOT


def wan_dir() -> Path:
    return paths.SHOTS / "wan"


def film_sizes(board: dict) -> dict[str, list[int]]:
    return {**DEFAULT_SIZES, **(board["providers"]["mixer"]["params"].get("sizes") or {})}


def needs_clip(shot: dict) -> bool:
    return shot["timeline"] != "end_card"


# ---------- Ken Burns ----------

def ken_burns_filter(kb: dict, width: int, height: int, frames: int, fps: int) -> str:
    """zoompan over a still pre-scaled UPSCALE times. Eased (smoothstep) so moves start and stop softly."""
    z = max(1.0, float(kb.get("zoom", 1.0)))
    d = kb.get("direction", "none")
    p = f"(on/{max(frames - 1, 1)})"
    e = f"({p}*{p}*(3-2*{p}))"
    cx, cy = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    zoom, x, y = {
        "in":    (f"1+{z - 1:.4f}*{e}", cx, cy),
        "out":   (f"{z:.4f}-{z - 1:.4f}*{e}", cx, cy),
        "left":  (f"{z:.4f}", f"(iw-iw/zoom)*(1-{e})", cy),
        "right": (f"{z:.4f}", f"(iw-iw/zoom)*{e}", cy),
        "up":    (f"{z:.4f}", cx, f"(ih-ih/zoom)*(1-{e})"),
        "down":  (f"{z:.4f}", cx, f"(ih-ih/zoom)*{e}"),
    }.get(d, ("1", "0", "0"))
    big_w, big_h = width * UPSCALE, height * UPSCALE
    return (f"scale={big_w}:{big_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={big_w}:{big_h},"
            f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames}:s={width}x{height}:fps={fps},"
            f"format=yuv420p")


def render_ken_burns(still: Path, kb: dict, width: int, height: int, duration: float, fps: int, out: Path) -> None:
    frames = max(1, round(duration * fps))
    ffmpeg.run(["-y", "-i", still, "-vf", ken_burns_filter(kb, width, height, frames, fps),
                "-frames:v", frames, "-r", fps, *ENCODE, out], f"Ken Burns {out.name}")


def normalise_clip(src: Path, width: int, height: int, duration: float, fps: int, out: Path,
                   start: float = 0.0) -> None:
    """Fit a Wan or own clip to the film: from `start`, fill the frame (no stretch), 24 fps,
    hold the last frame if short."""
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={width}:{height},fps={fps},tpad=stop_mode=clone:stop_duration={duration},format=yuv420p")
    ffmpeg.run(["-y", *(["-ss", f"{start:.3f}"] if start else []), "-i", src, "-vf", vf, "-t", f"{duration:.3f}", "-r", fps, *ENCODE, out],
               f"normalise {out.name}")


VERTICAL_MODES = ("crop", "fit_blur")


def vertical_mode(board: dict) -> str:
    """How tall frames are made: 'crop' (the shot's own 9:16 crop) or 'fit_blur' (the whole 16:9
    clip in the middle, a blurred, darkened copy filling above and below; E-14)."""
    m = board["providers"]["mixer"]["params"].get("vertical", "crop")
    if m not in VERTICAL_MODES:
        raise ShotsError(f"providers.mixer.params.vertical is {m!r}; use one of {', '.join(VERTICAL_MODES)}")
    return m


def render_fit_blur(src: Path, width: int, height: int, fps: int, out: Path) -> None:
    """The wide clip fitted to the frame's width, over a blurred, darkened, enlarged copy of itself."""
    r = max(1, min(24, min(width, height) // 8))      # boxblur's radius must fit the (half-size) chroma plane
    fc = (f"[0:v]split[a][b];"
          f"[a]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
          f"boxblur={r}:2,eq=brightness=-0.12:saturation=0.8[bg];"
          f"[b]scale={width}:-2:flags=lanczos[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2,fps={fps},format=yuv420p[v]")
    ffmpeg.run(["-y", "-i", src, "-filter_complex", fc, "-map", "[v]", "-r", fps, *ENCODE, out],
               f"fit_blur {out.name}")


# ---------- plan ----------

@dataclass
class Planned:
    shot: dict
    ratio: str
    source: str              # manual | wan | ken_burns | placeholder | fit_blur
    source_file: Path | None # None for placeholder (made on demand)
    width: int
    height: int
    inputs: dict
    path: Path
    wan_expected: Path | None = None   # where a Wan clip would be, for WAN shots
    base: "Planned | None" = None      # fit_blur: the 16:9 clip this vertical one is made from


def _keyframe_index(board: dict) -> dict[tuple[str, str], Path]:
    choice = registry.choose(board, "keyframes")
    return {(it.shot["id"], it.ratio): it.path
            for it in keyframes.plan(board, choice, board["aspect_ratios"]) if it.path.is_file()}


def plan(board: dict, ratios: list[str] | None = None, only: str | None = None,
         out_dir: Path | None = None) -> list[Planned]:
    out_dir = Path(out_dir or paths.SHOTS)
    ratios = ratios or board["aspect_ratios"]
    if only:
        kind, shot = find(board, only)
        if kind != "shot":
            raise StatusError(f"{only} is a character, not a shot.")
        if not needs_clip(shot):
            raise ShotsError(f"{shot['id']} is the end card; the Mixer draws it, no clip needed.")
        shots = [shot]
    else:
        shots = [s for s in board["shots"] if needs_clip(s)]

    kf = _keyframe_index(board)
    sizes = film_sizes(board)
    fps = int(board["providers"]["mixer"]["params"].get("fps", 24))
    vertical = vertical_mode(board)
    items = []

    def one(shot, ratio):
        w, h = sizes[ratio]
        key = kf.get((shot["id"], ratio))
        wan = None
        if key and shot["method"] == "WAN" and shot.get("motion_prompt"):
            wan = cache.output_path(wan_dir(), f"{shot['id']}_{paths.ratio_tag(ratio)}",
                                    motion.wan_inputs(board, shot, ratio, key), "mp4")
        own = _root() / shot["clip_file"] if shot.get("clip_file") else None
        if own and own.is_file():
            source, src = "manual", own
        elif wan and wan.is_file():
            source, src = "wan", wan
        elif key:
            source, src = "ken_burns", key
        else:
            source, src = "placeholder", None
        inputs = {"source": source, "file": src if src else f"placeholder {shot['id']} {ratio}",
                  "size": [w, h], "fps": fps, "duration": shot["duration_s"],
                  "render": RENDER_VERSION}
        if source == "manual":
            inputs["clip_in_s"] = float(shot.get("clip_in_s", 0))
        elif source != "wan":
            inputs["ken_burns"] = shot["ken_burns"]
        path = cache.output_path(out_dir, f"{shot['id']}_{paths.ratio_tag(ratio)}", inputs, "mp4")
        return Planned(shot, ratio, source, src, w, h, inputs, path, wan)

    for shot in shots:
        wide = None
        for ratio in sorted(ratios, key=lambda r: r != "16:9"):     # 16:9 first: fit_blur builds on it
            if ratio == "16:9" or vertical == "crop":
                it = one(shot, ratio)
                wide = it if ratio == "16:9" else wide
            else:                                  # the whole wide clip, blurred copy behind it
                wide = wide or one(shot, "16:9")
                w, h = sizes[ratio]
                inputs = {"source": "fit_blur", "from": wide.path.name, "size": [w, h], "fps": fps,
                          "duration": shot["duration_s"], "render": RENDER_VERSION}
                path = cache.output_path(out_dir, f"{shot['id']}_{paths.ratio_tag(ratio)}", inputs, "mp4")
                it = Planned(shot, ratio, "fit_blur", wide.path, w, h, inputs, path, None, wide)
            items.append(it)
    return items


# ---------- generate ----------

@dataclass
class Made:
    shot_id: str
    ratio: str
    source: str
    path: Path
    cache_hit: bool


def _placeholder_still(shot: dict, width: int, height: int) -> Path:
    tmp = paths.TMP / f"placeholder_{shot['id']}_{width}x{height}.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    req = imagegen.ImageRequest(shot.get("keyframe_prompt") or shot["camera"], width // 2, height // 2,
                                shot["seed"], label=f"{shot['id']} no keyframe")
    imagegen.MockImages({}).generate(req, tmp)
    return tmp


def generate(board: dict, only: str | None = None, force: bool = False,
             out_dir: Path | None = None) -> list[Made]:
    made = []
    for it in plan(board, only=only, out_dir=out_dir):
        shot = it.shot
        log = {"module": "scenes", "stage": "shot", "shot_id": shot["id"], "model": f"ffmpeg:{it.source}",
               "params": {"ratio": it.ratio, "size": [it.width, it.height], "duration_s": shot["duration_s"],
                          "source": it.source, **({"ken_burns": shot["ken_burns"]} if it.source not in ("wan", "manual") else {})},
               "seed": None}

        def render(tmp: Path, it=it, shot=shot) -> dict:
            fps = it.inputs["fps"]
            if it.source == "fit_blur":
                if not it.base.path.is_file():          # the wide clip it is built from
                    _render_one(it.base, force=False)
                render_fit_blur(it.base.path, it.width, it.height, fps, tmp)
            elif it.source in ("wan", "manual"):
                normalise_clip(it.source_file, it.width, it.height, shot["duration_s"], fps, tmp,
                               start=it.inputs.get("clip_in_s", 0.0))
            else:
                still = it.source_file or _placeholder_still(shot, it.width, it.height)
                render_ken_burns(still, shot["ken_burns"], it.width, it.height, shot["duration_s"], fps, tmp)
            return {}

        res = cache.get_or_generate(it.path, render, log=log, force=force)
        made.append(Made(shot["id"], it.ratio, it.source, res.path, res.cache_hit))
    return made


def _render_one(it: Planned, force: bool = False) -> None:
    """Render a single planned clip (used when a fit_blur clip needs its wide clip first)."""
    shot = it.shot
    log = {"module": "scenes", "stage": "shot", "shot_id": shot["id"], "model": f"ffmpeg:{it.source}",
           "params": {"ratio": it.ratio, "size": [it.width, it.height], "source": it.source}, "seed": None}

    def render(tmp: Path) -> dict:
        if it.source in ("wan", "manual"):
            normalise_clip(it.source_file, it.width, it.height, shot["duration_s"], it.inputs["fps"], tmp,
                           start=it.inputs.get("clip_in_s", 0.0))
        else:
            still = it.source_file or _placeholder_still(shot, it.width, it.height)
            render_ken_burns(still, shot["ken_burns"], it.width, it.height, shot["duration_s"],
                             it.inputs["fps"], tmp)
        return {}
    cache.get_or_generate(it.path, render, log=log, force=force)


# ---------- manifest ----------

def write_manifest(board: dict, out_dir: Path | None = None) -> dict:
    """Current clip per shot and ratio (or null), with its source. Never renders anything."""
    out_dir = Path(out_dir or paths.SHOTS)
    shots = {}
    for it in plan(board, out_dir=out_dir):
        e = shots.setdefault(it.shot["id"], {"method": it.shot["method"], "start_s": it.shot["start_s"],
                                              "duration_s": it.shot["duration_s"],
                                              "transition_in": it.shot["transition_in"], "clips": {}})
        e["clips"][it.ratio] = {"file": it.path.name if it.path.is_file() else None, "source": it.source}
    manifest = {"complete": all(c["file"] for e in shots.values() for c in e["clips"].values()),
                "shots": shots}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def wan_todo(board: dict) -> list[str]:
    """WAN shots with a keyframe but no Wan clip yet (what the Kaggle notebook would make)."""
    return [f"{it.shot['id']} {it.ratio}" for it in plan(board)
            if it.wan_expected is not None and it.source != "wan"]


# ---------- Kaggle hand-off ----------

def pack_for_kaggle(board: dict, storyboard_path: Path, out: Path | None = None) -> tuple[Path, list[str]]:
    """Zip what notebooks/wan_shots.ipynb needs: storyboard.json and the WAN shots' current keyframes."""
    out = Path(out or paths.TMP / "wan_input.zip")
    manifest = keyframes.write_manifest(board)
    wanted = {s["id"] for s in motion.wan_shots(board)}
    names = [f for sid, e in manifest["shots"].items() if sid in wanted for f in e["files"].values() if f]
    if not names:
        raise ShotsError("No keyframes for the WAN shots yet. Run: python -m pipeline keyframes")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(storyboard_path, "storyboard.json")
        z.write(paths.KEYFRAMES / keyframes.MANIFEST, "keyframes/manifest.json")
        for n in names:
            z.write(paths.KEYFRAMES / n, f"keyframes/{n}")
    return out, names


# ---------- command ----------

def cmd_shots(args) -> int:
    board = args.board
    if getattr(args, "kaggle_pack", False):
        try:
            out, names = pack_for_kaggle(board, Path(args.storyboard))
        except ShotsError as e:
            print(e)
            return 1
        print(f"Wrote {out} with storyboard.json and {len(names)} keyframes.\n"
              "Upload it as a Kaggle dataset, attach it to notebooks/wan_shots.ipynb (GPU T4 x2), Run all.")
        return 0
    try:
        made = generate(board, only=args.shot, force=args.force)
    except (ShotsError, StatusError) as e:
        print(e)
        return 1
    except ffmpeg.FFmpegError as e:
        write_manifest(board)
        print(f"{e}\nClips already rendered are cached. Details in runs.jsonl.")
        return 1
    write_manifest(board)
    for m in made:
        print(f"{m.shot_id:5} {m.ratio:5} {m.source:11} {'cache hit' if m.cache_hit else 'rendered':9}  "
              f"{m.path.relative_to(_root()).as_posix() if m.path.is_relative_to(_root()) else m.path}")
    counts: dict[str, int] = {}
    for m in made:
        counts[m.source] = counts.get(m.source, 0) + 1
    print("sources: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
    todo = wan_todo(board)
    if todo:
        print(f"Using Ken Burns instead of Wan for: {', '.join(todo)}.\n"
              "To make Wan clips: run notebooks/wan_shots.ipynb on Kaggle (free GPU), download its zip, then "
              "python -m pipeline merge-kaggle <zip> and run shots again.")
    return 0
