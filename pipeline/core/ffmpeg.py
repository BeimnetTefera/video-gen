"""Run FFmpeg with an argument list, a timeout, and a readable error.

Shared by Scenes (Ken Burns, clip normalising) and the Mixer.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from pipeline.core import tools

TIMEOUT_S = 600


class FFmpegError(RuntimeError):
    pass


def exe(name: str = "ffmpeg") -> str:
    path = tools.which(name)
    if not path:
        raise FFmpegError(f"{name} not found. Install FFmpeg: winget install Gyan.FFmpeg "
                          "(macOS: brew install ffmpeg, Linux: apt install ffmpeg)")
    return path


def run(args: list[str], what: str, timeout: int = TIMEOUT_S) -> None:
    """args without the executable, e.g. ["-y", "-i", "in.png", ...]."""
    cmd = [exe(), "-hide_banner", "-loglevel", "error", *map(str, args)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise FFmpegError(f"FFmpeg took over {timeout}s for {what} and was stopped")
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
        raise FFmpegError(f"FFmpeg failed for {what}: {tail}")


def probe(path: Path) -> dict:
    """duration (s), width, height, fps of a video file; {} if unknown."""
    cmd = [exe("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=width,height,r_frame_rate:format=duration", "-of", "default=nw=1", str(path)]
    out = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    info = dict(line.split("=", 1) for line in out.stdout.splitlines() if "=" in line)
    try:
        num, den = info.get("r_frame_rate", "0/1").split("/")
        return {"duration": round(float(info["duration"]), 3), "width": int(info["width"]),
                "height": int(info["height"]), "fps": round(float(num) / float(den), 3)}
    except (KeyError, ValueError, ZeroDivisionError):
        return {}
