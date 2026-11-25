"""Studio server: every endpoint calls the same pipeline function the CLI uses.

Safety:
- binds to 127.0.0.1 only (see app.py); no CORS, so other sites can't call it;
- /files serves only outputs/ and references/, never .env or code;
- keys are accepted, tested and written to .env, never returned or logged;
- one mutating job at a time (the pipeline writes shared files).
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

import tempfile

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from pipeline import ROOT
from pipeline.core import catalog, config, edits, merge, paths, retry, runlog, setup
from pipeline.core import providers as registry
from pipeline.core import status as status_mod
from pipeline.core import storyboard as sb

# Importing these registers every stage's mock/real provider.
from pipeline.audio import music, narration, radio_cut, subtitles, tts  # noqa: F401
from pipeline.scenes import keyframes, shots as shots_mod
from pipeline.mixer import assemble as assemble_mod, film as film_mod
from pipeline.characters import sheets
from pipeline.director import direct
from pipeline.director.diff import format_diff
from pipeline.mixer import credits

WEB_DIR = ROOT / "web"
SERVABLE = ("outputs", "references")
VOICES = ["Enceladus", "Algieba", "Sulafat", "Charon", "Achernar", "Vindemiatrix", "Gacrux", "Iapetus",
          "Umbriel", "Schedar", "Achird", "Kore", "Puck", "Zephyr", "Fenrir", "Leda", "Orus", "Aoede",
          "Callirrhoe", "Autonoe", "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Alnilam",
          "Pulcherrima", "Zubenelgenubi", "Sadachbia", "Sadaltager"]

STORYBOARD: Path = sb.STORYBOARD_PATH      # tests point this at a copy
_job = threading.Lock()


def board() -> dict:
    return sb.load(STORYBOARD)


def save(b: dict) -> Path | None:
    return sb.save(b, STORYBOARD)


def scrub(text: str) -> str:
    for secret in config.secret_values():
        text = text.replace(secret, "***")
    return text


def file_url(path: Path | None) -> str | None:
    if not path or not Path(path).is_file():
        return None
    try:
        rel = Path(path).resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return None   # outside the project: never served
    return f"/files/{rel}?v={int(Path(path).stat().st_mtime)}"


class UserError(Exception):
    """A problem the person can fix (shown as-is, HTTP 400)."""


def create_app() -> FastAPI:
    app = FastAPI(title="The 20 Birr Studio", docs_url=None, redoc_url=None)

    # Problems the person can fix → 400 with the message as-is. Registered per type: a handler
    # for bare Exception runs in Starlette's error middleware, which re-raises after responding.
    async def user_error(_req, exc: Exception):
        return JSONResponse({"error": scrub(str(exc))}, status_code=400)

    for exc_type in (UserError, sb.StoryboardError, status_mod.StatusError, narration.NarrationError,
                     music.MusicError, merge.MergeError, edits.EditError):
        app.add_exception_handler(exc_type, user_error)

    async def provider_limit(_req, exc: Exception):
        text = str(exc)
        if isinstance(exc, retry.QuotaExceeded):
            m = re.search(r"limit: ([^)]*)\)", text)
            when = re.search(r"retry in ([0-9hms.]+)", text)
            msg = (f"The free daily limit is used up ({m.group(1) if m else 'daily quota'}). "
                   f"It resets in about {when.group(1) if when else 'a day'}. "
                   f"Everything already made is kept; run it again after the reset and only the missing parts are requested.")
        elif isinstance(exc, retry.RateLimited):
            msg = "The provider asked us to slow down and the retries ran out. Wait a minute and try again."
        else:
            msg = f"The provider refused the request: {text}"
        return JSONResponse({"error": scrub(msg)}, status_code=429 if isinstance(exc, retry.RateLimited) else 400)

    for exc_type in (retry.QuotaExceeded, retry.RateLimited, retry.PermanentError):
        app.add_exception_handler(exc_type, provider_limit)

    @app.exception_handler(Exception)
    async def unexpected(_req, exc: Exception):
        return JSONResponse({"error": scrub(f"{type(exc).__name__}: {exc}")}, status_code=500)

    # ---------- state ----------

    @app.get("/api/state")
    def state() -> dict:
        b = board()
        total = b["shots"][-1]["start_s"] + b["shots"][-1]["duration_s"]
        manifest = narration.write_manifest(b)
        lines = {e["shot_id"]: e for e in manifest["lines"]}
        kf = keyframes.write_manifest(b)["shots"]
        clips = shots_mod.write_manifest(b)["shots"]
        shots = []
        for s in b["shots"]:
            assets = status_mod.find_assets(b, s)
            kf_urls = {r: file_url(paths.KEYFRAMES / f) if f else None
                       for r, f in (kf.get(s["id"]) or {"files": {}})["files"].items()}
            clip_info = {r: {"source": c["source"], "url": file_url(paths.SHOTS / c["file"]) if c["file"] else None}
                         for r, c in (clips.get(s["id"]) or {"clips": {}})["clips"].items()}
            shots.append({**{k: s[k] for k in ("id", "start_s", "duration_s", "timeline", "method", "references",
                                                 "keyframe_prompt", "motion_prompt", "camera", "reason", "status",
                                                 "transition_in")},
                          "narration": s["narration"], "keyframes": assets["keyframe"], "keyframe_urls": kf_urls,
                          "clips": assets["clip"], "clip_info": clip_info})
        voice = []
        for e in manifest["lines"]:
            voice.append({**e, "url": file_url(paths.NARRATION / e["file"]) if e["file"] else None})
        chars = [{**c, "url": file_url(ROOT / c["reference"])} for c in b["characters"]]
        modes = []
        for st in registry.STAGES:
            ch = registry.choose(b, st)
            modes.append({"stage": st, "requested": ch.requested, "mode": ch.mode, "reason": ch.reason,
                          "model": b["providers"][st]["model"]})
        radio = {r: file_url(paths.FILM / f"radio_cut_{paths.ratio_tag(r)}.mp4") for r in b["aspect_ratios"]}
        srt = paths.SUBTITLES / f"subtitles_{b['subtitle_language']}.srt"
        mparams = b["providers"]["music"]["params"]
        pick = music.chosen(b)
        mus = {"hash": music.music_hash(b), "caption": mparams["caption"], "bpm": mparams["bpm"],
               "chosen": pick.id if pick else None, "reason": mparams.get("chosen_reason"),
               "start_at_s": music.trim_start(b), "mode": registry.choose(b, "music").mode,
               "hf_token": bool(config.get_key("HF_TOKEN")), "licenses": music.LICENSES,
               "mute_windows": music.voice_windows(
                   [{**e, "duration_s": e["duration_s"] or len(e["text"].split()) / 2.3} for e in manifest["lines"]]),
               "tracks": [{**t.public(), "url": file_url(t.path)} for t in music.library(b)]}
        translations = {s["id"]: (s["narration"].get("translations") or {}) for s in b["shots"] if s["narration"]}
        translation_sources = {s["id"]: (s["narration"].get("translation_source") or {})
                               for s in b["shots"] if s["narration"]}
        return {
            "title": b["title"], "language": b["language"], "subtitle_language": b["subtitle_language"],
            "duration": total, "shots": shots, "characters": chars, "voice": voice,
            "voice_complete": manifest["complete"], "music_cues": b["music_cues"], "end_card": b["end_card"],
            "modes": modes, "narration_settings": {k: b["providers"]["narration"]["params"].get(k) for k in ("voice", "style")},
            "voices": VOICES, "radio_cut": radio, "music": mus, "translations": translations,
            "translation_sources": translation_sources,
            "films": {r: file_url(assemble_mod.film_path(r)) for r in b["aspect_ratios"]},
            "aspect_ratios_order": ["16:9", "9:16"],
            "languages": edits.LANGUAGES, "missing_translations": edits.missing_translations(b, b["language"]),
            "end_card_preview": credits.end_card(b), "subtitles": srt.read_text(encoding="utf-8") if srt.is_file() else None,
        }

    @app.get("/api/log")
    def log(n: int = 60) -> list[dict]:
        return runlog.read()[-n:][::-1]

    # ---------- setup: keys and modes ----------

    @app.get("/api/keys")
    def keys(test: bool = False) -> list[dict]:
        cat = catalog.load()
        rows = setup.key_rows(do_test=test, catalog=cat)
        out = []
        for c, r in zip(cat["categories"], rows):
            p = catalog.default_provider(c)
            out.append({"category": c["id"], "title": c["title"], "stages": c["stages"], "provider": p["name"],
                        "used_for": p["used_for"], "free_tier": p["free_tier"], "how_to": p["how_to"],
                        "links": {k: p.get(k) for k in ("signup_url", "key_url", "docs_url")},
                        "env": [{"name": e["name"], "label": e["label"], "secret": e["secret"],
                                 "set": r["found"].get(e["name"], False)} for e in p["env"]],
                        "optional": r["optional"],
                        "test": None if r["test"] is None else {"ok": r["test"].ok, "message": r["test"].message}})
        return out

    @app.post("/api/keys/{category}")
    def save_keys(category: str, values: dict[str, str] = Body(...)) -> dict:
        cat = next((c for c in catalog.load()["categories"] if c["id"] == category), None)
        if not cat:
            raise UserError(f"Unknown category {category}")
        p = catalog.default_provider(cat)
        names = catalog.env_names(p)
        new = {k: v.strip() for k, v in values.items() if k in names and v and v.strip()}
        if not new:
            raise UserError("Paste a key first.")
        merged = {**config.env_values(), **new}
        missing = [n for n in names if n not in merged]
        if missing:
            raise UserError(f"Also needed: {', '.join(missing)}")
        result = catalog.run_test(p, merged)
        if not result.ok:
            raise UserError(f"Test failed, nothing saved: {result.message}")
        with _job:
            setup.write_env(new)
        return {"ok": True, "message": f"Saved to your .env ({result.message})"}

    @app.post("/api/modes")
    def set_modes(modes: dict[str, str] = Body(...)) -> dict:
        with _job:
            b = board()
            for st, m in modes.items():
                if st not in registry.STAGES or m not in ("mock", "real"):
                    raise UserError(f"Bad mode {st}={m}")
                b["providers"][st]["mode"] = m
            save(b)
        return {"ok": True}

    # ---------- story ----------

    @app.post("/api/director/propose")
    def propose(instruction: str = Body(..., embed=True)) -> dict:
        if not instruction.strip():
            raise UserError("Type an instruction first.")
        p = direct.propose(board(), instruction, "edit")
        return {"mode": p.mode, "fallback": p.fallback_reason, "usable": p.usable, "problems": p.problems[:10],
                "summary": p.reply.summary if p.reply else "", "questions": p.reply.questions if p.reply else [],
                "diff": format_diff(p.changes) if p.usable else "",
                "memory_touched": any(c.memory for c in p.changes),
                "proposed": p.reply.storyboard if p.usable and p.changes else None}

    @app.post("/api/director/save")
    def save_story(storyboard: dict = Body(..., embed=True)) -> dict:
        with _job:
            backup = save(storyboard)
        return {"ok": True, "backup": backup.name if backup else None}

    # ---------- status (shots and characters) ----------

    @app.post("/api/status/{item_id}/{action}")
    def change_status(item_id: str, action: str) -> dict:
        if action not in ("approve", "redo"):
            raise UserError("action must be approve or redo")
        with _job:
            b = board()
            iid, old, new = status_mod.set_status(b, item_id, action)
            save(b)
        return {"ok": True, "message": f"{iid}: {old} → {new}"}

    # ---------- characters ----------

    @app.post("/api/characters/import")
    def import_refs() -> dict:
        with _job:
            b = board()
            rows = sheets.import_references(b)
            save(b)
        return {"ok": True, "rows": [{"id": i, "message": m} for i, m in rows]}

    @app.post("/api/characters/{cid}/generate")
    def generate_char(cid: str) -> dict:
        with _job:
            b = board()
            try:
                msg, hit = sheets.generate(b, cid, force=True)
            finally:
                save(b)
        return {"ok": True, "message": msg}

    # ---------- scenes ----------

    @app.post("/api/keyframes/generate")
    def gen_keyframes(shot: str | None = Body(None), force: bool = Body(False)) -> dict:
        with _job:
            b = board()
            try:
                out = keyframes.generate(b, only=shot or None, force=force)
            except keyframes.KeyframeError as e:
                raise UserError(str(e)) from e
            finally:
                save(b)
                keyframes.write_manifest(b)
        made = [m for m in out.made if not m.cache_hit]
        msg = f"Keyframes: {len(made)} generated, {len(out.made) - len(made)} already there."
        if out.skipped:
            msg += f" Skipped approved: {', '.join(out.skipped)}."
        if out.stopped:
            msg += f"\nStopped: {out.stopped}. Finished frames are cached; run again after the allowance resets."
        if out.note:
            msg += "\n" + out.note
        return {"ok": True, "message": msg}

    @app.post("/api/film/assemble")
    def build_film(everything: bool = Body(False, embed=True)) -> dict:
        """everything=False: just edit the film from what exists. True: run every stage first (python -m pipeline film)."""
        with _job:
            b = board()
            if everything:
                stages, final = film_mod.run_film(b, STORYBOARD)
                if not final:
                    raise UserError("The film could not be assembled: "
                                    + "; ".join(f"{r.name}: {r.note}" for r in stages if not r.ok))
                results, inp, loud = final
                notes = [f"{r.name}: {r.note}" for r in stages if r.name != "assemble"]
            else:
                results, inp, loud = assemble_mod.assemble(b)
                notes = []
        msg = "\n".join(notes + [f"{r.ratio}: {'unchanged' if r.cache_hit else f'built in {r.seconds:.0f}s'}"
                                 for r in results])
        if loud.get("output_i") is not None:
            msg += f"\nSound: {loud['output_i']} LUFS, true peak {loud['output_tp']} dBTP"
        warnings = list(dict.fromkeys(inp.warnings))
        if warnings:
            msg += f"\n{len(warnings)} warning(s): " + "; ".join(warnings[:4]) + (" …" if len(warnings) > 4 else "")
        return {"ok": True, "message": msg}

    @app.post("/api/shots/render")
    def render_shots(shot: str | None = Body(None), force: bool = Body(False)) -> dict:
        with _job:
            b = board()
            try:
                made = shots_mod.generate(b, only=shot or None, force=force)
            except shots_mod.ShotsError as e:
                raise UserError(str(e)) from e
            finally:
                shots_mod.write_manifest(b)
            todo = shots_mod.wan_todo(b)
        fresh = [m for m in made if not m.cache_hit]
        srcs = sorted({m.source for m in made})
        msg = f"Clips: {len(fresh)} rendered, {len(made) - len(fresh)} already there ({', '.join(srcs)})."
        if todo:
            msg += f"\n{len(todo)} WAN clip(s) use Ken Burns until Wan clips are merged from Kaggle."
        return {"ok": True, "message": msg}

    # ---------- sound ----------

    @app.post("/api/narration/settings")
    def voice_settings(voice: str = Body(...), style: str = Body(...)) -> dict:
        if voice not in VOICES:
            raise UserError(f"Unknown voice {voice}")
        with _job:
            b = board()
            params = b["providers"]["narration"]["params"]
            params["voice"], params["style"] = voice, style.strip()
            save(b)
            missing = sum(1 for e in narration.write_manifest(b)["lines"] if not e["file"])
        return {"ok": True, "message": f"Saved. {missing} line(s) need generating."}

    @app.post("/api/narration/generate")
    def gen_narration(shot: str | None = Body(None), force: bool = Body(False)) -> dict:
        with _job:
            b = board()
            try:
                made, note = narration.generate(b, only=shot or None, force=force)
            finally:
                narration.write_manifest(b)
        return {"ok": True, "note": note,
                "lines": [{"id": m.item.shot_id, "cache_hit": m.cache_hit, "duration_s": m.duration_s} for m in made]}

    @app.post("/api/subtitles")
    def build_subtitles() -> dict:
        with _job:
            path, unchanged = subtitles.build(board())
        return {"ok": True, "unchanged": unchanged, "srt": path.read_text(encoding="utf-8")}

    @app.post("/api/radio-cut")
    def build_radio() -> dict:
        with _job:
            results = radio_cut.build(board())
        return {"ok": True, "files": [{"name": p.name, "duration": d, "url": file_url(p)} for p, d, _ in results]}

    # ---------- music ----------

    @app.post("/api/music/mock")
    def music_mock() -> dict:
        with _job:
            b = board()
            music.make_mock(b)
            music.write_manifest(b)
        return {"ok": True, "message": "Placeholder beds made (one per candidate)."}

    @app.post("/api/music/choose")
    def music_choose(id: str = Body(...), reason: str = Body(...), start_at_s: float = Body(0.0)) -> dict:
        with _job:
            b = board()
            pick = music.choose(b, id, reason, start_at_s)
            save(b)
            music.write_manifest(b)
        return {"ok": True, "message": f"{pick.label} chosen, starting at {start_at_s:g} s. Logged in EXPERIMENTS.md."}

    @app.post("/api/music/hf")
    def music_hf(prompt: str = Body(...), duration_s: float = Body(85.0), seed: int = Body(7101)) -> dict:
        with _job:
            b = board()
            t = music.generate_hf(b, prompt, duration_s, seed)
            music.write_manifest(b)
        return {"ok": True, "message": f"Made {t.id} ({t.duration_s or '?'} s)."}

    @app.post("/api/music/import")
    async def music_import(file: UploadFile = File(...), title: str = Form(...), artist: str = Form(...),
                           url: str = Form(""), license: str = Form(...), note: str = Form("")) -> dict:
        suffix = Path(file.filename or "track").suffix.lower()
        if suffix not in music.AUDIO_EXT:
            raise UserError(f"Not an audio file ({suffix or 'no extension'}).")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / f"upload{suffix}"
            src.write_bytes(await file.read())
            with _job:
                b = board()
                t = music.import_track(b, src, title, artist, url, license, note)
                music.write_manifest(b)
        return {"ok": True, "message": f"Imported {t.label}."}

    # ---------- the author's own edits ----------

    @app.post("/api/translate")
    def translate_lines(force: bool = Body(False, embed=True)) -> dict:
        from pipeline.audio import translate as tr
        with _job:
            b = board()
            try:
                done, source = tr.translate(b, b["language"], force=force)
            except tr.TranslateError as e:
                raise UserError(str(e)) from e
            except Exception as e:  # noqa: BLE001 - busy model etc.: nothing was saved
                raise UserError(f"Translation failed, nothing saved: {e}. If the model is busy, try again "
                                "in a minute.") from e
            if done:
                save(b)
        if not done:
            return {"ok": True, "message": "Every line already has a translation. Edit a line to change it."}
        return {"ok": True, "message": f"Drafted {len(done)} line(s) ({source}). Check each one, fix what "
                                       "doesn't sound right, and save it; then voice the lines."}

    @app.post("/api/language")
    def set_language(language: str = Body(...), subtitle_language: str = Body(...)) -> dict:
        with _job:
            b = board()
            missing = edits.set_language(b, language, subtitle_language)
            save(b)
        msg = f"Narration in {edits.LANGUAGES.get(language, language)}, subtitles in {edits.LANGUAGES.get(subtitle_language, subtitle_language)}."
        if missing:
            msg += f" Write the {language} text for {', '.join(missing)} before generating the voice."
        return {"ok": True, "message": msg, "missing": missing}

    @app.post("/api/narration/line")
    def edit_line(shot: str = Body(...), text: str | None = Body(None), start_s: float | None = Body(None),
                  language: str | None = Body(None), translation: str | None = Body(None)) -> dict:
        with _job:
            b = board()
            edits.edit_line(b, shot, text, start_s, language, translation)
            save(b)
            narration.write_manifest(b)
        return {"ok": True, "message": f"{shot} saved."}

    @app.post("/api/endcard")
    def set_end_card(lines: list[dict] = Body(..., embed=True)) -> dict:
        with _job:
            b = board()
            edits.set_end_card(b, lines)
            save(b)
        return {"ok": True, "message": "End card saved."}

    @app.post("/api/kaggle/{job}/{action}")
    def kaggle_job(job: str, action: str) -> dict:
        """send: upload inputs and start the notebook (returns at once). check: status; merges when done."""
        from pipeline.core import kaggle_runner as kr
        if job not in kr.JOBS or action not in ("send", "check"):
            raise UserError("Unknown Kaggle job or action")
        try:
            with _job:
                b = board()
                if action == "send":
                    kid = kr.push(job, b, STORYBOARD)
                    return {"ok": True, "message": f"Started on Kaggle (GPU T4 x2): https://www.kaggle.com/code/{kid}\n"
                                                   "It runs for a while (about an hour for the Wan clips). "
                                                   "Press 'Check Kaggle' later; results are merged automatically."}
                c = kr.check(job)
                if job == "music":
                    music.write_manifest(b)
                if c.merged is not None:
                    tail = (" Now press 'Render clips' (Scenes) to use them." if job == "wan"
                            else " Choose one on this page.")
                    return {"ok": True, "message": f"Kaggle: {c.status}. Merged {len(c.merged['copied'])} "
                                                   f"file(s).{tail}"}
                hint = {"error": " The notebook failed; open it on kaggle.com to see the error."}.get(c.status, "")
                return {"ok": True, "message": f"Kaggle: {c.status}.{hint}"}
        except kr.KaggleError as e:
            raise UserError(str(e)) from e

    @app.post("/api/merge")
    def merge_kaggle(path: str = Body(..., embed=True)) -> dict:
        with _job:
            r = merge.merge(Path(path.strip().strip('"')))
            music.write_manifest(board())
        return {"ok": True, **r}

    # ---------- files and the page ----------

    @app.get("/files/{rel:path}")
    def files(rel: str):
        target = (ROOT / rel).resolve()
        allowed = [(ROOT / d).resolve() for d in SERVABLE]
        if not any(target.is_relative_to(a) for a in allowed) or not target.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(target)

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
