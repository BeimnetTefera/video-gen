"""Candidate images for the problem shots + male Amharic voice try-outs (run from the repo root)."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from pipeline.core import imagegen, providers as registry, runlog, storyboard as sb, retry  # noqa: E402
from pipeline.audio import tts  # noqa: E402

b = sb.load()
styles = b["style_blocks"]
chars = {c["id"]: c for c in b["characters"]}
IDENTITY = ("The reference images show only who the people are and what they wear: do not copy their pose, "
            "background, lighting or framing; place them naturally in this scene.")
SHOTS = {
    "S01b": ("present", [], "Top-down close-up of an open palm holding one banknote folded in half, the thumb covering "
             "almost all of it so no printing, portrait or numbers are visible; a light-blue shirt cuff and a dark-grey "
             "jacket sleeve at the edge of the frame; warm late-afternoon light"),
    "S04a": ("present", ["R3"], "Golden hour at a roadside minibus stop in Addis Ababa. A calm young mother sits on a low "
             "concrete step with her three children: a sleeping baby on her lap, the eldest girl leaning on her shoulder, "
             "a small boy beside her. Medium shot at eye level, street and minibuses softly blurred behind"),
    "S04b": ("memory", ["R4"], "Three children sit close together on the wooden doorstep of a modest home: an older girl "
             "about six in a rust-orange dress holding a toddler in a mustard top on her lap, a boy about four in a rust "
             "sweater leaning on her shoulder. Medium shot at eye level. No adults in the frame"),
    "S09": ("memory", ["R2"], "Morning window light in a modest room with chika walls. A young man sits up on a thin "
            "frash, a mattress laid directly on the floor, and begins to fold the bedding. No bed frame. Medium shot, low "
            "angle"),
    "S10b": ("memory", ["R2"], "A young man stands still in a modest room in morning window light, holding a neatly "
             "folded frash in his arms and looking down at the bare floor, quiet and moved. Medium close-up"),
    "S11": ("present", ["R1"], "Close-up of the man's face at dusk at a roadside minibus stop, thoughtful, eyes lowered, "
            "a blurred blue-and-white minibus and street lights behind him"),
    "S12a": ("present", ["R1", "R3"], "Dusk at a roadside minibus stop. The man crouches beside a low concrete step at the "
             "eye level of the seated mother, gently holding out a folded banknote to her; her children beside her. Side "
             "angle, medium two-shot, street softly blurred"),
    "S12c": ("present", ["R3"], "Medium close-up of the mother seated on a low concrete step at dusk, white netela over "
             "her hair, holding a folded banknote, looking up at someone off-frame with a small calm nod. Street lights "
             "softly blurred behind"),
    "S13b": ("present", [], "Ground-level camera low on an asphalt road at dusk: a man's black leather shoes and the "
             "hems of dark-grey trousers walking away along the road, the road stretching ahead in soft focus. Only the "
             "shoes and trouser hems are visible"),
}
SEEDS = [7101, 7202]

choice = registry.get(b, "keyframes")
out_dir = Path("outputs/candidates")
out_dir.mkdir(parents=True, exist_ok=True)
made = []
for sid, (tl, refs, text) in SHOTS.items():
    style = styles["present" if tl == "present" else "flashback"]
    blocks = [f"{chars[r]['label']} ({chars[r]['description']}), as in reference image {i + 1}" for i, r in enumerate(refs)]
    prompt = " ".join([text + ".", ("Characters: " + "; ".join(blocks) + ". " + IDENTITY) if refs else "",
                       style + ".", styles["global_constraints"] + ", no readable text on any banknote."]).replace("  ", " ")
    for n, seed in enumerate(SEEDS, 1):
        out = out_dir / f"{sid}_v{n}.png"
        if out.is_file():
            made.append(str(out)); continue
        req = imagegen.ImageRequest(prompt, 1024, 1024, seed, label=f"{sid} candidate {n}",
                                    references=[Path(chars[r]["reference"]) for r in refs],
                                    reference_crops=[chars[r].get("reference_crop") for r in refs])
        log = {"module": "scenes", "stage": "keyframe_candidate", "shot_id": sid, "model": choice.config["model"],
               "params": {"size": [1024, 1024], "references": refs, "candidate": n}, "seed": seed}
        t0 = time.perf_counter()
        try:
            imagegen.run(choice.provider, req, out, log)
            runlog.append(**log, latency_s=time.perf_counter() - t0, output=out)
            made.append(str(out)); print("image", out, flush=True)
        except retry.QuotaExceeded as e:
            print("QUOTA", e, flush=True); break
        except Exception as e:  # noqa: BLE001
            runlog.append(**log, status="error", error=str(e)); print("ERR", sid, e, flush=True)
    (out_dir / f"{sid}_prompt.txt").write_text(prompt, encoding="utf-8")

# Male Amharic voices on two lines
VOICES = ["am-yohanes-calm", "am-dawit", "am-amanuel", "am-nahom"]
LINES = ["S01a", "S08"]
vdir = Path("outputs/narration/auditions")
vdir.mkdir(parents=True, exist_ok=True)
import copy  # noqa: E402
for v in VOICES:
    for sid in LINES:
        out = vdir / f"{sid}_{v}_1.00_offline.wav"
        if out.is_file():
            continue
        text = next(s for s in b["shots"] if s["id"] == sid)["narration"]["translations"]["am"]
        cfg = copy.deepcopy(b["providers"]["narration"])
        cfg["params"].setdefault("addis", {}).setdefault("voices", {})["am"] = v
        try:
            tts.AddisTTS(cfg, "am").synthesize(text, out)
            runlog.append(module="audio", stage="voice_audition", shot_id=sid, model=f"addis:{v}", output=out)
            print("voice", out, flush=True)
        except Exception as e:  # noqa: BLE001
            print("ERR voice", v, sid, e, flush=True)
print("DONE", len(made), "images")
