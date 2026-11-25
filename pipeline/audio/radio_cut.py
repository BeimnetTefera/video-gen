"""Radio cut: the whole film's sound on a black screen, in both aspect ratios.

Narration lines are placed at their start times over a quiet placeholder tone
whose level follows the music cues, with the subtitles as a soft track. It lets
the author (and test viewers) judge the story by ear before any image exists.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from pipeline.core import paths, runlog, tools
from pipeline.core.paths import ratio_tag
from pipeline.audio import music, narration, subtitles

SIZES = {"9:16": (720, 1280), "16:9": (1280, 720)}
FFMPEG_TIMEOUT_S = 300   # never hang forever on a stuck encode
AUDIO_RATE = 48000
# Placeholder tone level per music cue (linear gain). Real music arrives in step 7.
CUE_LEVEL = {"silent": 0.0, "note": 0.03, "underscore": 0.06, "near_silent": 0.01,
             "returns": 0.05, "resolve": 0.06}
TONE = "0.5*sin(2*PI*220*t)+0.3*sin(2*PI*277.18*t)+0.3*sin(2*PI*329.63*t)"   # soft A-major chord


def film_length(board: dict) -> float:
    last = board["shots"][-1]
    return last["start_s"] + last["duration_s"]


# Level per music cue when the real (chosen) score is used instead of the tone.
SCORE_LEVEL = {"silent": 0.0, "note": 0.35, "underscore": 0.5, "near_silent": 0.12, "returns": 0.45, "resolve": 0.55}


def tone_volume_expr(board: dict, levels: dict | None = None) -> str:
    levels = levels or CUE_LEVEL
    terms = [f"gte(t,{c['start_s']})*lt(t,{c['end_s']})*{levels[c['level']]}"
             for c in board["music_cues"] if levels[c["level"]]]
    return "+".join(terms) or "0"


def _ffmpeg() -> str:
    ffmpeg = tools.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found. Install it: winget install Gyan.FFmpeg (see `python -m pipeline keys`)")
    return ffmpeg


def mix_args(board: dict, manifest: dict, out_wav: Path) -> list[str]:
    """Pass 1: the sound only. The chosen score (or a placeholder tone) at the music-cue levels,
    plus narration at its times."""
    T = film_length(board)
    score = music.chosen(board)
    bed = (["-ss", f"{music.trim_start(board):g}", "-i", str(score.path)] if score     # the author's cut
           else ["-f", "lavfi", "-i", f"aevalsrc='{TONE}':s={AUDIO_RATE}:d={T}"])
    args = [_ffmpeg(), "-nostdin", "-y", "-hide_banner", "-loglevel", "error", *bed]
    for line in manifest["lines"]:
        args += ["-i", str(paths.NARRATION / line["file"])]
    levels = SCORE_LEVEL if score else CUE_LEVEL
    # Mandatory: the music is silent under every narration line (music.voice_windows).
    gate = music.voice_gate_expr(music.voice_windows(manifest["lines"]))
    vol = f"({tone_volume_expr(board, levels)})*{gate}"
    parts = [f"[0:a]aresample={AUDIO_RATE},apad,atrim=0:{T},volume='{vol}':eval=frame[tone]"]
    labels = ["[tone]"]
    for i, line in enumerate(manifest["lines"]):
        ms = int(round(line["start_s"] * 1000))
        parts.append(f"[{1 + i}:a]aresample={AUDIO_RATE},adelay={ms}:all=1[n{i}]")
        labels.append(f"[n{i}]")
    parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first[aout]")
    # Stereo: films are stereo, and FFmpeg 9.1's AAC encoder hangs on MONO input at 192 kbps (F-10).
    return args + ["-filter_complex", ";".join(parts), "-map", "[aout]", "-ac", "2", "-c:a", "pcm_s16le",
                   "-t", str(T), str(out_wav)]


def picture_args(board: dict, ratio: str, wav: Path, out: Path) -> list[str]:
    """Pass 2: black picture + the mixed sound (mixed once, shared by both ratios)."""
    T = film_length(board)
    w, h = SIZES[ratio]
    return [_ffmpeg(), "-nostdin", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r=24:d={T}", "-i", str(wav),
            "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
            "-pix_fmt", "yuv420p", "-r", "24", "-c:a", "aac", "-ac", "2", "-b:a", "192k", "-t", str(T), str(out)]


def add_subtitles_args(src: Path, srt: Path, language: str, out: Path) -> list[str]:
    """Pass 3: copy picture and sound untouched, add the SRT as a soft mov_text track."""
    return [_ffmpeg(), "-nostdin", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-i", str(srt), "-map", "0:v", "-map", "0:a", "-map", "1:s",
            "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text",
            "-metadata:s:s:0", f"language={_iso639_2(language)}", "-movflags", "+faststart", str(out)]


def _run(args: list[str], ratio: str) -> float:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              timeout=FFMPEG_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"FFmpeg took over {FFMPEG_TIMEOUT_S}s for {ratio} and was stopped")
    if proc.returncode != 0:
        err = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
        runlog.append(module="audio", stage="radio_cut", model="ffmpeg", status="error", error=err,
                      latency_s=time.perf_counter() - t0, params={"ratio": ratio})
        raise RuntimeError(f"FFmpeg failed for {ratio}: {err}")
    return time.perf_counter() - t0


def _iso639_2(code: str) -> str:
    return {"en": "eng", "am": "amh"}.get(code, "und")


def probe_duration(path: Path) -> float | None:
    ffprobe = tools.which("ffprobe")
    if not ffprobe:
        return None
    out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL, timeout=60)
    try:
        return round(float(out.stdout.strip()), 2)
    except ValueError:
        return None


def build(board: dict) -> list[tuple[Path, float | None, float]]:
    manifest = narration.read_manifest()
    srt, _ = subtitles.build(board)
    paths.FILM.mkdir(parents=True, exist_ok=True)
    wav = paths.FILM / ".radio_cut_mix.partial.wav"
    try:
        mix_latency = _run(mix_args(board, manifest, wav), "mix")       # once, shared by both ratios
        results = []
        for ratio in board["aspect_ratios"]:
            out = paths.FILM / f"radio_cut_{ratio_tag(ratio)}.mp4"
            av = out.with_name(f".{out.stem}.av.partial.mp4")
            final = out.with_name(f".{out.stem}.partial.mp4")
            try:
                latency = _run(picture_args(board, ratio, wav, av), ratio)
                latency += _run(add_subtitles_args(av, srt, board["subtitle_language"], final), ratio)
            finally:
                av.unlink(missing_ok=True)
            try:
                final.replace(out)
            except PermissionError:
                final.unlink(missing_ok=True)
                raise RuntimeError(f"{out.name} is open in another program (a video player?). "
                                   f"Close it and run radio-cut again.")
            runlog.append(module="audio", stage="radio_cut", model="ffmpeg", latency_s=latency + mix_latency,
                          output=out, params={"ratio": ratio, "size": SIZES[ratio], "lines": len(manifest["lines"])})
            results.append((out, probe_duration(out), latency + mix_latency))
    finally:
        wav.unlink(missing_ok=True)
    return results


def cmd_radio_cut(args) -> int:
    try:
        results = build(args.board)
    except (narration.NarrationError, RuntimeError) as e:
        print(e)
        return 1
    for out, dur, latency in results:
        print(f"{out.relative_to(paths.OUTPUTS.parent)}  {dur}s  (made in {latency:.1f}s)")
    print("Play it and listen: does the story land by ear alone?")
    return 0
