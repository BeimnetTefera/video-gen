"""Assemble the film in both aspect ratios.

Reads only storyboard.json and the other modules' manifests in outputs/:
    outputs/shots/manifest.json      one clip per shot and ratio (Scenes)
    outputs/narration/manifest.json  voice lines with real durations (Audio)
    the chosen score                 providers.music.params (Audio)

Sound (once, shared by both ratios)
    narration at its start times; the chosen score at the music-cue levels and
    silent under every line (D-56, music.voice_windows); two-pass loudnorm to
    -14 LUFS integrated, -1 dBTP true peak.
Picture (per ratio)
    clips in storyboard order, graded by timeline (present / flashback), cut or
    dissolved per transition_in without moving any shot's start time; the end
    card on black; subtitles and end-card text burned in as images (mixer/text.py).
Export
    H.264 + AAC, 24 fps, outputs/film/the_20_birr_9x16.mp4 and _16x9.mp4.

It always assembles: a missing clip becomes a grey placeholder, a missing voice
line is left out, no chosen score means no music, each with a warning.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.audio import music, narration, radio_cut, subtitles
from pipeline.core import cache, ffmpeg, paths, runlog
from pipeline.core.paths import ratio_tag
from pipeline.mixer import credits, text

FPS = 24
AUDIO_RATE = 48000
DISSOLVE_MAX_S = 0.8
FADE_IN_S = 0.6
TEXT_FADE_S = 0.15
CARD_FADE_S = 0.5
RENDER_VERSION = 1   # bump when the recipe below changes, so cached films are rebuilt

# Colour grade per timeline (CLAUDE.md style blocks). Present: natural, a touch of warmth and
# contrast. Flashback: warmer, slightly desaturated, softer contrast, fine moving grain.
GRADES = {
    "present": "eq=contrast=1.04:saturation=1.05,colorbalance=rm=0.02:bm=-0.02",
    "memory": "eq=contrast=0.93:saturation=0.78:brightness=0.01,"
              "colorbalance=rs=0.05:gs=0.02:bs=-0.05:rm=0.04:bm=-0.04,noise=alls=5:allf=t",
    "end_card": "null",
}
VIDEO_ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS)]
AUDIO_ENCODE = ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", str(AUDIO_RATE)]


class AssembleError(Exception):
    pass


def film_path(ratio: str) -> Path:
    return paths.FILM / f"the_20_birr_{ratio_tag(ratio)}.mp4"


def film_length(board: dict) -> float:
    return radio_cut.film_length(board)


def sizes(board: dict) -> dict[str, list[int]]:
    return {"9:16": [1080, 1920], "16:9": [1920, 1080], **(board["providers"]["mixer"]["params"].get("sizes") or {})}


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- what goes in ----------

@dataclass
class Segment:
    shot_id: str
    duration: float
    timeline: str
    transition: str
    file: Path | None        # None = placeholder (missing clip) or the end card


@dataclass
class TextItem:
    text: str
    start: float
    end: float
    role: str                # subtitle | message | disclosure | credit


@dataclass
class Inputs:
    segments: dict[str, list[Segment]]
    voice: list[dict]                 # narration lines that have a file
    score: object | None              # music.Track
    texts: list[TextItem]
    warnings: list[str] = field(default_factory=list)


def gather(board: dict) -> Inputs:
    warnings: list[str] = []
    shots_m = _read_json(paths.SHOTS / "manifest.json") or {"shots": {}}
    if not shots_m["shots"]:
        warnings.append("No clips yet (run: python -m pipeline shots). Every shot is a placeholder.")
    segments: dict[str, list[Segment]] = {}
    for ratio in board["aspect_ratios"]:
        segs = []
        for s in board["shots"]:
            f = None
            if s["timeline"] != "end_card":
                c = (shots_m["shots"].get(s["id"]) or {}).get("clips", {}).get(ratio) or {}
                f = paths.SHOTS / c["file"] if c.get("file") else None
                if not (f and f.is_file()):
                    f = None
                    warnings.append(f"{s['id']} {ratio}: no clip, grey placeholder used")
            segs.append(Segment(s["id"], float(s["duration_s"]), s["timeline"], s["transition_in"], f))
        segments[ratio] = segs

    narr = _read_json(paths.NARRATION / narration.MANIFEST) or {"lines": []}
    voice = [l for l in narr["lines"] if l.get("file") and (paths.NARRATION / l["file"]).is_file()]
    for l in narr["lines"]:
        if l not in voice:
            warnings.append(f"{l['shot_id']}: narration line missing, left out")
    if not narr["lines"]:
        warnings.append("No narration yet (run: python -m pipeline narration)")

    score = music.chosen(board)
    if score is None or not Path(score.path).is_file():
        score = None
        warnings.append("No score chosen (Studio > Music, or python -m pipeline music --choose ID): no music")

    texts = [TextItem(t, a, b, "subtitle")
             for a, b, t in subtitles.cues({"lines": voice}, subtitles.subtitle_texts(board))] if voice else []
    texts += [TextItem(l["text"], float(l["start_s"]), float(l["end_s"]), l.get("role", "message"))
              for l in credits.end_card(board, final=True)]
    return Inputs(segments, voice, score, texts, warnings)


# ---------- sound ----------

def mix_inputs(board: dict, inp: Inputs) -> dict:
    p = board["providers"]["mixer"]["params"]
    return {"voice": [(l["start_s"], paths.NARRATION / l["file"]) for l in inp.voice],
            "score": Path(inp.score.path) if inp.score else None, "score_start": music.trim_start(board),
            "cues": board["music_cues"], "levels": radio_cut.SCORE_LEVEL,
            "windows": music.voice_windows(inp.voice), "length": film_length(board),
            "loudness": [p.get("loudness_lufs", -14), p.get("true_peak_db", -1)], "version": RENDER_VERSION}


def mix_args(board: dict, inp: Inputs, out_wav: Path) -> list:
    """Pre-loudness mix: score (or silence) at cue levels, gated off under the voice, plus narration."""
    T = film_length(board)
    bed = (["-ss", f"{music.trim_start(board):g}", "-i", inp.score.path] if inp.score
           else ["-f", "lavfi", "-i", f"anullsrc=r={AUDIO_RATE}:cl=stereo:d={T}"])
    args = ["-y", *bed]
    for l in inp.voice:
        args += ["-i", paths.NARRATION / l["file"]]
    gate = music.voice_gate_expr(music.voice_windows(inp.voice))
    vol = f"({radio_cut.tone_volume_expr(board, radio_cut.SCORE_LEVEL)})*{gate}"
    parts = [f"[0:a]aresample={AUDIO_RATE},aformat=channel_layouts=stereo,apad,atrim=0:{T},"
             f"volume='{vol}':eval=frame[bed]"]
    labels = ["[bed]"]
    for i, l in enumerate(inp.voice):
        ms = int(round(l["start_s"] * 1000))
        parts.append(f"[{1 + i}:a]aresample={AUDIO_RATE},aformat=channel_layouts=stereo,adelay={ms}:all=1[n{i}]")
        labels.append(f"[n{i}]")
    parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=first[aout]")
    return args + ["-filter_complex", ";".join(parts), "-map", "[aout]", "-c:a", "pcm_s16le",
                   "-ar", AUDIO_RATE, "-t", T, out_wav]


def _loudnorm_json(stderr: str) -> dict:
    m = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.S)
    if not m:
        raise AssembleError("loudnorm printed no measurement")
    return json.loads(m[-1])


def _ffmpeg_stderr(args: list) -> str:
    cmd = [ffmpeg.exe(), "-hide_banner", "-nostdin", *map(str, args)]
    proc = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=ffmpeg.TIMEOUT_S,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise ffmpeg.FFmpegError("FFmpeg failed: " + " | ".join(proc.stderr.strip().splitlines()[-3:]))
    return proc.stderr


def loudnorm(src: Path, out: Path, target_i: float, target_tp: float) -> dict:
    """EBU R128 two-pass: measure, then normalise linearly using the measurement."""
    spec = f"I={target_i}:TP={target_tp}:LRA=11"
    m = _loudnorm_json(_ffmpeg_stderr(["-i", src, "-af", f"loudnorm={spec}:print_format=json", "-f", "null", "-"]))
    try:
        measured = float(m["input_i"])
    except ValueError:
        measured = float("-inf")
    if not measured > -70:   # silence (e.g. mock voices, no score): nothing to normalise, and loudnorm can't
        _ffmpeg_stderr(["-y", "-i", src, "-c:a", "pcm_s16le", "-ar", AUDIO_RATE, out])
        return {"input_i": None, "output_i": None, "output_tp": None, "normalization": "skipped: silent mix"}
    second = (f"loudnorm={spec}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
              f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
              f"linear=true:print_format=json,aresample={AUDIO_RATE}")
    r = _loudnorm_json(_ffmpeg_stderr(["-y", "-i", src, "-af", second, "-c:a", "pcm_s16le", out]))
    return {"input_i": float(m["input_i"]), "output_i": float(r["output_i"]), "output_tp": float(r["output_tp"]),
            "normalization": r.get("normalization_type")}


def build_mix(board: dict, inp: Inputs) -> tuple[Path, bool, dict]:
    """The final sound, cached in outputs/tmp by a hash of everything that affects it."""
    inputs = mix_inputs(board, inp)
    out = cache.output_path(paths.TMP, "mix", inputs, "wav")
    meta = out.with_suffix(".json")
    if out.is_file() and meta.is_file():
        info = json.loads(meta.read_text(encoding="utf-8"))
        runlog.append(module="mixer", stage="mix", model="ffmpeg", cache_hit=True, output=out, params=info)
        return out, True, info
    paths.TMP.mkdir(parents=True, exist_ok=True)
    raw = paths.TMP / ".mix_raw.partial.wav"
    part = out.with_name(f".{out.stem}.partial.wav")
    t0 = time.perf_counter()
    try:
        ffmpeg.run(mix_args(board, inp, raw), "sound mix")
        i, tp = inputs["loudness"]
        info = loudnorm(raw, part, i, tp)
        part.replace(out)
    finally:
        raw.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    info |= {"voice_lines": len(inp.voice), "score": inp.score.id if inp.score else None}
    meta.write_text(json.dumps(info, indent=1), encoding="utf-8")
    runlog.append(module="mixer", stage="mix", model="ffmpeg", latency_s=time.perf_counter() - t0, output=out,
                  params=info)
    return out, False, info


# ---------- picture ----------

def text_layout(item: TextItem, ratio: str, w: int, h: int) -> tuple[int, str]:
    """(font size, y expression) for a text item in this frame."""
    short = min(w, h)
    if item.role == "subtitle":
        size = int(short * 0.048)
        bottom = h * (0.20 if ratio == "9:16" else 0.075)      # 9:16 keeps clear of phone app controls
        return size, f"{int(h - bottom)}-h"
    if item.role in ("disclosure", "credit"):
        size = int(short * 0.036)
        return size, f"(H-h)/2+{int(short * (0.09 if item.role == 'credit' else 0))}"
    return int(short * 0.058), "(H-h)/2"


def picture_args(board: dict, ratio: str, inp: Inputs, mix_wav: Path, out: Path, work: Path) -> list:
    w, h = sizes(board)[ratio]
    T = film_length(board)
    segs = inp.segments[ratio]
    args: list = ["-y"]
    for s in segs:
        if s.file:
            args += ["-i", s.file]
        else:
            colour = "black" if s.timeline == "end_card" else "0x3a3a3a"
            args += ["-f", "lavfi", "-t", f"{s.duration}", "-i", f"color=c={colour}:s={w}x{h}:r={FPS}"]
    audio_idx = len(segs)
    args += ["-i", mix_wav]

    parts = []
    for i, s in enumerate(segs):
        chain = (f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={FPS},"
                 f"trim=duration={s.duration},setpts=PTS-STARTPTS,format=yuv420p,{GRADES.get(s.timeline, 'null')},"
                 f"settb=1/{FPS}")
        if s.transition == "fade_in":
            chain += f",fade=t=in:st=0:d={min(FADE_IN_S, s.duration / 2)}"
        parts.append(chain + f"[s{i}]")

    acc, length = "[s0]", segs[0].duration
    for i, s in enumerate(segs[1:], 1):
        nxt = f"[a{i}]"
        if s.transition == "dissolve":
            d = round(min(DISSOLVE_MAX_S, s.duration / 2, segs[i - 1].duration / 2), 3)
            # Hold the outgoing shot's last frame for d seconds, so the dissolve doesn't move
            # this shot's start time (narration and music stay in sync).
            parts.append(f"{acc}tpad=stop_mode=clone:stop_duration={d},settb=1/{FPS}[p{i}]")  # concat resets tb
            parts.append(f"[p{i}][s{i}]xfade=transition=fade:duration={d}:offset={length}{nxt}")
        else:
            parts.append(f"{acc}[s{i}]concat=n=2:v=1:a=0{nxt}")
        acc, length = nxt, length + s.duration

    base = acc
    in_idx = audio_idx + 1
    for k, item in enumerate(inp.texts):
        size, y = text_layout(item, ratio, w, h)
        png = work / f"text_{ratio_tag(ratio)}_{k:02d}.png"
        text.render_block(item.text, w, size, png, shadow=item.role == "subtitle")
        dur = max(0.1, item.end - item.start)
        fade = min(CARD_FADE_S if item.role == "message" else TEXT_FADE_S, dur / 3)
        args += ["-loop", "1", "-framerate", FPS, "-t", f"{dur:.3f}", "-i", png]
        parts.append(f"[{in_idx}:v]format=rgba,fade=t=in:st=0:d={fade:.3f}:alpha=1,"
                     f"fade=t=out:st={dur - fade:.3f}:d={fade:.3f}:alpha=1,"
                     f"setpts=PTS-STARTPTS+{item.start:.3f}/TB[t{k}]")
        parts.append(f"{base}[t{k}]overlay=x=(W-w)/2:y={y}:eof_action=pass[o{k}]")
        base, in_idx = f"[o{k}]", in_idx + 1
    parts.append(f"{base}format=yuv420p,trim=duration={T}[vout]")

    return args + ["-filter_complex", ";".join(parts), "-map", "[vout]", "-map", f"{audio_idx}:a",
                   *VIDEO_ENCODE, *AUDIO_ENCODE, "-t", f"{T}", "-movflags", "+faststart", out]


def film_inputs(board: dict, ratio: str, inp: Inputs, mix_wav: Path) -> dict:
    return {"segments": [[s.shot_id, s.duration, s.timeline, s.transition, s.file or "placeholder"]
                         for s in inp.segments[ratio]],
            "mix": mix_wav, "texts": [[t.text, t.start, t.end, t.role] for t in inp.texts],
            "size": sizes(board)[ratio], "grades": GRADES, "fonts": text.describe_fonts(),
            "encode": VIDEO_ENCODE + AUDIO_ENCODE, "version": RENDER_VERSION}


# ---------- run ----------

@dataclass
class Result:
    ratio: str
    path: Path
    cache_hit: bool
    seconds: float
    duration: float | None


def assemble(board: dict, force: bool = False, name: str | None = None) -> tuple[list[Result], Inputs, dict]:
    """Both exports (or, with `name`, outputs/film/<name>_<ratio>.mp4: drafts never touch the finals)."""
    inp = gather(board)
    mix_wav, _, loud = build_mix(board, inp)
    paths.FILM.mkdir(parents=True, exist_ok=True)
    results = []
    for ratio in board["aspect_ratios"]:
        out = film_path(ratio) if not name else paths.FILM / f"{name}_{ratio_tag(ratio)}.mp4"
        h = cache.input_hash(film_inputs(board, ratio, inp, mix_wav))
        stamp = out.with_name(f".{out.stem}.hash")
        log = {"module": "mixer", "stage": "assemble", "shot_id": None, "model": "ffmpeg",
               "params": {"ratio": ratio, "size": sizes(board)[ratio], "input_hash": h,
                          "loudness_i": loud.get("output_i"), "true_peak": loud.get("output_tp")}}
        if not force and out.is_file() and stamp.is_file() and stamp.read_text().strip() == h:
            runlog.append(**log, cache_hit=True, output=out)
            results.append(Result(ratio, out, True, 0.0, ffmpeg.probe(out).get("duration")))
            continue
        work = paths.TMP / f"assemble_{ratio_tag(ratio)}"
        work.mkdir(parents=True, exist_ok=True)
        part = out.with_name(f".{out.stem}.partial.mp4")
        t0 = time.perf_counter()
        try:
            ffmpeg.run(picture_args(board, ratio, inp, mix_wav, part, work), f"film {ratio}", timeout=1800)
            try:
                part.replace(out)
            except PermissionError:
                raise AssembleError(f"{out.name} is open in another program (a video player?). Close it and retry.")
        except Exception as e:
            runlog.append(**log, status="error", error=f"{type(e).__name__}: {e}",
                          latency_s=time.perf_counter() - t0)
            raise
        finally:
            part.unlink(missing_ok=True)
        stamp.write_text(h)
        secs = time.perf_counter() - t0
        runlog.append(**log, latency_s=secs, output=out)
        results.append(Result(ratio, out, False, secs, ffmpeg.probe(out).get("duration")))
    return results, inp, loud


def up_to_date(board: dict) -> dict[str, bool]:
    """Per ratio: does the export on disk match what the storyboard and assets would make now?
    Renders nothing. False when anything upstream changed (a line, a clip, the score, the end card)."""
    inp = gather(board)
    mix = cache.output_path(paths.TMP, "mix", mix_inputs(board, inp), "wav")
    out = {}
    for ratio in board["aspect_ratios"]:
        f = film_path(ratio)
        stamp = f.with_name(f".{f.stem}.hash")
        if not (mix.is_file() and f.is_file() and stamp.is_file()):
            out[ratio] = False
            continue
        out[ratio] = stamp.read_text().strip() == cache.input_hash(film_inputs(board, ratio, inp, mix))
    return out


def draft(board: dict, name: str, force: bool = False):
    """A quick 480p 16:9 cut of this storyboard: voice (paced locally), subtitles, clips at 480p,
    mixed to outputs/film/<name>_16x9.mp4. The final exports are left alone."""
    import copy
    from pipeline.audio import narration, subtitles
    from pipeline.scenes import shots
    b = copy.deepcopy(board)
    b["aspect_ratios"] = ["16:9"]
    b["providers"]["mixer"]["params"]["sizes"] = {"16:9": [854, 480], "9:16": [480, 854]}
    narration.generate(b)
    narration.write_manifest(b)
    subtitles.build(b)
    shots.generate(b)
    shots.write_manifest(b)
    return assemble(b, force=force, name=name)


def cmd_assemble(args) -> int:
    board = args.board
    try:
        if getattr(args, "draft", None):
            results, inp, loud = draft(board, args.draft, force=getattr(args, "force", False))
        else:
            results, inp, loud = assemble(board, force=getattr(args, "force", False))
    except (AssembleError, ffmpeg.FFmpegError) as e:
        print(f"Assembly failed: {e}")
        return 1
    report(results, inp, loud)
    return 0


def report(results: list[Result], inp: Inputs, loud: dict) -> None:
    for w in dict.fromkeys(inp.warnings):
        print(f"warning: {w}")
    print(f"sound: {loud.get('output_i')} LUFS integrated, true peak {loud.get('output_tp')} dBTP "
          f"({len(inp.voice)} voice lines, score: {inp.score.id if inp.score else 'none'})")
    for r in results:
        rel = r.path.relative_to(paths.ROOT).as_posix() if r.path.is_relative_to(paths.ROOT) else r.path
        print(f"{r.ratio:5} {'cache hit' if r.cache_hit else f'built in {r.seconds:.0f}s':14} {rel}  ({r.duration}s)")
