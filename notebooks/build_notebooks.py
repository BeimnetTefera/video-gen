"""Generate the Kaggle notebooks from the pipeline's own source.

    python notebooks/build_notebooks.py

The notebooks must name their outputs with EXACTLY the same input hash as the
local pipeline, or merge-kaggle can't match them. So instead of hand-copying the
hash code into the notebook, this script copies the real functions in with
inspect.getsource. tests/test_music.py fails if the committed notebook is stale.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.audio import music  # noqa: E402
from pipeline.core import cache  # noqa: E402

ACE_REPO = "https://github.com/ace-step/ACE-Step-1.5"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str, tags: list[str] | None = None) -> dict:
    return {"cell_type": "code", "metadata": {"tags": tags or []}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def hash_cell() -> str:
    parts = [
        "# Copied from the pipeline by notebooks/build_notebooks.py. Do not edit here.",
        "import hashlib, json",
        "from pathlib import Path",
        f"HASH_LEN = {cache.HASH_LEN}",
        f"SEED_BASE = {music.SEED_BASE}",
        inspect.getsource(cache.file_hash),
        inspect.getsource(cache._normalize),
        inspect.getsource(cache.input_hash),
        inspect.getsource(music.music_inputs),
        inspect.getsource(music.music_hash),
        inspect.getsource(music.seeds),
    ]
    return "\n".join(p.rstrip() + "\n" for p in parts).replace("cache.input_hash", "input_hash")


def music_notebook() -> dict:
    cells = [
        md("""
# The 20 Birr: score candidates with ACE-Step 1.5

Runs on a free Kaggle GPU and writes three instrumental candidates named by the same
input hash as the local pipeline, plus a `runs.jsonl` log.

**How to run**
1. *Settings*: Accelerator **GPU T4**, Internet **on** (phone-verified account needed for GPU).
2. *Add data*: upload your project's `storyboard.json` as a dataset (any name).
3. *Run all*. About 10 minutes the first time (install + model download), then seconds per candidate.
4. Download `/kaggle/working/twenty_birr_music.zip` and on your computer run
   `python -m pipeline merge-kaggle twenty_birr_music.zip`, then choose one in the Studio's Music page.

ACE-Step 1.5 is MIT-licensed. Generated music is original; the brief asks for no copied melodies.
"""),
        code("""
# 1. Find storyboard.json among the attached datasets (or paste it into STORYBOARD_JSON below).
import glob, json, os
STORYBOARD_JSON = None   # optional: paste the file's contents here as a string
paths = glob.glob('/kaggle/input/**/storyboard.json', recursive=True)
board = json.loads(STORYBOARD_JSON) if STORYBOARD_JSON else json.load(open(paths[0], encoding='utf-8'))
print('storyboard:', paths[0] if paths and not STORYBOARD_JSON else 'pasted', '|', board['title'])
"""),
        code(hash_cell(), tags=["pipeline-hash"]),
        code("""
# 2. Inputs, hash and seeds: identical to `python -m pipeline music` on your computer.
INPUTS = music_inputs(board)
H = music_hash(board)
SEEDS = seeds(board)
print('input hash:', H, '| seeds:', SEEDS)
print(json.dumps(INPUTS, indent=1))
"""),
        code(f"""
# 3. Install ACE-Step 1.5 (Python 3.11-3.12; Kaggle's image qualifies). Record the exact commit.
import subprocess
if not os.path.isdir('/kaggle/working/ACE-Step-1.5'):
    subprocess.run(['git', 'clone', '--depth', '1', '{ACE_REPO}', '/kaggle/working/ACE-Step-1.5'], check=True)
subprocess.run(['pip', 'install', '-q', '-e', '/kaggle/working/ACE-Step-1.5'], check=True)
ACE_COMMIT = subprocess.run(['git', '-C', '/kaggle/working/ACE-Step-1.5', 'rev-parse', '--short', 'HEAD'],
                            capture_output=True, text=True).stdout.strip()
print('ACE-Step commit:', ACE_COMMIT)
"""),
        code("""
# 4. Load the models. A T4 has 16 GB: the 2B turbo DiT (8 steps) and the small 0.6B planner LM.
import time, torch
from acestep.handler import AceStepHandler
from acestep.llm_inference import LLMHandler
from acestep.inference import GenerationParams, GenerationConfig, generate_music

t0 = time.time()
dit_handler = AceStepHandler()
dit_handler.initialize_service(project_root='/kaggle/working/ACE-Step-1.5', config_path='acestep-v15-turbo', device='cuda')
llm_handler = LLMHandler()
llm_handler.initialize(checkpoint_dir='/kaggle/working/ACE-Step-1.5/checkpoints', lm_model_path='acestep-5Hz-lm-0.6B',
                       backend='pt', device='cuda')
print(f'models ready in {time.time() - t0:.0f}s on', torch.cuda.get_device_name(0))
"""),
        code("""
# 5. Generate one candidate per seed. Caption is the style; BPM and duration go in as metadata.
import shutil
from datetime import datetime, timezone
OUT = '/kaggle/working/outputs/music'
os.makedirs(OUT, exist_ok=True)
log = open('/kaggle/working/runs.jsonl', 'a', encoding='utf-8')

for n, seed in enumerate(SEEDS, 1):
    target = f'{OUT}/music_{H}_c{n}_s{seed}.flac'
    if os.path.exists(target):
        print('already made:', target); continue
    params = GenerationParams(caption=INPUTS['caption'], instrumental=True, bpm=INPUTS['bpm'],
                              duration=INPUTS['duration_s'], inference_steps=8, seed=seed, thinking=False)
    config = GenerationConfig(batch_size=1, use_random_seed=False, seeds=[seed], audio_format='flac')
    t = time.time(); status, err = 'ok', None
    try:
        result = generate_music(dit_handler, llm_handler, params, config, save_dir='/kaggle/working/raw')
        if not result.success:
            raise RuntimeError(result.error)
        shutil.copy(result.audios[0]['path'], target)
    except Exception as e:
        status, err = 'error', f'{type(e).__name__}: {e}'
    latency = time.time() - t
    log.write(json.dumps({
        'ts': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'module': 'audio', 'stage': 'music',
        'shot_id': f'c{n}', 'model': INPUTS['model'], 'params': {'bpm': INPUTS['bpm'], 'duration_s': INPUTS['duration_s'],
        'commit': ACE_COMMIT, 'gpu': torch.cuda.get_device_name(0), 'input_hash': H}, 'seed': seed,
        'latency_s': round(latency, 2), 'gpu_minutes': round(latency / 60, 3), 'cost_estimate_usd': 0.0,
        'status': status, 'error': err, 'cache_hit': False, 'output': f'outputs/music/{os.path.basename(target)}'}) + '\\n')
    print(f'c{n} seed {seed}: {status} in {latency:.1f}s', err or '')
log.close()
"""),
        code("""
# 6. Package everything for download.
import zipfile
with zipfile.ZipFile('/kaggle/working/twenty_birr_music.zip', 'w') as z:
    for f in glob.glob(f'{OUT}/*.flac'):
        z.write(f, f'outputs/music/{os.path.basename(f)}')
    z.write('/kaggle/working/runs.jsonl', 'runs.jsonl')
print('download /kaggle/working/twenty_birr_music.zip, then: python -m pipeline merge-kaggle twenty_birr_music.zip')
"""),
    ]
    return {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                         "language_info": {"name": "python"},
                                         "kaggle": {"accelerator": "gpu", "isInternetEnabled": True}},
            "nbformat": 4, "nbformat_minor": 5}


def render(nb: dict) -> str:
    return json.dumps(nb, indent=1, ensure_ascii=False) + "\n"


TARGETS = {"ace_step_music.ipynb": music_notebook}


def main() -> None:
    for name, build in TARGETS.items():
        (ROOT / "notebooks" / name).write_text(render(build()), encoding="utf-8")
        print("wrote notebooks/" + name)


if __name__ == "__main__":
    main()
