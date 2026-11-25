"""Narration: one WAV per narration line, and a manifest of what exists.

Each file is named <shot>_<hash>.wav, where the hash covers the text, voice,
style, language and model. outputs/narration/manifest.json lists, for every
line, the file that matches the CURRENT storyboard, its start time and its
REAL measured duration. Subtitles and the Mixer read that manifest (data in
outputs/), never this module's code.

Language rule: the line is spoken in storyboard.language. If that isn't the
language the text is written in, the author must supply narration.translations;
the studio never translates the real memory itself.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pipeline.core import cache, config, paths
from pipeline.core import providers as registry
from pipeline.audio import tts  # noqa: F401  registers mock + real TTS

SOURCE_LANGUAGE = "en"   # the language narration.text is written in (CLAUDE.md section 7)
MANIFEST = "manifest.json"


class NarrationError(Exception):
    pass


def line_text(shot: dict, language: str) -> str:
    n = shot["narration"]
    if language == SOURCE_LANGUAGE:
        return n["text"]
    text = (n.get("translations") or {}).get(language)
    if not text:
        raise NarrationError(
            f"{shot['id']} has no {language!r} text. Add it to narration.translations.{language} "
            f"in storyboard.json, or draft it: python -m pipeline translate --to {language}")
    return text


@dataclass
class Planned:
    shot_id: str
    start_s: float
    text: str | None    # None: the author hasn't written this line in the narration language yet
    path: Path | None   # the file that matches the current storyboard (None while text is missing)
    inputs: dict
    source_text: str = ""


def narration_choice(board: dict) -> registry.Choice:
    """Which voice engine speaks the narration language.
    Amharic, Afaan Oromo and Tigrinya: Addis AI (ADDIS_API_KEY). Everything else: Gemini TTS.
    Real mode without the matching key falls back to mock and says which key unlocks it."""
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


def plan(board: dict, out_dir: Path | None = None) -> tuple[list[Planned], registry.Choice]:
    """Every narration line and the exact file it should produce. Generates nothing."""
    out_dir = Path(out_dir or paths.NARRATION)
    choice = narration_choice(board)
    cfg, lang = choice.config, board["language"]
    model = cfg["model"] if choice.mode == "real" else "mock"
    voice = cfg["params"].get("voice")
    if choice.mode == "real" and lang in tts.ADDIS_LANGUAGES:
        s = tts.addis_settings(cfg, lang)
        model, voice = f"addis:{s['model']}", s["voice_id"]
    items = []
    for shot in (s for s in board["shots"] if s["narration"]):
        try:
            text = line_text(shot, lang)
        except NarrationError:            # planning never fails: the line is reported as needing words
            items.append(Planned(shot["id"], shot["narration"]["start_s"], None, None, {"model": model},
                                 shot["narration"]["text"]))
            continue
        inputs = {"text": text, "language": lang, "model": model,
                  "voice": voice, "style": cfg["params"].get("style")}
        if choice.mode == "mock":
            inputs["words_per_second"] = cfg["params"].get("mock_words_per_second", 2.3)
        tempo = float(cfg["params"].get("tempo") or 1.0)
        if abs(tempo - 1.0) > 1e-3:      # only in the hash when used, so existing lines stay valid
            inputs["tempo"] = round(tempo, 3)
        items.append(Planned(shot["id"], shot["narration"]["start_s"], text,
                             cache.output_path(out_dir, shot["id"], inputs, "wav"), inputs, shot["narration"]["text"]))
    return items, choice


@dataclass
class Made:
    item: Planned
    cache_hit: bool
    duration_s: float


def generate(board: dict, only: str | None = None, force: bool = False,
             out_dir: Path | None = None) -> tuple[list[Made], str | None]:
    items, choice = plan(board, out_dir)
    if only:
        items = [i for i in items if i.shot_id.lower() == only.lower()]
        if not items:
            ids = ", ".join(s["id"] for s in board["shots"] if s["narration"])
            raise NarrationError(f"{only} has no narration line. Shots with narration: {ids}")
    needs = [i.shot_id for i in items if i.text is None]
    if needs:
        raise NarrationError(
            f"{', '.join(needs)} {'has' if len(needs) == 1 else 'have'} no {board['language']!r} text yet. "
            f"Write it in narration.translations.{board['language']} (Studio: Sound page). "
            f"Or draft them: python -m pipeline translate --to {board['language']}")
    made = []
    for it in items:
        log = {"module": "audio", "stage": "narration", "shot_id": it.shot_id, "model": it.inputs["model"],
               "params": {k: v for k, v in it.inputs.items() if k != "text"}}
        def speak(tmp, it=it, log=log):
            extra = choice.provider.synthesize(it.text, tmp, log)
            tts.apply_tempo(tmp, it.inputs.get("tempo", 1.0))
            return extra
        res = cache.get_or_generate(it.path, speak, log=log, force=force)
        made.append(Made(it, res.cache_hit, round(tts.wav_duration(res.path), 3)))
    return made, choice.reason


def write_manifest(board: dict, out_dir: Path | None = None) -> dict:
    """Describe every line's current file. Missing files are listed as missing, never generated."""
    out_dir = Path(out_dir or paths.NARRATION)
    items, _ = plan(board, out_dir)
    items = sorted(items, key=lambda it: it.start_s)   # in time order, so "runs into the next line" is right
    total = board["shots"][-1]["start_s"] + board["shots"][-1]["duration_s"]
    entries = []
    for i, it in enumerate(items):
        exists = it.path is not None and it.path.is_file()
        dur = round(tts.wav_duration(it.path), 3) if exists else None
        nxt = items[i + 1].start_s if i + 1 < len(items) else total
        entries.append({
            "shot_id": it.shot_id, "start_s": it.start_s, "duration_s": dur,
            "end_s": round(it.start_s + dur, 3) if exists else None, "text": it.text or it.source_text,
            "needs_text": it.text is None, "file": it.path.name if exists else None,
            "overruns_s": round(max(0.0, it.start_s + dur - nxt), 3) if exists else 0.0,
        })
    manifest = {"language": board["language"], "complete": all(e["file"] for e in entries), "lines": entries}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def read_manifest(out_dir: Path | None = None, require_complete: bool = True) -> dict:
    path = Path(out_dir or paths.NARRATION) / MANIFEST
    if not path.is_file():
        raise NarrationError("No narration yet. Run: python -m pipeline narration")
    m = json.loads(path.read_text(encoding="utf-8"))
    if require_complete and not m["complete"]:
        missing = ", ".join(e["shot_id"] for e in m["lines"] if not e["file"])
        raise NarrationError(f"Narration is missing for {missing}. Run: python -m pipeline narration")
    return m


def cmd_narration(args) -> int:
    board = args.board
    try:
        made, note = generate(board, only=args.shot, force=args.force)
    except NarrationError as e:
        print(e)
        return 1
    except Exception as e:  # provider failure after retries: keep what's done
        write_manifest(board)
        print(f"Narration failed: {type(e).__name__}: {e}\nLines already made are cached. Details in runs.jsonl.")
        return 1
    if note:
        print(note)
    for m in made:
        print(f"{m.item.shot_id:5} {'cache hit' if m.cache_hit else 'generated':9}  "
              f"at {m.item.start_s:4.1f}s  {m.duration_s:4.1f}s long  \"{m.item.text}\"")
    manifest = write_manifest(board)
    for e in manifest["lines"]:
        if e["overruns_s"]:
            print(f"warning: {e['shot_id']} runs {e['overruns_s']}s into the next line or past the end. "
                  f"Shorten it or move the next line later.")
    if not manifest["complete"]:
        print("Some lines aren't generated yet: run without --shot to make them all.")
    return 0
