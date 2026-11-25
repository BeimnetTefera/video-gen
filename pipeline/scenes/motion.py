"""Wan 2.2 image-to-video: what a clip depends on, shared by the pipeline and the notebook.

The clip itself is made on a free Kaggle GPU (notebooks/wan_shots.ipynb), because
it needs a GPU this computer doesn't have. The notebook copies these functions
in verbatim (notebooks/build_notebooks.py), so both sides compute the same input
hash and the downloaded clip lands where the `shots` stage looks for it:

    outputs/shots/wan/S03_16x9_<hash>.mp4

The hash covers the keyframe image (by content), the motion prompt, seed, model,
size, frame count and sampler settings. Remake a keyframe and its clip is stale.
"""

from __future__ import annotations

from pathlib import Path

# Added to every motion prompt: style words only, never the subject again.
MOTION_SUFFIX = "Natural, subtle, realistic motion. Photorealistic, cinematic, steady."
NEGATIVE_PROMPT = ("blurry, distorted face, deformed hands, extra fingers, morphing, flicker, "
                   "text, letters, numbers, subtitles, watermark, logo, cartoon, 3D render, low quality")

DEFAULT_WAN = {
    "sizes": {"16:9": [832, 480], "9:16": [480, 832]},   # 480p drafts (CLAUDE.md)
    "fps": 24,
    "max_frames": 121,       # 5 s at 24 fps; longer shots hold the last frame
    "steps": 30,
    "guidance": 5.0,
}


def wan_settings(board: dict) -> dict:
    params = board["providers"]["motion"]["params"]
    return {k: params.get(k, v) for k, v in DEFAULT_WAN.items()}


def wan_frames(duration_s: float, fps: int, max_frames: int) -> int:
    """Wan needs 4k+1 frames. Enough to cover the shot, capped at max_frames."""
    want = max(5, int(round(duration_s * fps)))
    up = 4 * -(-(want - 1) // 4) + 1                 # smallest 4k+1 >= want
    cap = 4 * ((max_frames - 1) // 4) + 1            # largest 4k+1 <= max_frames
    return min(up, cap)


def wan_prompt(shot: dict) -> str:
    return f"{shot['motion_prompt'].rstrip('. ')}. {MOTION_SUFFIX}"


def wan_inputs(board: dict, shot: dict, ratio: str, keyframe: Path) -> dict:
    s = wan_settings(board)
    return {
        "model": board["providers"]["motion"]["model"],
        "keyframe": Path(keyframe),
        "prompt": wan_prompt(shot),
        "negative_prompt": NEGATIVE_PROMPT,
        "seed": shot["seed"],
        "size": s["sizes"][ratio],
        "frames": wan_frames(shot["duration_s"], s["fps"], s["max_frames"]),
        "fps": s["fps"],
        "steps": s["steps"],
        "guidance": s["guidance"],
    }


def wan_shots(board: dict) -> list[dict]:
    """WAN shots in the priority order from storyboard (most important first)."""
    shots = [s for s in board["shots"] if s["method"] == "WAN" and s.get("motion_prompt")]
    order = board["providers"]["motion"]["params"].get("priority") or []
    rank = {sid: i for i, sid in enumerate(order)}
    return sorted(shots, key=lambda s: rank.get(s["id"], len(order)))
