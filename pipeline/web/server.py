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
from pipeline.core import cache, catalog, config, edits, merge, paths, retry, runlog, setup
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
VERSIONS: Path = ROOT / "storyboard_versions"   # saved cuts (long, 90s, ...); tests point this at a temp dir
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
        # Scene player: each shot's voice lines and subtitle cues, in seconds from the shot's start.
        voiced = [e for e in manifest["lines"] if e["file"]]
        cue_list = subtitles.cues({"lines": voiced}, subtitles.subtitle_texts(b)) if voiced else []
        shots = []
        for s in b["shots"]:
            a0, a1 = s["start_s"], s["start_s"] + s["duration_s"]
            scene = {
                "audio": [{"url": file_url(paths.NARRATION / e["file"]), "offset": round(e["start_s"] - a0, 3),
                           "duration": e["duration_s"]}
                          for e in voiced if e["start_s"] < a1 and e["start_s"] + e["duration_s"] > a0],
                "subs": [{"start": round(c0 - a0, 3), "end": round(c1 - a0, 3), "text": t}
                         for c0, c1, t in cue_list if c0 < a1 and c1 > a0],
            }
            assets = status_mod.find_assets(b, s)
            kf_urls = {r: file_url(paths.KEYFRAMES / f) if f else None
                       for r, f in (kf.get(s["id"]) or {"files": {}})["files"].items()}
            clip_info = {r: {"source": c["source"], "url": file_url(paths.SHOTS / c["file"]) if c["file"] else None}
                         for r, c in (clips.get(s["id"]) or {"clips": {}})["clips"].items()}
            shots.append({**{k: s[k] for k in ("id", "start_s", "duration_s", "timeline", "method", "references",
                                                 "keyframe_prompt", "motion_prompt", "camera", "reason", "status",
                                                 "transition_in")},
                          "narration": s["narration"], "keyframes": assets["keyframe"], "keyframe_urls": kf_urls,
                          "clips": assets["clip"], "clip_info": clip_info, "scene": scene,
                          "own_image": bool(s.get("keyframe_image"))})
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
        nlines = sb.narration_lines(b)
        translations = {l["id"]: (l.get("translations") or {}) for l in nlines}
        translation_sources = {l["id"]: (l.get("translation_source") or {}) for l in nlines}
        return {
            "title": b["title"], "language": b["language"], "subtitle_language": b["subtitle_language"],
            "duration": total, "shots": shots, "characters": chars, "voice": voice,
            "voice_complete": manifest["complete"], "music_cues": b["music_cues"], "end_card": b["end_card"],
            "modes": modes, "narration_settings": {**{k: b["providers"]["narration"]["params"].get(k) for k in ("voice", "style")},
                                   "addis_voice": tts.addis_settings(b["providers"]["narration"],
                                                                     b["language"] if b["language"] in tts.ADDIS_LANGUAGES else "am")["voice_id"],
                                   "tempo": float(b["providers"]["narration"]["params"].get("tempo") or 1.0)},
            "voices": VOICES, "radio_cut": radio, "music": mus, "translations": translations,
            "lines": [{k: l[k] for k in ("id", "shot", "start_s", "text")} for l in nlines],
            "narration_rules": sb.narration_rules(b),
            "translation_sources": translation_sources,
            "films": {r: file_url(assemble_mod.film_path(r)) for r in b["aspect_ratios"]},
            "aspect_ratios_order": ["16:9", "9:16"],
            "films_current": assemble_mod.up_to_date(b),
            "addis_language": b["language"] in tts.ADDIS_LANGUAGES,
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

    # ---------- cut: timing, versions, vertical frame ----------

    def VERSIONS_DIR() -> Path:          # read at call time, so tests can redirect it
        return VERSIONS

    NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,30}$")

    def _version_path(name: str) -> Path:
        if not NAME_RE.match(name or ""):
            raise UserError("A version name is 1-30 letters, digits, - or _.")
        return VERSIONS_DIR() / f"{name}.json"

    def _film_len(b: dict) -> float:
        return round(b["shots"][-1]["start_s"] + b["shots"][-1]["duration_s"], 2)

    def _same_cut(a: dict, b: dict) -> bool:
        key = lambda x: ([(s["id"], s["start_s"], s["duration_s"]) for s in x["shots"]],
                         [(l["id"], l["start_s"]) for l in sb.narration_lines(x)],
                         x["providers"]["narration"]["params"].get("tempo"))
        return key(a) == key(b)

    @app.get("/api/cut")
    def cut_state() -> dict:
        b = board()
        versions = []
        for f in sorted(VERSIONS_DIR().glob("*.json")) if VERSIONS_DIR().is_dir() else []:
            try:
                v = sb.load(f)
            except Exception as e:  # noqa: BLE001 - show a broken version, don't hide it
                versions.append({"name": f.stem, "error": str(e)})
                continue
            versions.append({"name": f.stem, "duration": _film_len(v), "current": _same_cut(v, b),
                             "tempo": float(v["providers"]["narration"]["params"].get("tempo") or 1.0),
                             "vertical": v["providers"]["mixer"]["params"].get("vertical", "crop"),
                             "drafts": {r: file_url(paths.FILM / f"version_{f.stem}_{paths.ratio_tag(r)}.mp4")
                                        for r in ("16:9", "9:16")}})
        return {"duration": _film_len(b), "vertical": shots_mod.vertical_mode(b),
                "vertical_modes": list(shots_mod.VERTICAL_MODES),
                "tempo": float(b["providers"]["narration"]["params"].get("tempo") or 1.0),
                "challenge_max": sb.MAX_FILM_S, "versions": versions}

    def _retime(b: dict, o: dict):
        from pipeline.core import retime
        num = lambda k, d=None: (float(o[k]) if o.get(k) not in (None, "") else d)
        return retime.make(b, narration.write_manifest(b), tempo=num("tempo"), lead=num("lead", retime.LEAD_S),
                           tail=num("tail", retime.TAIL_S), min_still=num("min_still", retime.MIN_STILL_S),
                           min_clip=num("min_clip"), end_card=num("end_card"))

    @app.post("/api/retime/preview")
    def retime_preview(opts: dict = Body(...)) -> dict:
        b = board()
        new, timing, rows, length, est = _retime(b, opts)
        return {"total": timing["total"], "estimated": sorted(est), "silences": timing["silences"],
                "rows": [{"shot": r.shot, "old": r.old, "new": r.new, "lines": [
                    {"id": i, "start": timing["lines"][i], "length": length[i]} for i in r.lines]} for r in rows]}

    @app.post("/api/retime/apply")
    def retime_apply(opts: dict = Body(...), save_as: str | None = Body(None)) -> dict:
        with _job:
            b = board()
            new, timing, _, _, est = _retime(b, opts)
            if est:
                raise UserError(f"{', '.join(sorted(est))} not voiced yet; voice them first so the timing is real.")
            rep = sb.validate(new)
            if rep.errors:
                raise UserError("That timing would be invalid: " + "; ".join(map(str, rep.errors[:3])))
            if save_as:
                VERSIONS_DIR().mkdir(exist_ok=True)
                sb.save(new, _version_path(save_as))
                return {"ok": True, "message": f"Saved as version '{save_as}' ({timing['total']:g} s). "
                                               "The current film is unchanged."}
            save(new)
        return {"ok": True, "message": f"Applied: the film now runs {timing['total']:g} s. "
                                       "Press Build film to render it."}

    @app.post("/api/versions/use")
    def version_use(name: str = Body(..., embed=True)) -> dict:
        with _job:
            v = sb.load(_version_path(name))
            save(v)
        return {"ok": True, "message": f"'{name}' is now the film ({_film_len(v):g} s). Press Build film to render it at full size."}

    @app.post("/api/versions/save")
    def version_save(name: str = Body(..., embed=True)) -> dict:
        with _job:
            VERSIONS_DIR().mkdir(exist_ok=True)
            sb.save(board(), _version_path(name))
        return {"ok": True, "message": f"Saved the current film as version '{name}'."}

    @app.post("/api/versions/draft")
    def version_draft(name: str = Body(..., embed=True)) -> dict:
        with _job:
            v = sb.load(_version_path(name))
            results, _, loud = assemble_mod.draft(v, f"version_{name}")
            # the draft rewrote the shared manifests for this version; put the film's own back
            b = board()
            narration.write_manifest(b)
            shots_mod.write_manifest(b)
        return {"ok": True, "message": f"Draft of '{name}' ready (480p, both shapes): "
                + ", ".join(f"{r.ratio} {'unchanged' if r.cache_hit else f'built in {r.seconds:.0f}s'}" for r in results)}

    @app.post("/api/film/vertical")
    def set_vertical(mode: str = Body(..., embed=True)) -> dict:
        if mode not in shots_mod.VERTICAL_MODES:
            raise UserError(f"Unknown vertical mode {mode}")
        with _job:
            b = board()
            b["providers"]["mixer"]["params"]["vertical"] = mode
            save(b)
        label = {"crop": "the centre crop", "fit_blur": "the whole picture over a blurred fill"}[mode]
        return {"ok": True, "message": f"The 9:16 film now uses {label}. Press Build film to render it."}

    # ---------- crop editor ----------

    def _editor(b: dict, shot: str) -> dict:
        info = keyframes.editor_info(b, shot)
        return {**info, "master": file_url(info["master"]), "generated_master": file_url(info["generated_master"]),
                "ratios": {r: {**v, "file": file_url(v["file"])} for r, v in info["ratios"].items()}}

    def _recut(b: dict, shot: str) -> str:
        """Crops from the shot's original, then that shot's clips. Nothing else is touched."""
        out = keyframes.generate(b, only=shot)
        save(b)
        keyframes.write_manifest(b)
        made = shots_mod.generate(b, only=shot)
        shots_mod.write_manifest(b)
        fresh = [m for m in made if not m.cache_hit]
        note = f" ({out.note})" if out.note else ""
        return f"{shot}: crops updated, {len(fresh)} clip(s) re-rendered{note}. Press 'Update film' to put it in the film."

    @app.get("/api/keyframes/{shot}/editor")
    def crop_editor(shot: str) -> dict:
        try:
            return _editor(board(), shot)
        except keyframes.KeyframeError as e:
            raise UserError(str(e)) from e

    @app.post("/api/keyframes/{shot}/frame")
    def crop_apply(shot: str, ratio: str = Body(...), x: float = Body(...), y: float = Body(...),
                   scale: float = Body(1.0)) -> dict:
        with _job:
            b = board()
            try:
                keyframes.set_frame(b, shot, ratio, x, y, scale)
                msg = _recut(b, shot)
            except keyframes.KeyframeError as e:
                raise UserError(str(e)) from e
            return {"ok": True, "message": msg, "editor": _editor(b, shot)}

    @app.post("/api/keyframes/{shot}/upload")
    async def crop_upload(shot: str, file: UploadFile = File(...)) -> dict:
        data = await file.read()
        if len(data) > 30 * 1024 * 1024:
            raise UserError("That image is over 30 MB.")
        with _job:
            b = board()
            try:
                path = keyframes.save_upload(b, shot, data)
                next(s for s in b["shots"] if s["id"] == shot)["status"] = "generated"
                msg = _recut(b, shot)
            except keyframes.KeyframeError as e:
                raise UserError(str(e)) from e
            return {"ok": True, "message": f"Your image is now {shot}'s original ({path.name}). " + msg,
                    "editor": _editor(b, shot)}

    @app.post("/api/keyframes/{shot}/use-generated")
    def crop_use_generated(shot: str) -> dict:
        with _job:
            b = board()
            try:
                keyframes.use_generated(b, shot)
                msg = _recut(b, shot)
            except keyframes.KeyframeError as e:
                raise UserError(str(e)) from e
            return {"ok": True, "message": "Back to the generated image. " + msg, "editor": _editor(b, shot)}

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

    # ---------- Addis AI voice (Amharic) ----------

    @app.get("/api/addis/voices")
    def addis_voices() -> dict:
        b = board()
        lang = b["language"] if b["language"] in tts.ADDIS_LANGUAGES else "am"
        try:
            voices = tts.addis_voices(lang)
        except Exception as e:  # noqa: BLE001 - no key / offline: say so, don't crash the page
            raise UserError(f"Couldn't load the Addis AI voices: {e}") from e
        s = tts.addis_settings(b["providers"]["narration"], lang)
        return {"language": lang, "voices": voices, "current": s["voice_id"],
                "tempo": float(b["providers"]["narration"]["params"].get("tempo") or 1.0),
                "tempo_range": tts.TEMPO_RANGE}

    @app.get("/api/addis/preview/{voice_id}")
    def addis_preview(voice_id: str) -> dict:
        url = tts.addis_preview_url(voice_id)
        if not url:
            raise UserError("No preview for that voice.")
        return {"url": url}

    @app.post("/api/narration/addis-settings")
    def addis_settings_save(voice_id: str = Body(...), tempo: float = Body(1.0)) -> dict:
        lo, hi = tts.TEMPO_RANGE
        if not lo <= tempo <= hi:
            raise UserError(f"Pace must be between {lo} and {hi}.")
        with _job:
            b = board()
            lang = b["language"] if b["language"] in tts.ADDIS_LANGUAGES else "am"
            if voice_id not in {v["id"] for v in tts.addis_voices(lang)}:
                raise UserError(f"Unknown Addis AI voice {voice_id}")
            params = b["providers"]["narration"]["params"]
            params.setdefault("addis", {}).setdefault("voices", {})[lang] = voice_id
            params["tempo"] = round(tempo, 2)
            save(b)
            missing = sum(1 for e in narration.write_manifest(b)["lines"] if not e["file"])
        return {"ok": True, "message": f"Saved: {voice_id}, pace {tempo:.2f}. {missing} line(s) need voicing; "
                                       "press 'Voice missing lines', then 'Update film'."}

    @app.post("/api/narration/audition")
    def audition(shot: str = Body(...), voice_id: str = Body(...), tempo: float = Body(1.0)) -> dict:
        """Voice ONE line with a voice and pace to compare, without touching the film."""
        import copy
        import time as _t
        with _job:
            b = board()
            lang = b["language"]
            if lang not in tts.ADDIS_LANGUAGES:
                raise UserError("Try-outs are for Addis AI voices (Amharic, Afaan Oromo, Tigrinya).")
            s = next((x for x in sb.narration_lines(b) if x["id"] == shot), None)
            if not s:
                raise UserError(f"{shot} has no narration line.")
            text = narration.line_text(s, lang)
            cfg = copy.deepcopy(b["providers"]["narration"])
            cfg["params"].setdefault("addis", {}).setdefault("voices", {})[lang] = voice_id
            name = f"{shot}_{voice_id}_{tempo:.2f}_{cache.input_hash({'t': text})}.wav"
            out = paths.NARRATION / "auditions" / name
            if not out.is_file():
                out.parent.mkdir(parents=True, exist_ok=True)
                t0 = _t.perf_counter()
                tts.AddisTTS(cfg, lang).synthesize(text, out)
                tts.apply_tempo(out, tempo)
                runlog.append(module="audio", stage="voice_audition", shot_id=shot, model=f"addis:{voice_id}",
                              params={"tempo": tempo, "language": lang}, latency_s=_t.perf_counter() - t0,
                              output=out)
        return {"ok": True, "url": file_url(out), "seconds": round(tts.wav_duration(out), 2)}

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
    def translate_lines(force: bool = Body(False), shot: str | None = Body(None)) -> dict:
        from pipeline.audio import translate as tr
        with _job:
            b = board()
            try:
                done, source = tr.translate(b, b["language"], force=force, only=shot or None)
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

    @app.post("/api/narration/add")
    def add_line(shot: str = Body(...), text: str = Body(...), start_s: float | None = Body(None),
                 translation: str | None = Body(None)) -> dict:
        with _job:
            b = board()
            n = edits.add_line(b, shot, text, start_s, b["language"], translation)
            save(b)
            narration.write_manifest(b)
        need = b["language"] != "en" and not (n.get("translations") or {}).get(b["language"])
        return {"ok": True, "message": f"Line {n['id']} added over {shot} at {n['start_s']:g} s."
                + (f" Next: 'Draft {edits.LANGUAGES.get(b['language'], b['language'])}' for it (or type it), " if need else " Next: ")
                + "'Voice it', then 'Update film'."}

    @app.post("/api/narration/remove")
    def remove_line(shot: str = Body(..., embed=True)) -> dict:
        with _job:
            b = board()
            edits.remove_line(b, shot)
            save(b)
            narration.write_manifest(b)
        return {"ok": True, "message": f"{shot}'s line removed (the old version is in storyboard_history/). "
                                       "Press 'Update film' to take it out of the film."}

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
