"""Keyframe critic: one model generates, another checks, and failures are redone.

    attempt 1: the normal keyframe (same prompt, same seed as `keyframes`)  = the baseline
    critic:    a vision model answers a checklist about the picture
    pass?      every blocking check passes   -> done
    fail?      the critic's fixes are added to the prompt, new seed -> attempt 2, 3
    still failing after the last attempt     -> keep the best attempt, flag it for the author

The checklist is built in code from the shot and the rules in CLAUDE.md (content,
each character's identity, no readable text, anatomy, style, dignity, composition),
so every shot is judged by the same rules. The overall verdict is computed here
from the individual checks; the model's own overall opinion is not trusted.

The critic is Gemini (the Director's key and models, set in providers.critic).
Verdicts are cached by the image's content hash, so re-running never pays twice
to judge the same picture. Nothing here changes the film: attempts go to
outputs/critic/, and the author decides whether to use one.

    python -m pipeline critic --judge-only            judge the pictures the film uses now
    python -m pipeline critic --shots S06,S12c        generate -> judge -> redo loop
"""

from __future__ import annotations

import base64
import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

from pipeline.core import cache, config, imagegen, paths, retry, runlog
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.scenes import keyframes as kf

PROMPT_VERSION = 1
TIMEOUT_S = 120
CANDIDATE_SIDE = 1024
REF_SIDE = 512
SEED_STEP = 1000           # attempt k uses seed + (k-1) * SEED_STEP

DEFAULTS = {"max_attempts": 3, "temperature": 0.1}

http = requests.post       # indirection so tests can fake the network


def critic_dir() -> Path:
    return paths.OUTPUTS / "critic"


SYSTEM = """You are the strictest continuity supervisor and image checker on a film set.
You receive image 1 (a candidate film still) and, after it, reference images of the characters
(reference sheets: use them for identity only, i.e. face, age, facial hair, glasses, clothes; ignore
their backgrounds and poses). Answer every check separately, judging only what you can see in image 1.
If you are unsure, the check fails. Be specific in reasons (what you see, where).
For each failed check, write a fix: a short POSITIVE phrase to add to the image prompt that describes
what should be there (e.g. "clean-shaven face", "plain banknote with its printing hidden by the thumb"),
never a negation like "no beard".
Reply with JSON only:
{"checks": [{"id": "<check id>", "pass": true|false, "reason": "<one sentence>"}],
 "fix": "<all fixes joined into one prompt sentence, or empty if everything passes>"}"""


# ---------- checklist ----------

def checklist(board: dict, shot: dict) -> list[dict]:
    """The questions for this shot, built from the storyboard (same rules for every shot)."""
    styles = board["style_blocks"]
    style = styles[kf.STYLE_FOR_TIMELINE.get(shot["timeline"], "present")]
    items = [{"id": "content", "blocking": True,
              "q": f"Does the picture show what the shot asks for: \"{shot['keyframe_prompt']}\" "
                   f"(camera: {shot['camera']})? Judge the main subject, action, place and light; "
                   "ignore small details."},
             {"id": "setting", "blocking": True,
              "q": "Is the picture set in the real place the shot describes (read the shot text above for the "
                   "place), and NOT a plain studio backdrop, a posed portrait looking into the camera, or a "
                   "different kind of room or vehicle (e.g. a Western bedroom instead of a mattress on the "
                   "floor, a large coach instead of a minibus)?"}]
    for i, c in enumerate(kf.shot_characters(board, shot)):
        items.append({"id": f"identity_{c['id']}", "blocking": True,
                      "q": f"Is {c['label']} in the picture, matching reference image {i + 2} and this "
                           f"description: {c['description']}? Check only identity: age, facial hair, "
                           "glasses, hair, clothes and their colors. Ignore any pose, seating or setting in "
                           "the description (the shot decides those). If the shot shows only part of the "
                           "person (e.g. a hand or sleeve), judge only the visible part. If the description "
                           "is a group, only the members the shot text mentions need to be there. Background "
                           "figures do not count."})
    items += [
        {"id": "no_text", "blocking": True,
         "q": "Is the picture free of readable text, letters, numbers and logos (signs, banknote values, "
              "number plates, numbers on vehicles, writing on clothes or walls)?"},
        {"id": "anatomy", "blocking": True,
         "q": "Are faces, hands and bodies natural: no extra or missing fingers or limbs, no merged or "
              "melted features, no duplicated people?"},
        {"id": "style", "blocking": True,
         "q": f"Is it a photorealistic film still (not an illustration, painting or 3D render) with this "
              f"look: {style}?"},
    ]
    refs = set(shot["references"])
    if "R3" in refs:
        items.append({"id": "dignity", "blocking": True,
                      "q": "Is the mother shown with dignity: calm and composed, not begging, not selling, "
                           "no tears, no rags, no signs of hardship?"})
    elif "R4" in refs:
        items.append({"id": "dignity", "blocking": True,
                      "q": "Is the host family shown as generous people with modest means, never as poor "
                           "or helpless?"})
    items.append({"id": "composition", "blocking": False,
                  "q": "Is the main subject near the horizontal centre, so a centred vertical crop would "
                       "keep it?"})
    return items


# ---------- verdict ----------

@dataclass
class Verdict:
    checks: list[dict]               # [{"id", "pass", "reason", "blocking"}]
    fix: str
    model: str
    passed: bool = False
    failed: list[str] = field(default_factory=list)
    score: float = 0.0               # share of all checks that pass

    @classmethod
    def from_reply(cls, items: list[dict], reply: dict, model: str) -> "Verdict":
        """Overall pass is decided here: every blocking check must pass. A check the model
        skipped counts as failed (unsure = fail)."""
        got = {c.get("id"): c for c in reply.get("checks") or [] if isinstance(c, dict)}
        checks = []
        for it in items:
            c = got.get(it["id"])
            ok = bool(c and c.get("pass") is True)
            reason = (c or {}).get("reason") or "the critic did not answer this check"
            checks.append({"id": it["id"], "pass": ok, "reason": reason, "blocking": it["blocking"]})
        failed = [c["id"] for c in checks if not c["pass"]]
        passed = not any(c["blocking"] and not c["pass"] for c in checks)
        score = round(sum(c["pass"] for c in checks) / len(checks), 3)
        return cls(checks, (reply.get("fix") or "").strip(), model, passed, failed, score)

    def to_dict(self) -> dict:
        return {"passed": self.passed, "score": self.score, "failed": self.failed, "fix": self.fix,
                "model": self.model, "checks": self.checks}

    @classmethod
    def from_dict(cls, d: dict) -> "Verdict":
        return cls(d["checks"], d.get("fix", ""), d.get("model", ""), d["passed"], d.get("failed", []),
                   d.get("score", 0.0))


# ---------- critic providers ----------

def critic_config(board: dict) -> dict:
    """providers.critic if present, else the Director's Gemini settings with critic defaults."""
    base = board["providers"].get("critic") or board["providers"]["director"]
    return {**base, "params": {**DEFAULTS, **base.get("params", {})}}


class MockCritic:
    mode = "mock"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def judge(self, items, image, refs, log) -> Verdict:
        reply = {"checks": [{"id": it["id"], "pass": True, "reason": "mock critic"} for it in items]}
        runlog.append(**log, model="mock", latency_s=0.0)
        return Verdict.from_reply(items, reply, "mock")


def _jpeg_part(path: Path, side: int) -> dict:
    img = Image.open(path).convert("RGB")
    img.thumbnail((side, side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}


def _error_text(resp) -> str:
    try:
        return resp.json().get("error", {}).get("message", "")[:200]
    except ValueError:
        return resp.text[:200]


class GeminiCritic:
    mode = "real"

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.key = config.get_key("GEMINI_API_KEY")
        self.exhausted: set[str] = set()

    def models(self) -> list[str]:
        first = self.cfg["model"]
        return [first] + [m for m in self.cfg["params"].get("fallback_models", []) if m != first]

    def _body(self, items, image, refs) -> dict:
        questions = "\n".join(f"- {it['id']}: {it['q']}" for it in items)
        parts = [{"text": "Image 1: the candidate still."}, _jpeg_part(image, CANDIDATE_SIDE)]
        for i, r in enumerate(refs):
            parts += [{"text": f"Image {i + 2}: reference sheet."}, _jpeg_part(r, REF_SIDE)]
        parts.append({"text": f"Checks:\n{questions}"})
        return {"systemInstruction": {"parts": [{"text": SYSTEM}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": self.cfg["params"]["temperature"],
                                     "responseMimeType": "application/json"}}

    def _call(self, model: str, body: dict) -> dict:
        url = f"{self.cfg['endpoint'].rstrip('/')}/models/{model}:generateContent"
        resp = http(url, json=body, timeout=TIMEOUT_S,
                    headers={"x-goog-api-key": self.key, "Content-Type": "application/json"})
        if resp.status_code == 429:
            msg = _error_text(resp)
            # the "per day" wording is in the error's details, not its message (F-28)
            if "perday" in resp.text.lower().replace(" ", "").replace("_", ""):
                raise retry.QuotaExceeded(f"Gemini daily quota: {msg}")
            raise retry.RateLimited(f"Gemini HTTP 429: {msg}", retry.server_wait(resp, msg))
        if resp.status_code in (400, 401, 403, 404):
            raise retry.PermanentError(f"Gemini HTTP {resp.status_code}: {_error_text(resp)}")
        if resp.status_code != 200:
            raise RuntimeError(f"Gemini HTTP {resp.status_code}: {_error_text(resp)}")
        try:
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, ValueError) as e:
            raise RuntimeError(f"Gemini reply was not the expected JSON ({e})") from e

    _last_call = 0.0

    def _pace(self) -> None:
        """Free tiers allow only a few requests a minute: keep a gap between calls."""
        gap = float(self.cfg["params"].get("min_interval_s", 0))
        wait = GeminiCritic._last_call + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        GeminiCritic._last_call = time.monotonic()

    def judge(self, items, image, refs, log) -> Verdict:
        body = self._body(items, image, refs)
        last: Exception | None = None
        for model in self.models():            # the next model when one is overloaded or out of quota
            if model in self.exhausted:        # its daily quota ran out earlier in this run
                continue
            self._pace()
            mlog = {**log, "model": model}

            def failed(attempt, err, wait, mlog=mlog):
                runlog.append(**mlog, status="retry" if wait else "error",
                              error=f"attempt {attempt}: {type(err).__name__}: {err}")
            t0 = time.perf_counter()
            try:
                reply = retry.with_retries(lambda m=model: self._call(m, body), on_failure=failed)
            except Exception as e:  # noqa: BLE001 - try the fallback model
                if isinstance(e, retry.QuotaExceeded):
                    self.exhausted.add(model)
                last = e
                continue
            runlog.append(**mlog, latency_s=time.perf_counter() - t0)
            return Verdict.from_reply(items, reply, model)
        raise last or RuntimeError("no critic model configured")


def get_critic(board: dict):
    cfg = critic_config(board)
    if cfg["mode"] != "real" or registry.missing_requirement("director"):
        return MockCritic(cfg), "Critic in mock mode: add GEMINI_API_KEY (python -m pipeline setup)."
    return GeminiCritic(cfg), None


# ---------- judging one picture (cached) ----------

def judge_image(board: dict, shot: dict, image: Path, critic, stage: str = "critic") -> Verdict:
    """Judge a picture for a shot. The verdict is stored next to the attempts, named by a hash of
    the image's content, the checklist, the references and the critic model."""
    items = checklist(board, shot)
    refs = [sb.ROOT / c["reference"] for c in kf.shot_characters(board, shot)]
    model = critic.cfg["model"] if critic.mode == "real" else "mock"
    inputs = {"image": image, "checklist": items, "references": refs, "model": model,
              "system": SYSTEM, "v": PROMPT_VERSION}
    out = cache.output_path(critic_dir() / "verdicts", f"{shot['id']}_verdict", inputs, "json")
    if out.is_file():
        runlog.append(module="scenes", stage=stage, shot_id=shot["id"], model=model, cache_hit=True,
                      output=out)
        return Verdict.from_dict(json.loads(out.read_text(encoding="utf-8")))
    log = {"module": "scenes", "stage": stage, "shot_id": shot["id"],
           "params": {"image": image.name, "checks": [i["id"] for i in items]}}
    v = critic.judge(items, image, refs, log)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"image": image.name, **v.to_dict()}, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    return v


# ---------- the loop ----------

@dataclass
class Attempt:
    n: int
    seed: int
    added: str                 # what the critic's feedback added to the prompt ("" for attempt 1)
    image: Path
    verdict: Verdict


def _revised_prompt(base: str, fixes: list[str]) -> str:
    if not fixes:
        return base
    return base + " Important corrections: " + " ".join(f.rstrip(". ") + "." for f in fixes)


def improve(board: dict, shot: dict, critic, max_attempts: int, force: bool = False) -> list[Attempt]:
    """Generate -> judge -> (redo with the critic's fixes) until a pass or the attempt limit."""
    choice = registry.get(board, "keyframes")
    base = kf.build_prompt(board, shot)
    side = kf.master_side(choice.config)
    attempts: list[Attempt] = []
    fixes: list[str] = []
    for n in range(1, max_attempts + 1):
        seed = shot["seed"] + (n - 1) * SEED_STEP
        prompt = _revised_prompt(base, fixes)
        m_inputs, refs, crops = kf.master_inputs(board, shot, choice, prompt, seed)
        baseline = cache.output_path(kf.masters_dir(), f"{shot['id']}_master", m_inputs, "png")
        path = baseline if (n == 1 and baseline.is_file() and not force) else \
            cache.output_path(critic_dir() / shot["id"], f"{shot['id']}_a{n}", m_inputs, "png")
        req = imagegen.ImageRequest(prompt, side, side, seed, label=f"{shot['id']} attempt {n}",
                                    references=refs, reference_crops=crops)
        log = {"module": "scenes", "stage": "critic_generate", "shot_id": shot["id"],
               "model": m_inputs["model"], "params": {"attempt": n, "size": [side, side]}, "seed": seed}
        cache.get_or_generate(path, lambda tmp, req=req, log=log: imagegen.run(choice.provider, req, tmp, log),
                              log=log, force=force and n > 1)
        v = judge_image(board, shot, path, critic)
        attempts.append(Attempt(n, seed, " ".join(fixes), path, v))
        if v.passed:
            break
        if v.fix and v.fix not in fixes:
            fixes.append(v.fix)
    return attempts


def best(attempts: list[Attempt]) -> Attempt:
    """The first passing attempt, else the one with the highest score (earliest on a tie)."""
    for a in attempts:
        if a.verdict.passed:
            return a
    return max(attempts, key=lambda a: (a.verdict.score, -a.n))


def contact_sheet(shot_id: str, attempts: list[Attempt], out: Path) -> Path:
    """Attempts side by side with PASS/FAIL and the failed checks, to see the effect at a glance."""
    tile, pad, band = 384, 8, 70
    sheet = Image.new("RGB", (len(attempts) * (tile + pad) + pad, tile + band + 2 * pad), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=15)
    for i, a in enumerate(attempts):
        im = Image.open(a.image).convert("RGB")
        im.thumbnail((tile, tile))
        x = pad + i * (tile + pad)
        sheet.paste(im, (x, pad))
        ok = a.verdict.passed
        d.text((x, tile + pad + 6), f"{shot_id} attempt {a.n}: {'PASS' if ok else 'FAIL'} "
               f"({a.verdict.score:.0%})", font=font, fill=(90, 220, 120) if ok else (240, 110, 90))
        if a.verdict.failed:
            d.text((x, tile + pad + 28), "failed: " + ", ".join(a.verdict.failed)[:52], font=font,
                   fill=(220, 220, 220))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


# ---------- the picture the film uses now ----------

def current_image(board: dict, shot: dict) -> Path | None:
    own = kf.user_image(shot)
    if own is not None:
        return own if own.is_file() else None
    choice = registry.choose(board, "keyframes")
    m_inputs, _, _ = kf.master_inputs(board, shot, choice, kf.build_prompt(board, shot))
    p = cache.output_path(kf.masters_dir(), f"{shot['id']}_master", m_inputs, "png")
    return p if p.is_file() else None


# ---------- command ----------

def _select(board: dict, args) -> list[dict]:
    wanted = None
    if getattr(args, "shot", None):
        wanted = [args.shot]
    elif getattr(args, "shots", None):
        wanted = [s.strip() for s in args.shots.split(",") if s.strip()]
    shots = [s for s in board["shots"] if kf.needs_keyframe(s)]
    if wanted:
        unknown = [w for w in wanted if w not in {s["id"] for s in shots}]
        if unknown:
            raise kf.KeyframeError(f"No picture shot called {', '.join(unknown)}.")
        shots = [s for s in shots if s["id"] in wanted]
    return shots


def _print_verdict(shot_id: str, label: str, v: Verdict) -> None:
    print(f"{shot_id:5} {label:22} {'PASS' if v.passed else 'FAIL'}  {v.score:4.0%}  "
          f"{', '.join(v.failed) or '-'}")
    for c in v.checks:
        if not c["pass"]:
            print(f"        {c['id']}{'' if c['blocking'] else ' (advisory)'}: {c['reason']}")


def cmd_critic(args) -> int:
    board = args.board
    critic, note = get_critic(board)
    if note:
        print(note)
    try:
        shots = _select(board, args)
    except kf.KeyframeError as e:
        print(e)
        return 1
    report: dict = {"critic": critic.cfg["model"] if critic.mode == "real" else "mock", "shots": {}}
    try:
        if args.judge_only:
            out = critic_dir() / "judge_report.json"
            for shot in shots:
                img = current_image(board, shot)
                if img is None:
                    print(f"{shot['id']:5} no picture yet")
                    continue
                try:
                    v = judge_image(board, shot, img, critic, stage="critic_judge")
                except retry.QuotaExceeded:
                    raise
                except Exception as e:  # noqa: BLE001 - every critic model failed; go on, it's logged
                    print(f"{shot['id']:5} critic unavailable: {type(e).__name__}: {str(e)[:120]}")
                    continue
                _print_verdict(shot["id"], img.name[:22], v)
                report["shots"][shot["id"]] = {"image": img.as_posix(), **v.to_dict()}
        else:
            out = critic_dir() / "loop_report.json"
            n = args.attempts or int(critic_config(board)["params"]["max_attempts"])
            for shot in shots:
                try:
                    attempts = improve(board, shot, critic, n, force=args.force)
                except retry.QuotaExceeded:
                    raise
                except Exception as e:  # noqa: BLE001 - a model failed after retries; go on, it's logged
                    print(f"{shot['id']:5} stopped: {type(e).__name__}: {str(e)[:120]}")
                    continue
                for a in attempts:
                    _print_verdict(shot["id"], f"attempt {a.n} (seed {a.seed})", a.verdict)
                b = best(attempts)
                sheet = contact_sheet(shot["id"], attempts, critic_dir() / f"{shot['id']}_sheet.png")
                print(f"      -> {'passed' if b.verdict.passed else 'NEEDS YOU'}: attempt {b.n}, "
                      f"{b.image.name}  (sheet: {sheet.relative_to(sb.ROOT).as_posix()})")
                report["shots"][shot["id"]] = {
                    "chosen": b.n, "passed": b.verdict.passed, "attempts": [
                        {"n": a.n, "seed": a.seed, "added": a.added, "image": a.image.as_posix(),
                         **a.verdict.to_dict()} for a in attempts]}
    except retry.QuotaExceeded as e:
        print(f"Stopped: {e}\nFinished work is cached; run the same command later.")
    finally:
        if report["shots"]:
            critic_dir().mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _print_summary(report, args.judge_only)
    return 0


def _print_summary(report: dict, judge_only: bool) -> None:
    shots = report["shots"]
    if not shots:
        return
    if judge_only:
        ok = sum(s["passed"] for s in shots.values())
        print(f"\n{ok}/{len(shots)} pictures pass every blocking check.")
        return
    first = sum(s["attempts"][0]["passed"] for s in shots.values())
    final = sum(s["passed"] for s in shots.values())
    tries = sum(len(s["attempts"]) for s in shots.values())
    print(f"\nPass on attempt 1 (no critic): {first}/{len(shots)}.  After the loop: {final}/{len(shots)}.  "
          f"Images made: {tries} (vs {len(shots)} without the critic).")
