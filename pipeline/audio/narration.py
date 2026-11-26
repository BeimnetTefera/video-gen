"""Narration: one WAV per narration line, and a manifest of what exists.

Lines live in the storyboard's top-level `narration` list, each with its own id,
shot and start time (independent of shot boundaries). A line with an ellipsis
("…") is voiced as separate segments, one TTS call each, joined with exactly
`narration_rules.pause_s` of silence, so the pauses are real and don't depend on
the voice model:

    outputs/narration/segments/N08_1_<hash>.wav   "Three children. Little to spare. And still"
    outputs/narration/segments/N08_2_<hash>.wav   "they gave us their own mattress."
    outputs/narration/N08_<hash>.wav               segment 1 + 0.6 s + segment 2

Every name includes a hash of what affects it (text, voice, style, language,
model, pause), so editing one line re-voices only that line, and a quota stop
resumes without repeating finished segments.

outputs/narration/manifest.json lists every line's current file, start and REAL
measured duration. Subtitles and the Mixer read that manifest, never this code.
`timing_report` checks the real durations: no line may run into the next one or
into a silence (narration_rules.silences).
"""

from __future__ import annotations

import json
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.core import cache, config, paths, retry
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.audio import tts  # noqa: F401  registers mock + real TTS

SOURCE_LANGUAGE = "en"   # the language narration text is written in
MANIFEST = "manifest.json"
ELLIPSIS = re.compile(r"\s*(?:…|\.\.\.)\s*")


class NarrationError(Exception):
    pass


def segments(text: str) -> list[str]:
    """Split a line at each ellipsis into the parts that are voiced separately."""
    parts = [p.strip() for p in ELLIPSIS.split(text)]
    return [p for p in parts if p] or [text.strip()]


def line_text(line: dict, language: str) -> str:
    if language == SOURCE_LANGUAGE:
        return line["text"]
    text = (line.get("translations") or {}).get(language)
    if not text:
        raise NarrationError(
            f"{line['id']} has no {language!r} text. Add it on the Sound page, "
            f"or draft it: python -m pipeline translate --to {language}")
    return text


@dataclass
class Planned:
    id: str
    shot: str
    start_s: float
    text: str | None          # None: no text yet in the narration language
    path: Path | None         # the joined line file for the current storyboard
    inputs: dict
    source_text: str = ""
    parts: list[tuple[str, Path, dict]] = field(default_factory=list)   # (segment text, file, inputs)

    @property
    def shot_id(self) -> str:      # older callers name lines by this
        return self.id


def narration_choice(board: dict) -> registry.Choice:
    """Which voice engine speaks the narration language.
    Amharic, Afaan Oromo and Tigrinya: Addis AI (ADDIS_API_KEY). Everything else: Gemini TTS."""
    lang = board["language"]
    if lang not in tts.ADDIS_LANGUAGES:
        return registry.get(board, "narration")
    cfg = board["providers"]["narration"]
    if cfg["mode"] != "real":
        return registry.get(board, "narration")
    if not config.get_key("ADDIS_API_KEY"):
        c = registry.Choice("narration", "real", "mock",
                            f"narration is {lang!r}, which uses Addis AI, but ADDIS_API_KEY is missing. Running in "
                            "mock mode. Get a key (free credit) at https://addisassistant.com/apikeys, then add it "
                            "in Setup or: python -m pipeline setup", cfg)
        c.provider = registry._REGISTRY[("narration", "mock")](cfg)
        return c
    c = registry.Choice("narration", "real", "real", None, cfg)
    c.provider = tts.AddisTTS(cfg, lang)
    return c


def _models(choice: registry.Choice, lang: str, model: str) -> list[str]:
    """The model, then its fallbacks (Gemini only): same voice, used when a free daily quota runs out."""
    if choice.mode != "real" or lang in tts.ADDIS_LANGUAGES:
        return [model]
    return [model] + [m for m in choice.config["params"].get("fallback_models", []) if m != model]


def _part(out_dir: Path, line_id: str, k: int | None, text: str, base: dict, models: list[str]):
    """(text, path, inputs) for one voice segment: the first model whose file exists, else the first."""
    first = None
    for m in models:
        inputs = {"text": text, **base, "model": m}
        path = (cache.output_path(out_dir, line_id, inputs, "wav") if k is None else
                cache.output_path(out_dir / "segments", f"{line_id}_{k}", inputs, "wav"))
        first = first or (text, path, inputs)
        if path.is_file():
            return text, path, inputs
    return first


def plan(board: dict, out_dir: Path | None = None) -> tuple[list[Planned], registry.Choice]:
    """Every narration line, its segments, and the exact files they should produce. Generates nothing.
    Pace (tempo) is applied to the finished line, never sent to the voice model, so changing it
    makes no new requests."""
    out_dir = Path(out_dir or paths.NARRATION)
    choice = narration_choice(board)
    cfg, lang = choice.config, board["language"]
    model = cfg["model"] if choice.mode == "real" else "mock"
    voice = cfg["params"].get("voice")
    if choice.mode == "real" and lang in tts.ADDIS_LANGUAGES:
        s = tts.addis_settings(cfg, lang)
        model, voice = f"addis:{s['model']}", s["voice_id"]
    models = _models(choice, lang, model)
    pause = sb.narration_rules(board)["pause_s"]
    tempo = float(cfg["params"].get("tempo") or 1.0)
    paced = abs(tempo - 1.0) > 1e-3
    items = []
    for line in sb.narration_lines(board):
        try:
            text = line_text(line, lang)
        except NarrationError:            # planning never fails: the line is reported as needing words
            items.append(Planned(line["id"], line["shot"], line["start_s"], None, None, {"model": model},
                                 line["text"]))
            continue
        base = {"language": lang, "model": model, "voice": voice, "style": cfg["params"].get("style")}
        if choice.mode == "mock":
            base["words_per_second"] = cfg["params"].get("mock_words_per_second", 2.3)
        segs = segments(text)
        if len(segs) == 1:
            # one segment: the file is the voice line itself (same name and hash as before splitting existed)
            part = _part(out_dir, line["id"], None, segs[0] if segs[0] != text.strip() else text, base, models)
            parts, inputs, path = [part], part[2], part[1]
        else:
            parts = [_part(out_dir, line["id"], k, seg, base, models) for k, seg in enumerate(segs, 1)]
            inputs = {"segments": [p[1].name for p in parts], "pause_s": pause, **base}
            path = cache.output_path(out_dir, line["id"], inputs, "wav")
        if paced:                         # the paced line is made locally from the voiced one
            inputs = {**inputs, "tempo": round(tempo, 3), "from": path.name}
            path = cache.output_path(out_dir / "paced", line["id"], inputs, "wav")
        items.append(Planned(line["id"], line["shot"], line["start_s"], text, path, inputs, line["text"], parts))
    return items, choice


# ---------- joining segments ----------

def join_with_pauses(parts: list[Path], pause_s: float, out: Path) -> None:
    """Concatenate WAV segments with exact silences between them (same format required)."""
    params = None
    frames = []
    for p in parts:
        with wave.open(str(p), "rb") as w:
            pr = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if params and pr != params:
                raise NarrationError(f"segment {p.name} has a different audio format {pr} from {params}")
            params = pr
            frames.append(w.readframes(w.getnframes()))
    ch, width, rate = params
    silence = b"\x00" * (int(round(pause_s * rate)) * ch * width)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(silence.join(frames))


# ---------- generate ----------

@dataclass
class Made:
    item: Planned
    cache_hit: bool
    duration_s: float


def generate(board: dict, only: str | None = None, force: bool = False,
             out_dir: Path | None = None) -> tuple[list[Made], str | None]:
    items, choice = plan(board, out_dir)
    if only:
        items = [i for i in items if i.id.lower() == only.lower() or i.shot.lower() == only.lower()]
        if not items:
            ids = ", ".join(l["id"] for l in sb.narration_lines(board))
            raise NarrationError(f"No narration line {only}. Lines: {ids}")
    needs = [i.id for i in items if i.text is None]
    if needs:
        raise NarrationError(
            f"{', '.join(needs)} {'has' if len(needs) == 1 else 'have'} no {board['language']!r} text yet. "
            f"Write it on the Sound page, or draft it: python -m pipeline translate --to {board['language']}")
    pause = sb.narration_rules(board)["pause_s"]
    models = _models(choice, board["language"], choice.config["model"] if choice.mode == "real" else "mock")
    made = []
    for it in items:
        hit = it.path.is_file() and not force
        for k, (text, path, inputs) in enumerate(it.parts, 1):
            if path.is_file() and not force:
                continue
            part_id = it.id if len(it.parts) == 1 else f"{it.id}.{k}"
            tried = []
            own = inputs["model"]
            order = models[models.index(own):] if own in models else [own]
            for m in order:
                inp = {**inputs, "model": m}
                out = path if m == inputs["model"] else (
                    cache.output_path(path.parent, path.name.rsplit("_", 1)[0], inp, "wav"))
                log = {"module": "audio", "stage": "narration", "shot_id": part_id, "model": m,
                       "params": {k2: v for k2, v in inp.items() if k2 != "text"}}
                try:
                    cache.get_or_generate(out, lambda tmp, text=text, log=log:
                                          choice.provider.synthesize(text, tmp, log, model=log["model"]),
                                          log=log, force=force)
                    break
                except (retry.QuotaExceeded, retry.PermanentError) as e:
                    if not isinstance(e, retry.QuotaExceeded) and "not supported" not in str(e):
                        raise                    # a real error, not "this model can't do it"
                    tried.append(m)
                    if m == order[-1]:
                        raise retry.QuotaExceeded(f"{e} (tried {', '.join(tried)})") from e
        it = next(i for i in plan(board, out_dir)[0] if i.id == it.id)   # re-plan: picks up the files just made
        if len(it.parts) > 1:
            src = it.path if "tempo" not in it.inputs else it.path.parent.parent / it.inputs["from"]
            jlog = {"module": "audio", "stage": "narration_join", "shot_id": it.id, "model": "local",
                    "params": {"segments": len(it.parts), "pause_s": pause}}
            cache.get_or_generate(src, lambda tmp, it=it: join_with_pauses(
                [p[1] for p in it.parts], pause, tmp), log=jlog, force=force)
        if "tempo" in it.inputs:
            src = it.path.parent.parent / it.inputs["from"]
            plog = {"module": "audio", "stage": "narration_pace", "shot_id": it.id, "model": "local",
                    "params": {"tempo": it.inputs["tempo"]}}

            def pace(tmp, src=src, tempo=it.inputs["tempo"]):
                import shutil
                shutil.copy2(src, tmp)
                tts.apply_tempo(tmp, tempo)
            cache.get_or_generate(it.path, pace, log=plog, force=force)
        made.append(Made(it, hit, round(tts.wav_duration(it.path), 3)))
    return made, choice.reason


# ---------- manifest and timing ----------

def film_length(board: dict) -> float:
    return board["shots"][-1]["start_s"] + board["shots"][-1]["duration_s"]


def write_manifest(board: dict, out_dir: Path | None = None) -> dict:
    """Describe every line's current file. Missing files are listed as missing, never generated."""
    out_dir = Path(out_dir or paths.NARRATION)
    items, _ = plan(board, out_dir)
    items = sorted(items, key=lambda it: it.start_s)
    total = film_length(board)
    entries = []
    for i, it in enumerate(items):
        exists = it.path is not None and it.path.is_file()
        dur = round(tts.wav_duration(it.path), 3) if exists else None
        nxt = items[i + 1].start_s if i + 1 < len(items) else total
        entries.append({
            "id": it.id, "shot_id": it.id, "shot": it.shot, "start_s": it.start_s, "duration_s": dur,
            "end_s": round(it.start_s + dur, 3) if exists else None, "text": it.text or it.source_text,
            "segments": max(1, len(it.parts)),
            "needs_text": it.text is None, "file": it.path.relative_to(out_dir).as_posix() if exists else None,
            "overruns_s": round(max(0.0, it.start_s + dur - nxt), 3) if exists else 0.0,
        })
    manifest = {"language": board["language"], "complete": all(e["file"] for e in entries), "lines": entries}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def timing_report(board: dict, manifest: dict) -> tuple[list[dict], list[str]]:
    """Rows for the timing table, and the problems: a line that runs into the next line's start,
    past the film's end, or into a silence (narration_rules.silences). Uses REAL durations."""
    rules = sb.narration_rules(board)
    total = film_length(board)
    lines = sorted(manifest["lines"], key=lambda l: l["start_s"])
    rows, problems = [], []
    for i, l in enumerate(lines):
        nxt = lines[i + 1]["start_s"] if i + 1 < len(lines) else total
        end = l["end_s"]
        row = {"id": l["id"], "shot": l.get("shot", ""), "start": l["start_s"], "dur": l["duration_s"], "end": end,
               "next": nxt, "gap": None if end is None else round(nxt - end, 2), "ok": True, "note": ""}
        if end is None:
            row.update(ok=False, note="not voiced yet")
        else:
            if end > nxt - rules["min_gap_s"] + 1e-3:
                row.update(ok=False, note=f"runs {end - nxt:+.2f} s into the next line" if i + 1 < len(lines)
                           else f"runs {end - total:+.2f} s past the film's end")
                problems.append(f"{l['id']} ends at {end:.2f} s, after {'the next line starts' if i + 1 < len(lines) else 'the film ends'} at {nxt:g} s")
            for a, b in rules["silences"]:
                if l["start_s"] < b and end > a + 1e-3:
                    row.update(ok=False, note=(row["note"] + "; " if row["note"] else "") + f"in the silence {a:g}-{b:g} s")
                    problems.append(f"{l['id']} ({l['start_s']:g}-{end:.2f} s) overlaps the silence {a:g}-{b:g} s")
        rows.append(row)
    return rows, problems


def timing_table(rows: list[dict]) -> str:
    head = f"{'line':5} {'shot':5} {'start':>6} {'length':>7} {'end':>7} {'next':>6} {'gap':>6}  check"
    out = [head, "-" * len(head)]
    for r in rows:
        f = lambda v, w: f"{v:>{w}.2f}" if isinstance(v, (int, float)) else f"{'-':>{w}}"   # noqa: E731
        out.append(f"{r['id']:5} {r['shot']:5} {f(r['start'], 6)} {f(r['dur'], 7)} {f(r['end'], 7)} {f(r['next'], 6)} "
                   f"{f(r['gap'], 6)}  {'ok' if r['ok'] else 'FAIL: ' + r['note']}")
    return "\n".join(out)


def read_manifest(out_dir: Path | None = None, require_complete: bool = True) -> dict:
    path = Path(out_dir or paths.NARRATION) / MANIFEST
    if not path.is_file():
        raise NarrationError("No narration yet. Run: python -m pipeline narration")
    m = json.loads(path.read_text(encoding="utf-8"))
    if require_complete and not m["complete"]:
        missing = ", ".join(e.get("id", e["shot_id"]) for e in m["lines"] if not e["file"])
        raise NarrationError(f"Narration is missing for {missing}. Run: python -m pipeline narration")
    return m


def cmd_narration(args) -> int:
    board = args.board
    stopped = None
    try:
        made, note = generate(board, only=args.shot, force=args.force)
    except NarrationError as e:
        print(e)
        return 1
    except retry.QuotaExceeded as e:
        made, note, stopped = [], None, str(e)
    except Exception as e:  # provider failure after retries: keep what's done
        write_manifest(board)
        print(f"Narration failed: {type(e).__name__}: {e}\nSegments already made are cached. Details in runs.jsonl.")
        return 1
    if note:
        print(note)
    for m in made:
        print(f"{m.item.id:5} {'cache hit' if m.cache_hit else 'generated':9}  at {m.item.start_s:5.1f}s  "
              f"{m.duration_s:4.1f}s long  {len(m.item.parts)} part(s)  \"{m.item.text}\"")
    manifest = write_manifest(board)
    rows, problems = timing_report(board, manifest)
    print("\n" + timing_table(rows))
    if stopped:
        print(f"\nStopped: {stopped}\nFinished segments are cached; run again after the quota resets.")
        return 1
    if problems:
        print("\nTiming check FAILED:\n  " + "\n  ".join(problems)
              + "\nShorten the line, move a start_s, or lower the voice's pace (Sound page).")
        return 1
    print("\nTiming check passed: no line runs into the next one or into a silence.")
    return 0
