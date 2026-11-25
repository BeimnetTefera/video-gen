"""Run the GPU notebooks on Kaggle from the studio: upload, run, wait, download, merge.

The user's own Kaggle account does the work (free GPU T4 x2). Nothing here
needs a GPU locally. It drives the official `kaggle` command line tool:

    1. dataset  <user>/twenty-birr-inputs   storyboard.json + WAN keyframes (flat)
    2. kernel   <user>/twenty-birr-wan-shots   notebooks/wan_shots.ipynb
                <user>/twenty-birr-music       notebooks/ace_step_music.ipynb
    3. poll `kaggle kernels status` until complete or error
    4. `kaggle kernels output` (only .mp4 / .flac / runs.jsonl) then merge-kaggle

Each step can also be done alone (send, check, fetch), so the Studio never
blocks while a notebook runs for an hour. Credentials: KAGGLE_USERNAME +
KAGGLE_KEY (kaggle.json), or KAGGLE_API_TOKEN, from the user's .env.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from pipeline import ROOT
from pipeline.core import config, merge, paths, runlog

DATASET_SLUG = "twenty-birr-inputs"
JOBS = {
    "wan": {"slug": "twenty-birr-wan-shots", "title": "twenty birr wan shots",
            "notebook": ROOT / "notebooks" / "wan_shots.ipynb", "stage": "motion"},
    "music": {"slug": "twenty-birr-music", "title": "twenty birr music",
              "notebook": ROOT / "notebooks" / "ace_step_music.ipynb", "stage": "music"},
}
ACCELERATOR = "NvidiaTeslaT4"          # GPU T4 x2, Kaggle's default free GPU
OUTPUT_PATTERN = r".*\.(mp4|flac|wav)$|runs\.jsonl$"
TERMINAL = {"complete", "error", "cancelacknowledged", "cancelrequested"}
CLI_TIMEOUT_S = 900

run_cli = subprocess.run   # indirection so tests can fake the CLI


class KaggleError(Exception):
    pass


# ---------- credentials and CLI ----------

def credentials() -> dict[str, str]:
    env = {}
    for name in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        v = config.get_key(name)
        if v:
            env[name] = v
    if not (env.get("KAGGLE_API_TOKEN") or (env.get("KAGGLE_USERNAME") and env.get("KAGGLE_KEY"))):
        raise KaggleError("No Kaggle key. In the Studio: Setup > GPU (Kaggle), or python -m pipeline setup. "
                          "Get it at https://www.kaggle.com/settings (API > Create New Token). "
                          "GPU notebooks also need a phone-verified Kaggle account.")
    return env


def username() -> str:
    u = config.get_key("KAGGLE_USERNAME")
    if not u:
        raise KaggleError("KAGGLE_USERNAME is needed to name your dataset and notebooks. "
                          "It's the 'username' in kaggle.json (Setup > GPU).")
    return u


def _exe() -> list[str]:
    found = shutil.which("kaggle") or shutil.which("kaggle", path=str(Path(sys.executable).parent))
    if not found:
        raise KaggleError("The kaggle tool isn't installed. Run: pip install -r requirements.txt")
    return [found]


def cli(*args: str, timeout: int = CLI_TIMEOUT_S) -> str:
    env = {**os.environ, **credentials(), "PYTHONIOENCODING": "utf-8"}
    proc = run_cli([*_exe(), *args], capture_output=True, text=True, env=env, timeout=timeout,
                   stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    for v in credentials().values():           # never echo a key back
        out = out.replace(v, "***")
    if proc.returncode != 0:
        raise KaggleError(f"kaggle {' '.join(args[:2])} failed: {out[-400:]}")
    return out


# ---------- 1. inputs dataset ----------

def build_inputs(board: dict, storyboard_path: Path, folder: Path) -> list[str]:
    """Flat folder: storyboard.json, keyframes_manifest.json and the keyframes the notebooks need."""
    from pipeline.scenes import keyframes, motion
    manifest = keyframes.write_manifest(board)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(storyboard_path, folder / "storyboard.json")
    shutil.copy2(paths.KEYFRAMES / keyframes.MANIFEST, folder / "keyframes_manifest.json")
    wanted = {s["id"] for s in motion.wan_shots(board)}
    names = [f for sid, e in manifest["shots"].items() if sid in wanted for f in e["files"].values() if f]
    for n in names:
        shutil.copy2(paths.KEYFRAMES / n, folder / n)
    return names


def upload_inputs(board: dict, storyboard_path: Path) -> str:
    user = username()
    ds = f"{user}/{DATASET_SLUG}"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        build_inputs(board, storyboard_path, folder)
        (folder / "dataset-metadata.json").write_text(json.dumps({
            "title": "Twenty Birr film inputs", "id": ds, "licenses": [{"name": "CC0-1.0"}]}), encoding="utf-8")
        try:
            cli("datasets", "status", ds, timeout=120)
            exists = True
        except KaggleError:
            exists = False
        if exists:
            cli("datasets", "version", "-p", str(folder), "-m", f"inputs {time.strftime('%Y-%m-%d %H:%M')}",
                "-r", "skip")
        else:
            cli("datasets", "create", "-p", str(folder), "-r", "skip")
    _wait_dataset_ready(ds)
    return ds


def _wait_dataset_ready(ds: str, timeout_s: int = 600, every_s: int = 10) -> None:
    end = time.time() + timeout_s
    while time.time() < end:
        out = cli("datasets", "status", ds, timeout=120).lower()
        if "ready" in out:
            return
        if "error" in out or "failed" in out:
            raise KaggleError(f"Kaggle couldn't process the dataset: {out[-200:]}")
        time.sleep(every_s)
    raise KaggleError("The dataset is still processing on Kaggle; try again in a minute.")


# ---------- 2. kernel ----------

def kernel_id(job: str) -> str:
    return f"{username()}/{JOBS[job]['slug']}"


def push(job: str, board: dict, storyboard_path: Path) -> str:
    """Upload inputs, push the notebook and start it. Returns the kernel id."""
    if job not in JOBS:
        raise KaggleError(f"Unknown job {job!r}: use one of {', '.join(JOBS)}")
    spec = JOBS[job]
    ds = upload_inputs(board, storyboard_path)
    kid = kernel_id(job)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copy2(spec["notebook"], folder / spec["notebook"].name)
        (folder / "kernel-metadata.json").write_text(json.dumps({
            "id": kid, "title": spec["title"], "code_file": spec["notebook"].name, "language": "python",
            "kernel_type": "notebook", "is_private": "true", "enable_gpu": "true", "enable_internet": "true",
            "machine_shape": ACCELERATOR, "dataset_sources": [ds], "competition_sources": [],
            "kernel_sources": [], "model_sources": []}, indent=1), encoding="utf-8")
        cli("kernels", "push", "-p", str(folder), "--accelerator", ACCELERATOR)
    runlog.append(module="core", stage=f"kaggle:{job}", model="kaggle", status="ok",
                  params={"kernel": kid, "dataset": ds, "accelerator": ACCELERATOR, "action": "push"})
    return kid


def status(job: str) -> str:
    out = cli("kernels", "status", kernel_id(job), timeout=120)
    m = re.search(r'status\s+"?([A-Za-z_]+)"?', out)
    if not m:
        raise KaggleError(f"Couldn't read the notebook status: {out[-200:]}")
    return m.group(1).lower().replace("kernelworkerstatus.", "")


# ---------- 3. results ----------

def fetch(job: str) -> dict:
    """Download the finished notebook's clips/tracks and log, and merge them into the project."""
    with tempfile.TemporaryDirectory() as tmp:
        cli("kernels", "output", kernel_id(job), "-p", tmp, "-o", "--file-pattern", OUTPUT_PATTERN,
            timeout=1800)
        result = merge.merge(Path(tmp))
    runlog.append(module="core", stage=f"kaggle:{job}", model="kaggle", status="ok",
                  params={"kernel": kernel_id(job), "action": "fetch", "copied": len(result["copied"]),
                          "log_lines": result["log_lines"]})
    return result


@dataclass
class Check:
    job: str
    status: str
    done: bool
    merged: dict | None


def check(job: str, fetch_when_done: bool = True) -> Check:
    st = status(job)
    done = st in TERMINAL
    merged = fetch(job) if done and st == "complete" and fetch_when_done else None
    return Check(job, st, done, merged)


def run(job: str, board: dict, storyboard_path: Path, poll_s: int = 60, timeout_h: float = 12.0,
        say=print) -> Check:
    """push, then poll until the notebook ends, then fetch and merge."""
    kid = push(job, board, storyboard_path)
    say(f"Started {kid} on Kaggle ({ACCELERATOR}). Waiting; this can take an hour or more.")
    end = time.time() + timeout_h * 3600
    last = None
    while time.time() < end:
        c = check(job)
        if c.status != last:
            say(f"  status: {c.status}")
            last = c.status
        if c.done:
            return c
        time.sleep(poll_s)
    raise KaggleError(f"Still running after {timeout_h} h. Check later: python -m pipeline kaggle check {job}")


# ---------- command ----------

def cmd_kaggle(args) -> int:
    board, sbp = args.board, Path(args.storyboard)
    try:
        if args.action == "send":
            kid = push(args.job, board, sbp)
            print(f"Started https://www.kaggle.com/code/{kid} (GPU T4 x2).\n"
                  f"Check it with: python -m pipeline kaggle check {args.job}")
        elif args.action == "check":
            c = check(args.job)
            print(f"{kernel_id(args.job)}: {c.status}")
            if c.merged is not None:
                print(f"  merged {len(c.merged['copied'])} file(s), {c.merged['log_lines']} log line(s)")
                print("  next: python -m pipeline shots  (or choose a track on the Music page)")
            elif c.status == "error":
                print(f"  the notebook failed; open https://www.kaggle.com/code/{kernel_id(args.job)} to see why")
        elif args.action == "fetch":
            r = fetch(args.job)
            print(f"merged {len(r['copied'])} file(s), {r['log_lines']} log line(s)")
        else:   # run
            c = run(args.job, board, sbp)
            print(f"finished: {c.status}" + (f", merged {len(c.merged['copied'])} file(s)" if c.merged else ""))
    except KaggleError as e:
        print(e)
        return 1
    return 0
