"""Translate the narration lines into another language (an AI draft the author reviews).

    python -m pipeline translate --to am            fill in lines that have no Amharic yet
    python -m pipeline translate --to am --force    redo every line

Amharic, Afaan Oromo and Tigrinya go to Addis AI's translation endpoint when
ADDIS_API_KEY is set (line by line, keeping every "…" pause); other languages, or
--engine gemini, use the Director's language model (Gemini), with the whole script
sent in one request so the lines read as one voice. The result goes into
narration.translations.<lang>, and narration.translation_source.<lang> records
where it came from ("machine: <model>, <date>"); the author's own edit on the
Sound page replaces that with "author". The English text is never changed, so
subtitles stay as they were.

Changed at the author's request on 2026-11-25 (DECISIONS D-80; before that the
studio refused to translate, D-44).
"""

from __future__ import annotations

import json
import re
from datetime import date

from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.director.providers import Conversation

LANGUAGE_NAMES = {"am": "Amharic", "om": "Afaan Oromo", "ti": "Tigrinya", "en": "English"}

SYSTEM = """You translate the narration of a short film into {name}.

The narrator is a young Ethiopian man remembering something that happened to him. The voice is calm,
warm and slow, like someone remembering, not performing. Translate into natural spoken {name}
(as a native speaker would say it aloud), in {script}, first person, matching each English line's meaning
exactly. Do not add, explain or drop anything; this is a true story and its facts must not change.
Keep each line about as long as the English when spoken, because it must fit the same time in the film.
Proper nouns: Woldia University, Addis Ababa, birr: use the usual {name} forms.
Where an English line has "…", put "…" at the same point in the translation: it is a real pause
in the voice, so keep the same number of them. The family who took the students in were strangers
who did not know them: never word it so they sound like the narrator's own family.

Reply with JSON only: {{"translations": {{"<shot id>": "<line in {name}>", ...}}}} with every shot id given."""

SCRIPT = {"am": "Ge'ez (Ethiopic) script", "ti": "Ge'ez (Ethiopic) script", "om": "Latin script (Qubee)"}


class TranslateError(Exception):
    pass


def lines_to_translate(board: dict, lang: str, force: bool = False, only: str | None = None) -> list[dict]:
    """Lines without a translation, or whose machine translation is of English that has since changed.
    With `only`, just that shot's line (redone even if it has one)."""
    lines = sb.narration_lines(board)
    if only:
        line = next((l for l in lines if l["id"].lower() == only.lower()), None)
        if not line:
            raise TranslateError(f"No narration line {only}.")
        return [line]

    def needs(n: dict) -> bool:
        has = (n.get("translations") or {}).get(lang, "").strip()
        stale = "English changed" in (n.get("translation_source") or {}).get(lang, "")
        return force or not has or stale
    return [l for l in lines if needs(l)]


def _parse(text: str) -> dict[str, str]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise TranslateError("The model's reply had no JSON.")
    data = json.loads(m.group(0))
    out = data.get("translations", data)
    if not isinstance(out, dict):
        raise TranslateError("The model's reply wasn't a set of lines.")
    return {str(k): str(v).strip() for k, v in out.items() if str(v).strip()}


ADDIS_TRANSLATE = "https://api.addisassistant.com/api/v1/translate"
ADDIS_LANGS = ("am", "om", "ti")
http = None   # tests replace this; defaults to requests.post


def _addis_call(text: str, lang: str, line_id: str) -> str:
    """One English text to `lang` with Addis AI's translation endpoint (retried, logged)."""
    import time
    import requests
    from pipeline.core import config, retry, runlog
    key = config.get_key("ADDIS_API_KEY")
    if not key:
        raise TranslateError("ADDIS_API_KEY is missing. Add it in Setup (free credit at https://addisassistant.com/apikeys).")
    post = http or requests.post

    def call() -> str:
        r = post(ADDIS_TRANSLATE, json={"text": text, "source_language": "en", "target_language": lang},
                 headers={"x-api-key": key, "Content-Type": "application/json"}, timeout=60)
        if r.status_code in (429, 502, 503):
            raise RuntimeError(f"Addis AI translate HTTP {r.status_code}: {r.text[:200]}")
        if r.status_code != 200:
            raise retry.PermanentError(f"Addis AI translate HTTP {r.status_code}: {r.text[:200]}")
        out = ((r.json() or {}).get("data") or {}).get("translation")
        if not out:
            raise retry.PermanentError("Addis AI translate reply had no translation")
        return str(out).strip()

    log = {"module": "audio", "stage": "translate", "shot_id": line_id, "model": "addis:translate",
           "params": {"source": "en", "target": lang}}
    t0 = time.perf_counter()
    try:
        out = retry.with_retries(call, on_failure=lambda n, e, w: runlog.append(
            **log, status="retry" if w else "error", error=f"attempt {n}: {type(e).__name__}: {e}"))
    except Exception:
        raise
    runlog.append(**log, latency_s=time.perf_counter() - t0, cost_estimate_usd=0.0, status="ok")
    return out


def translate_addis(board: dict, lang: str, lines: list[dict]) -> dict[str, str]:
    """Each line with Addis AI. The "…" pauses must survive: if the whole-line translation lost
    or added one, the line is translated segment by segment and joined with "…" instead."""
    from pipeline.audio.narration import segments
    out = {}
    for l in lines:
        segs = segments(l["text"])
        whole = _addis_call(l["text"], lang, l["id"])
        if len(segs) == 1 or len(segments(whole)) == len(segs):
            out[l["id"]] = whole
        else:
            out[l["id"]] = "… ".join(_addis_call(s, lang, f"{l['id']}.{k}") for k, s in enumerate(segs, 1))
    return out


def engine_for(lang: str, engine: str | None = None) -> str:
    """'addis' for Amharic, Afaan Oromo and Tigrinya when ADDIS_API_KEY is set, else 'gemini'."""
    from pipeline.core import config
    if engine:
        return engine
    return "addis" if lang in ADDIS_LANGS and config.get_key("ADDIS_API_KEY") else "gemini"


def translate(board: dict, lang: str, force: bool = False, only: str | None = None,
              engine: str | None = None) -> tuple[dict[str, str], str]:
    """Translate the lines that need it. Updates board in memory. Returns ({shot: text}, source note)."""
    if lang == "en":
        raise TranslateError("The narration is written in English; pick another language, e.g. am.")
    shots = lines_to_translate(board, lang, force, only)
    if not shots:
        return {}, "nothing to translate"
    if engine_for(lang, engine) == "addis":
        if lang not in ADDIS_LANGS:
            raise TranslateError(f"Addis AI translates into am, om and ti, not {lang}.")
        got = translate_addis(board, lang, shots)
        source = f"machine: addis-translate, {date.today().isoformat()}"
        for n in shots:
            n.setdefault("translations", {})[lang] = got[n["id"]]
            n.setdefault("translation_source", {})[lang] = source
        return got, source
    choice = registry.get(board, "director")
    if choice.mode != "real":
        raise TranslateError("Translation needs the language model (Gemini). "
                             + (choice.reason or "Set providers.director.mode to real.")
                             + " Or type the lines yourself on the Sound page.")
    name = LANGUAGE_NAMES.get(lang, lang)
    convo = Conversation(SYSTEM.format(name=name, script=SCRIPT.get(lang, "its usual script")))
    script = "\n".join(f"{s['id']} (at {s['start_s']} s): {s['text']}" for s in shots)
    ask = f"Translate these narration lines into {name}:\n\n{script}"
    all_lines = sb.narration_lines(board)
    if len(shots) < len(all_lines):
        # translating part of the script: show the whole film's narration so the voice stays consistent
        whole = "\n".join(f"{s['id']}: {s['text']}" + (
            f"  [{name}: {s['translations'][lang]}]" if (s.get('translations') or {}).get(lang) else "")
            for s in all_lines)
        ask += f"\n\nFor context only (do not return these), the whole narration:\n{whole}"
    convo.turns.append(("user", ask))
    # A busy model (HTTP 503) is common on the free tier: fall back to the next model in
    # providers.director.params.fallback_models, and record which one actually translated.
    models = [choice.config["model"]] + list(choice.config["params"].get("fallback_models") or [])
    reply, used, last_err = None, None, None
    for model in models:
        provider = type(choice.provider)({**choice.config, "model": model})
        try:
            reply, used = provider.ask(convo, board, stage="translate"), model
            break
        except Exception as e:  # noqa: BLE001 - try the next model, report the last error
            last_err = e
            busy = any(w in str(e).lower() for w in ("503", "429", "overloaded", "high demand", "quota", "timed out", "timeout"))
            if not busy:
                raise
    if reply is None:
        raise last_err
    got = _parse(reply)
    missing = [s["id"] for s in shots if s["id"] not in got]
    if missing:
        raise TranslateError(f"The model skipped {', '.join(missing)}; nothing was saved. Try again.")
    source = f"machine: {used}, {date.today().isoformat()}"
    for n in shots:
        n.setdefault("translations", {})[lang] = got[n["id"]]
        n.setdefault("translation_source", {})[lang] = source
    return {s["id"]: got[s["id"]] for s in shots}, source


def cmd_translate(args) -> int:
    from pathlib import Path
    from pipeline.core import storyboard as sb
    board = args.board
    try:
        done, source = translate(board, args.to, force=args.force, engine=getattr(args, "engine", None))
    except TranslateError as e:
        print(e)
        return 1
    except Exception as e:  # network/model failure after retries: nothing was saved
        print(f"Translation failed, nothing saved: {type(e).__name__}: {e}\n"
              "If the model is busy (HTTP 503), try again in a minute. Details in runs.jsonl.")
        return 1
    if not done:
        print(f"Every line already has {LANGUAGE_NAMES.get(args.to, args.to)} text. Use --force to redo them.")
        return 0
    sb.save(board, Path(args.storyboard))
    for sid, text in done.items():
        eng = next(l for l in sb.narration_lines(board) if l["id"] == sid)["text"]
        print(f"{sid:5} {text}\n      ({eng})")
    print(f"\nSaved as a draft ({source}). Check the words on the Sound page, then: "
          f"python -m pipeline narration")
    return 0
