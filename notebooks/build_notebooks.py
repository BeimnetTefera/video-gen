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
from pipeline.scenes import motion  # noqa: E402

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


def wan_hash_cell() -> str:
    parts = [
        "# Copied from the pipeline by notebooks/build_notebooks.py. Do not edit here.",
        "import hashlib, json",
        "from pathlib import Path",
        f"HASH_LEN = {cache.HASH_LEN}",
        f"MOTION_SUFFIX = {motion.MOTION_SUFFIX!r}",
        f"NEGATIVE_PROMPT = {motion.NEGATIVE_PROMPT!r}",
        f"DEFAULT_WAN = {motion.DEFAULT_WAN!r}",
        inspect.getsource(cache.file_hash),
        inspect.getsource(cache._normalize),
        inspect.getsource(cache.input_hash),
        inspect.getsource(motion.wan_settings),
        inspect.getsource(motion.wan_frames),
        inspect.getsource(motion.wan_prompt),
        inspect.getsource(motion.wan_inputs),
        inspect.getsource(motion.wan_shots),
    ]
    return "\n".join(p.rstrip() + "\n" for p in parts)


WAN_INTRO = """
# The 20 Birr: moving shots with Wan 2.2 TI2V-5B

Turns the keyframes of the WAN shots into short image-to-video clips on a free Kaggle GPU.
Clips are named by the same input hash as the local pipeline, so `merge-kaggle` puts them
exactly where `python -m pipeline shots` looks. Any shot without a clip keeps its Ken Burns
move: the film always assembles.

**How to run**
1. On your computer: `python -m pipeline shots --kaggle-pack` makes `outputs/tmp/wan_input.zip`
   (storyboard.json + the keyframes the WAN shots need).
2. On kaggle.com: *Datasets > New dataset*, upload that zip (Kaggle unzips it).
3. *New notebook > File > Import notebook*: this file. *Settings*: Accelerator **GPU T4 x2**,
   Internet **on** (needs a phone-verified account). *Add data*: your dataset.
4. *Run all*. Shots go in the storyboard's priority order and are saved one by one, so a
   timeout loses nothing; run again to continue.
5. Download `/kaggle/working/twenty_birr_shots.zip`, then
   `python -m pipeline merge-kaggle twenty_birr_shots.zip` and `python -m pipeline shots`.

Wan 2.2 is Apache 2.0. A T4 has no bfloat16, so the transformer runs in float16 with CPU
offload and the VAE in float32 (diffusers' advice for decoding quality).
"""

WAN_SETTINGS = """
# 1. Settings you may change.
RATIOS = ['16:9', '9:16']   # drop one to halve the GPU time
ONLY = None                  # e.g. ['S03'] to make one shot
TIME_BUDGET_H = 8.5          # stop starting new clips after this (Kaggle sessions end at 12 h)
"""

WAN_FIND = """
# 2. Find storyboard.json and the keyframes in the attached dataset.
import glob, json, os
from pathlib import Path
found = glob.glob('/kaggle/input/**/storyboard.json', recursive=True)
assert found, 'Attach the dataset made from outputs/tmp/wan_input.zip'
board = json.load(open(found[0], encoding='utf-8'))
# manual upload: keyframes/manifest.json; uploaded by `python -m pipeline kaggle`: keyframes_manifest.json
kf_manifest = (glob.glob('/kaggle/input/**/keyframes/manifest.json', recursive=True)
               or glob.glob('/kaggle/input/**/keyframes_manifest.json', recursive=True))
assert kf_manifest, 'keyframe manifest missing from the dataset'
KF_DIR = Path(kf_manifest[0]).parent
manifest = json.load(open(kf_manifest[0], encoding='utf-8'))
print(board['title'], '| keyframes in', KF_DIR)
"""

WAN_JOBS = """
# 3. The work list: same order, inputs and hashes as the local pipeline.
S = wan_settings(board)
jobs = []
for shot in wan_shots(board):
    if ONLY and shot['id'] not in ONLY:
        continue
    for ratio in RATIOS:
        name = (manifest['shots'].get(shot['id'], {}).get('files') or {}).get(ratio)
        if not name or not (KF_DIR / name).is_file():
            print('no keyframe, skipped:', shot['id'], ratio)
            continue
        inputs = wan_inputs(board, shot, ratio, KF_DIR / name)
        tag = ratio.replace(':', 'x')
        jobs.append((shot, ratio, inputs, f"{shot['id']}_{tag}_{input_hash(inputs)}.mp4"))
for shot, ratio, inputs, out in jobs:
    print(f"{shot['id']:5} {ratio:5} {inputs['size']} {inputs['frames']} frames -> {out}")
"""

WAN_LOAD = """
# 4. Install (recent diffusers has the Wan 2.2 pipelines) and load the model once.
import subprocess, sys, time, torch
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '-U', 'diffusers', 'transformers', 'accelerate',
                'ftfy', 'imageio', 'imageio-ffmpeg'], check=True)
import diffusers
from diffusers import AutoencoderKLWan, WanImageToVideoPipeline
from diffusers.utils import export_to_video

MODEL_ID = board['providers']['motion']['model']
REPO = MODEL_ID if MODEL_ID.endswith('-Diffusers') else MODEL_ID + '-Diffusers'
t0 = time.time()
vae = AutoencoderKLWan.from_pretrained(REPO, subfolder='vae', torch_dtype=torch.float32)
pipe = WanImageToVideoPipeline.from_pretrained(REPO, vae=vae, torch_dtype=torch.float16)
pipe.enable_model_cpu_offload()
GPU = torch.cuda.get_device_name(0)
print(f'{REPO} ready in {time.time() - t0:.0f}s on {GPU}, diffusers {diffusers.__version__}')
"""

WAN_RUN = r"""
# 5. Generate, saving after every clip. Blank or NaN output is logged as an error, not saved.
import numpy as np
from datetime import datetime, timezone
from PIL import Image
OUT = Path('/kaggle/working/outputs/shots/wan')
OUT.mkdir(parents=True, exist_ok=True)
start = time.time()
for shot, ratio, inputs, name in jobs:
    target = OUT / name
    if target.exists():
        print('already made:', name)
        continue
    if (time.time() - start) / 3600 > TIME_BUDGET_H:
        print('time budget reached; run again to continue')
        break
    w, h = inputs['size']
    image = Image.open(inputs['keyframe']).convert('RGB').resize((w, h), Image.LANCZOS)
    t = time.time()
    status, err = 'ok', None
    try:
        frames = pipe(image=image, prompt=inputs['prompt'], negative_prompt=inputs['negative_prompt'],
                      height=h, width=w, num_frames=inputs['frames'], guidance_scale=inputs['guidance'],
                      num_inference_steps=inputs['steps'],
                      generator=torch.Generator('cpu').manual_seed(inputs['seed'])).frames[0]
        arr = np.asarray(frames, dtype=np.float32)
        if not np.isfinite(arr).all() or arr.max() < 0.02:
            raise RuntimeError('blank or NaN frames (float16 overflow?)')
        export_to_video(frames, str(target), fps=inputs['fps'])
    except Exception as e:
        status, err = 'error', f'{type(e).__name__}: {e}'
    latency = time.time() - t
    with open('/kaggle/working/runs.jsonl', 'a', encoding='utf-8') as log:
        log.write(json.dumps({
            'ts': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'module': 'scenes',
            'stage': 'wan_clip', 'shot_id': shot['id'], 'model': MODEL_ID,
            'params': {'ratio': ratio, 'size': inputs['size'], 'frames': inputs['frames'],
                       'steps': inputs['steps'], 'guidance': inputs['guidance'], 'gpu': GPU,
                       'diffusers': diffusers.__version__},
            'seed': inputs['seed'], 'latency_s': round(latency, 2), 'gpu_minutes': round(latency / 60, 3),
            'cost_estimate_usd': 0.0, 'status': status, 'error': err, 'cache_hit': False,
            'output': f'outputs/shots/wan/{name}' if status == 'ok' else None}) + '\n')
    print(f"{shot['id']} {ratio}: {status} in {latency / 60:.1f} min", err or '')
"""

WAN_ZIP = """
# 6. Package for download.
import zipfile
with zipfile.ZipFile('/kaggle/working/twenty_birr_shots.zip', 'w') as z:
    for f in OUT.glob('*.mp4'):
        z.write(f, f'outputs/shots/wan/{f.name}')
    if os.path.exists('/kaggle/working/runs.jsonl'):
        z.write('/kaggle/working/runs.jsonl', 'runs.jsonl')
print('download /kaggle/working/twenty_birr_shots.zip, then: python -m pipeline merge-kaggle twenty_birr_shots.zip')
"""


def wan_notebook() -> dict:
    cells = [md(WAN_INTRO), code(WAN_SETTINGS), code(WAN_FIND), code(wan_hash_cell(), tags=["pipeline-hash"]),
             code(WAN_JOBS), code(WAN_LOAD), code(WAN_RUN), code(WAN_ZIP)]
    return {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                         "language_info": {"name": "python"},
                                         "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True}},
            "nbformat": 4, "nbformat_minor": 5}


TARGETS = {"ace_step_music.ipynb": music_notebook, "wan_shots.ipynb": wan_notebook}


def main() -> None:
    for name, build in TARGETS.items():
        (ROOT / "notebooks" / name).write_text(render(build()), encoding="utf-8")
        print("wrote notebooks/" + name)


if __name__ == "__main__":
    main()
