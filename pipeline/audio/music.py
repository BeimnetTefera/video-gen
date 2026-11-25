"""Music: a library of score tracks from several sources, and the author's choice.

Sources (every track lands in outputs/music/, described in outputs/music/library.json):
- kaggle  ACE-Step 1.5 on a free Kaggle GPU (notebooks/ace_step_music.ipynb); files named
          music_<hash>_c<n>_s<seed>.flac by the same input hash as below, brought in by merge-kaggle.
- hf      ACE-Step 1.5 on the official Hugging Face Space (shared ZeroGPU): type a prompt,
          get a track in seconds; small free daily allowance (needs HF_TOKEN for more).
- import  a track the author is licensed to use (e.g. YouTube Audio Library, Pixabay Music,
          Free Music Archive), with title, artist, link and licence. Credited in the end card.
- mock    quiet chord beds, so everything works with no GPU at all.

The author chooses one track, optionally the point it starts from (cut), with a reason:
the choice goes into storyboard.json (providers.music.params) and EXPERIMENTS.md, and
the end-card credits follow from it (pipeline/mixer/credits.py).

Mandatory rule: the score is silent under every narration line (voice_windows below).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from pipeline import ROOT
from pipeline.core import cache, config, paths, retry, runlog, tools
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb

SEED_BASE = 7000
MANIFEST = "manifest.json"
LIBRARY = "library.json"
AUDIO_EXT = {".flac", ".wav", ".mp3", ".m4a", ".ogg", ".opus", ".aac"}

LICENSES = {
    "youtube-audio-library": "YouTube Audio Library (free to use in videos)",
    "cc-by": "Creative Commons Attribution (CC BY)",
    "cc-by-sa": "Creative Commons Attribution-ShareAlike (CC BY-SA)",
    "cc0": "CC0 / public domain",
    "pixabay": "Pixabay Content License",
    "own": "I made it / I own the rights",
    "other": "Other licence (described in the note)",
}


class MusicError(Exception):
    pass


# ---------- the generated-score inputs (the Kaggle notebook has an exact copy of these) ----------

def music_inputs(board: dict) -> dict:
    """Everything that shapes the generated score. Changing any of it means new candidates."""
    p = board["providers"]["music"]
    total = board["shots"][-1]["start_s"] + board["shots"][-1]["duration_s"]
    return {
        "model": p["model"],
        "caption": p["params"]["caption"],
        "instrumental": True,
        "bpm": int(p["params"]["bpm"]),
        "duration_s": float(p["params"].get("duration_s") or total),
        "candidates": int(p["params"].get("candidates", 3)),
        "cues": [[c["start_s"], c["end_s"], c["level"]] for c in board["music_cues"]],
    }


def music_hash(board: dict) -> str:
    return cache.input_hash(music_inputs(board))


def seeds(board: dict) -> list[int]:
    return [SEED_BASE + i + 1 for i in range(music_inputs(board)["candidates"])]


# ---------- the rule: no music under the narration ----------
# Mandatory (the author's rule, 2026-11-25): while any narration line plays, the
# score is silent. It fades out just before the line and back in just after it.
# Not a setting: every mix (radio cut now, the final film in step 10) applies it.

VOICE_PAD_S = 0.15    # silence starts this long before the line and ends this long after it
VOICE_FADE_S = 0.4    # length of the fade down and back up around each line


def voice_windows(lines: list[dict], pad: float = VOICE_PAD_S) -> list[tuple[float, float]]:
    """Time ranges where the music must be silent, from the narration manifest. Overlaps merged."""
    spans = sorted((max(0.0, l["start_s"] - pad), l["start_s"] + l["duration_s"] + pad)
                   for l in lines if l.get("duration_s"))
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 2 * VOICE_FADE_S:   # too close to come back up: stay down
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(round(a, 3), round(b, 3)) for a, b in merged]


def voice_gate_expr(windows: list[tuple[float, float]], fade: float = VOICE_FADE_S) -> str:
    """FFmpeg expression in t: 0 inside every window, 1 away from them, linear fades between."""
    if not windows:
        return "1"
    gates = [f"(1-clip(min((t-{a - fade:.3f})/{fade},({b + fade:.3f}-t)/{fade}),0,1))" for a, b in windows]
    return "*".join(gates)


def gate_value(t: float, windows: list[tuple[float, float]], fade: float = VOICE_FADE_S) -> float:
    """The same gate in Python, for tests and the timeline view."""
    g = 1.0
    for a, b in windows:
        g *= 1 - min(1.0, max(0.0, min((t - (a - fade)) / fade, ((b + fade) - t) / fade)))
    return g


# ---------- the library ----------

@dataclass
class Track:
    id: str
    file: str                       # file name in outputs/music/
    source: str                     # kaggle | hf | import | mock
    label: str
    ai: bool                        # AI-generated (affects the end-card disclosure)
    prompt: str | None = None
    seed: int | None = None
    model: str | None = None
    duration_s: float | None = None
    credit: dict | None = None      # {title, artist, url, license, note} for imported tracks
    created: str | None = None
    path: Path | None = field(default=None, repr=False, compare=False)

    def public(self) -> dict:
        d = asdict(self)
        d.pop("path")
        return d


def _duration(path: Path) -> float | None:
    ffprobe = tools.which("ffprobe")
    if not ffprobe:
        return None
    out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1",
                          str(path)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    try:
        return round(float(out.stdout.strip()), 2)
    except ValueError:
        return None


def _load_entries(out_dir: Path) -> list[dict]:
    f = out_dir / LIBRARY
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []


def _save_entries(out_dir: Path, entries: list[dict]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / LIBRARY).write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def library(board: dict, out_dir: Path | None = None) -> list[Track]:
    """Every usable track: generated candidates for the current inputs, plus hf/import entries."""
    out_dir = Path(out_dir or paths.MUSIC)
    h, model = music_hash(board), board["providers"]["music"]["model"]
    caption = board["providers"]["music"]["params"]["caption"]
    tracks: list[Track] = []
    for i, seed in enumerate(seeds(board), 1):
        real = next((out_dir / f"music_{h}_c{i}_s{seed}{e}" for e in (".flac", ".wav", ".mp3")
                     if (out_dir / f"music_{h}_c{i}_s{seed}{e}").is_file()), None)
        mock = out_dir / f"mock_music_{h}_c{i}_s{seed}.wav"
        if real:
            tracks.append(Track(f"kaggle-c{i}", real.name, "kaggle", f"Kaggle candidate {i}", True, caption, seed, model,
                                _duration(real), path=real))
        elif mock.is_file():
            tracks.append(Track(f"mock-c{i}", mock.name, "mock", f"Placeholder bed {i}", True, None, seed, "mock",
                                _duration(mock), path=mock))
    for e in _load_entries(out_dir):
        p = out_dir / e["file"]
        if p.is_file():
            tracks.append(Track(**{k: v for k, v in e.items() if k != "path"}, path=p))
    return tracks


def find(board: dict, track_id: str, out_dir: Path | None = None) -> Track:
    t = next((t for t in library(board, out_dir) if t.id == track_id), None)
    if not t:
        raise MusicError(f"No track called {track_id}. Make or import one first.")
    return t


def _legacy_id(chosen) -> str | None:
    """Older storyboards stored the candidate number (2); map it to a track id."""
    if chosen is None or chosen == "":
        return None
    return f"c{chosen}" if isinstance(chosen, int) else str(chosen)


def chosen(board: dict, out_dir: Path | None = None) -> Track | None:
    cid = _legacy_id(board["providers"]["music"]["params"].get("chosen"))
    if not cid:
        return None
    lib = library(board, out_dir)
    t = next((t for t in lib if t.id == cid), None)
    if not t and cid.startswith("c"):                 # legacy number: kaggle beats mock
        t = next((t for t in lib if t.id in (f"kaggle-{cid}", f"mock-{cid}")), None)
    return t


def trim_start(board: dict) -> float:
    return float(board["providers"]["music"]["params"].get("start_at_s") or 0.0)


def write_manifest(board: dict, out_dir: Path | None = None) -> dict:
    out_dir = Path(out_dir or paths.MUSIC)
    out_dir.mkdir(parents=True, exist_ok=True)
    pick = chosen(board, out_dir)
    data = {"hash": music_hash(board), "inputs": music_inputs(board), "chosen": pick.id if pick else None,
            "start_at_s": trim_start(board), "tracks": [t.public() for t in library(board, out_dir)]}
    (out_dir / MANIFEST).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


# ---------- source: mock ----------

NOTES = [(220.0, 277.18, 329.63), (196.0, 246.94, 293.66), (174.61, 220.0, 261.63)]   # A, G, F major


def make_mock(board: dict, out_dir: Path | None = None) -> list[Track]:
    """Quiet chord beds, one per candidate, the film's length. Instant and free."""
    out_dir = Path(out_dir or paths.MUSIC)
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = tools.which("ffmpeg")
    if not ffmpeg:
        raise MusicError("FFmpeg is needed for mock music. Install it: winget install Gyan.FFmpeg")
    inp, h = music_inputs(board), music_hash(board)
    for i, seed in enumerate(seeds(board), 1):
        out = out_dir / f"mock_music_{h}_c{i}_s{seed}.wav"
        a, b, c = NOTES[(i - 1) % len(NOTES)]
        expr = f"0.25*sin(2*PI*{a}*t)+0.15*sin(2*PI*{b}*t)+0.15*sin(2*PI*{c}*t)"

        def gen(tmp, expr=expr):
            subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"aevalsrc='{expr}':s=48000:d={inp['duration_s']}", "-ac", "2", "-c:a", "pcm_s16le",
                            str(tmp)], check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        cache.get_or_generate(out, gen, log={"module": "audio", "stage": "music", "shot_id": f"c{i}",
                                              "model": "mock", "seed": seed, "params": {"bpm": inp["bpm"]}})
    return library(board, out_dir)


# ---------- source: Hugging Face Space (ACE-Step 1.5 on shared ZeroGPU) ----------

HF_SPACE = "ACE-Step/Ace-Step-v1.5"
HF_MODEL = "acestep-v15-turbo"
HF_MAX_S = 240


def _hf_args(prompt: str, bpm: int, duration_s: float, seed: int) -> list:
    """Positional inputs of the Space's /generation_wrapper endpoint (checked 2026-11-25)."""
    return [HF_MODEL, "custom", "", "unknown",
            prompt, "[Instrumental]", bpm, "", "", "unknown",          # caption, lyrics, bpm, key, time sig, vocal lang
            8, 7.0, False, str(seed),                                  # steps, guidance, random seed off, seed
            None, duration_s, 1, None, "",                             # ref audio, duration, batch 1, src audio, codes
            0.0, -1, "Fill the audio semantic mask based on the given conditions:", 1.0, "text2music",
            False, 0.0, 1.0, 3.0, "ode", "", "mp3",                    # ... output format
            0.85, False, 2.0, 0, 0.9, "NO USER INPUT",                 # LM temperature, thinking off, ...
            True, True, True, False, True, False, False, 0.5, 8, "keyboard", [], False]


def _hf_client(token: str | None):
    from gradio_client import Client
    return Client(HF_SPACE, hf_token=token, verbose=False)


def generate_hf(board: dict, prompt: str, duration_s: float, seed: int, out_dir: Path | None = None) -> Track:
    """One track from the ACE-Step Space. Cached by prompt, duration, seed and model."""
    out_dir = Path(out_dir or paths.MUSIC)
    prompt = prompt.strip()
    if not prompt:
        raise MusicError("Describe the music first.")
    duration_s = max(10.0, min(float(duration_s), HF_MAX_S))
    bpm = int(board["providers"]["music"]["params"]["bpm"])
    inputs = {"space": HF_SPACE, "model": HF_MODEL, "prompt": prompt, "bpm": bpm, "duration_s": duration_s, "seed": seed}
    out = cache.output_path(out_dir, "hf", inputs, "mp3")
    token = config.get_key("HF_TOKEN")
    log = {"module": "audio", "stage": "music_hf", "shot_id": f"s{seed}", "model": f"{HF_SPACE}:{HF_MODEL}",
           "seed": seed, "params": {k: v for k, v in inputs.items() if k != "prompt"}}

    def gen(tmp: Path):
        try:
            res = _hf_client(token).submit(*_hf_args(prompt, bpm, duration_s, seed),
                                           api_name="/generation_wrapper").result(timeout=600)
        except Exception as e:  # noqa: BLE001 - gradio_client raises many kinds
            msg = str(e)
            if "quota" in msg.lower():
                raise retry.QuotaExceeded(f"Hugging Face ZeroGPU quota: {msg}") from None
            raise RuntimeError(f"Hugging Face Space: {msg}") from None
        audio = next((r for r in res[:8] if r), None)
        path = audio if isinstance(audio, str) else (audio or {}).get("path") if isinstance(audio, dict) else None
        if not path or not Path(path).is_file():
            status = str(res[10]) if len(res) > 10 else "no audio returned"
            raise RuntimeError(f"Hugging Face Space returned no audio: {status[:300]}")
        shutil.copy(path, tmp)
        return {}

    cache.get_or_generate(out, gen, log=log)
    entry = Track(f"hf-{out.stem.split('_')[-1][:8]}", out.name, "hf", f"Hugging Face: {prompt[:40]}", True,
                  prompt, seed, f"{HF_SPACE}:{HF_MODEL}", _duration(out),
                  created=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    _upsert(out_dir, entry)
    return find(board, entry.id, out_dir)


# ---------- source: import a licensed track ----------

def import_track(board: dict, src: Path, title: str, artist: str, url: str, license_id: str,
                 note: str = "", out_dir: Path | None = None) -> Track:
    """Copy an audio file the author may use, with the credit the end card needs."""
    out_dir = Path(out_dir or paths.MUSIC)
    src = Path(src)
    if src.suffix.lower() not in AUDIO_EXT:
        raise MusicError(f"Not an audio file ({src.suffix}). Use one of: {', '.join(sorted(AUDIO_EXT))}")
    if license_id not in LICENSES:
        raise MusicError("Choose the track's licence.")
    if not title.strip() or not artist.strip():
        raise MusicError("Title and artist are needed for the credit.")
    if license_id == "other" and not note.strip():
        raise MusicError("Describe the licence in the note.")
    digest = cache.file_hash(src)[:12]
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"import_{digest}{src.suffix.lower()}"
    if not dest.is_file():
        shutil.copy2(src, dest)
    credit = {"title": title.strip(), "artist": artist.strip(), "url": url.strip(),
              "license": license_id, "license_name": LICENSES[license_id], "note": note.strip()}
    entry = Track(f"import-{digest[:8]}", dest.name, "import", f"{title.strip()} by {artist.strip()}", False,
                  duration_s=_duration(dest), credit=credit,
                  created=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    _upsert(out_dir, entry)
    runlog.append(module="audio", stage="music_import", shot_id=entry.id, model="import", output=dest,
                  params={"license": license_id, "title": credit["title"], "artist": credit["artist"]})
    return find(board, entry.id, out_dir)


def _upsert(out_dir: Path, track: Track) -> None:
    entries = [e for e in _load_entries(out_dir) if e["id"] != track.id]
    entries.append(track.public())
    _save_entries(out_dir, entries)


# ---------- choosing (with a cut) ----------

def choose(board: dict, track_id: str | int, reason: str, start_at_s: float = 0.0,
           out_dir: Path | None = None, experiments: Path | None = None) -> Track:
    """Record the pick (and where the track starts) in the storyboard, in memory, and log an experiment."""
    tid = _legacy_id(track_id)
    lib = library(board, out_dir)
    pick = next((t for t in lib if t.id == tid), None) or (
        next((t for t in lib if t.id in (f"kaggle-{tid}", f"mock-{tid}")), None) if tid and tid.startswith("c") else None)
    if not pick:
        have = ", ".join(t.id for t in lib) or "none yet"
        raise MusicError(f"Track {track_id} doesn't exist. Available: {have}")
    if not reason.strip():
        raise MusicError("Say why you chose it (--reason \"...\"). It goes into EXPERIMENTS.md.")
    start_at_s = max(0.0, float(start_at_s or 0))
    if pick.duration_s and start_at_s >= pick.duration_s - 1:
        raise MusicError(f"Start at {start_at_s:g} s is past the end of the track ({pick.duration_s:g} s).")
    params = board["providers"]["music"]["params"]
    params.update(chosen=pick.id, chosen_reason=reason.strip(), start_at_s=start_at_s,
                  chosen_ai=pick.ai, credit=pick.credit)
    _log_experiment(board, lib, pick, reason.strip(), start_at_s, Path(experiments or ROOT / "EXPERIMENTS.md"))
    runlog.append(module="audio", stage="music_choose", shot_id=pick.id, model=pick.model or pick.source,
                  seed=pick.seed, output=pick.path,
                  params={"reason": reason.strip(), "source": pick.source, "start_at_s": start_at_s})
    return pick


def _log_experiment(board: dict, lib: list[Track], pick: Track, reason: str, start: float, path: Path) -> None:
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    nxt = max((int(x) for x in re.findall(r"^## E-(\d+)", text, re.M)), default=0) + 1
    listing = "; ".join(f"{t.id} ({t.source}{', seed ' + str(t.seed) if t.seed else ''}, {t.duration_s or '?'} s)"
                        for t in lib)
    how = (f"generated from \"{pick.prompt}\"" if pick.prompt else
           f"\"{pick.credit['title']}\" by {pick.credit['artist']} ({pick.credit['license_name']})" if pick.credit else pick.label)
    entry = (f"\n## E-{nxt:02d} Score choice: {pick.id}\n\n"
             f"- **Hypothesis:** one of the {len(lib)} tracks in the library fits the brief and sits well in the gaps "
             f"between narration lines (music is silent under the voice).\n"
             f"- **Change:** the track itself (and where it starts).\n"
             f"- **Result:** compared {listing}.\n"
             f"- **Decision:** {pick.id}, {how}, starting at {start:g} s; chosen {date.today().isoformat()}. "
             f"Reason: {reason}\n")
    path.write_text(text.rstrip("\n") + "\n" + entry, encoding="utf-8")


# ---------- command ----------

def cmd_music(args) -> int:
    board, path = args.board, Path(args.storyboard)
    try:
        if args.choose is not None:
            pick = choose(board, args.choose, args.reason or "", getattr(args, "start", 0) or 0)
            sb.save(board, path)
            write_manifest(board)
            print(f"Chosen: {pick.id} ({pick.file}), starting at {trim_start(board):g} s. "
                  f"Recorded in storyboard.json and EXPERIMENTS.md.")
            return 0
        choice = registry.choose(board, "music")
        if choice.mode == "mock" or args.mock:
            if choice.reason:
                print(choice.reason)
            make_mock(board)
        elif not any(t.source == "kaggle" for t in library(board)):
            print(f"Real music: generate in the Studio (Music page), or on Kaggle:\n"
                  f"  1. Open notebooks/ace_step_music.ipynb on kaggle.com (GPU T4, internet on).\n"
                  f"  2. Add storyboard.json as a dataset and run all cells (input hash {music_hash(board)}).\n"
                  f"  3. Download its output and run: python -m pipeline merge-kaggle <downloaded zip>\n"
                  f"Or run `python -m pipeline music --mock` for placeholder beds now.")
    except MusicError as e:
        print(e)
        return 1
    m = write_manifest(board)
    for t in m["tracks"]:
        mark = " (chosen)" if t["id"] == m["chosen"] else ""
        print(f"  {t['id']:16} {t['source']:7} {t['duration_s'] or '-':>6}s  {t['label']}{mark}")
    if not m["chosen"]:
        print('Listen, then: python -m pipeline music --choose <id> --reason "why" [--start SECONDS]')
    return 0
