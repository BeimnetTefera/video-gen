# The 20 Birr Studio

A small film studio in code. It turns one contract file, `storyboard.json`, into **The 20 Birr**, an 85-second AI-generated short film, in two versions: vertical (9:16) and horizontal (16:9). It was made for the "AI-Content Generation: The Heritage Short" challenge.

The narration is in Amharic, with English subtitles burned in.

The story: a young man in Addis Ababa has only 20 birr for the minibus home. He gives it to a mother at the stop and walks, because he remembers a family in Woldia who once gave up their own beds for him and four other students. The Woldia memory is real (the author's); the present-day scene is fiction. See [ETHICS.md](ETHICS.md).

The finished cuts are in `outputs/film/`: `the_20_birr_9x16.mp4` and `the_20_birr_16x9.mp4`.

## What it is

Five modules, each a Python package under `pipeline/`, connected only through `storyboard.json` and files in `outputs/`:

| Module | Makes | With (free tiers) |
|---|---|---|
| Director | edits to the storyboard, as reviewable versions | Gemini API |
| Characters | the reference images R1–R4 | the author's images, or FLUX.2 klein on Cloudflare |
| Audio | narration, subtitles, the score | Gemini TTS (English) or Addis AI (Amharic); ACE-Step 1.5 on Kaggle or Hugging Face |
| Scenes | one keyframe per shot, then a moving clip | FLUX.2 klein on Cloudflare; Wan 2.2 on Kaggle, or a Ken Burns move |
| Mixer | both exports | FFmpeg |

Every stage caches by a hash of its inputs, retries network calls, logs every call to `runs.jsonl`, and has a mock mode, so the whole film builds with no keys at all (with placeholders). Details: [ARCHITECTURE.md](ARCHITECTURE.md).

## Quick start

You need Python 3.11+ and FFmpeg.

```bash
git clone <this repo> && cd Video-gen-harness
python -m venv .venv
# Windows (Git Bash): source .venv/Scripts/activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
# FFmpeg: winget install Gyan.FFmpeg  |  brew install ffmpeg  |  apt install ffmpeg

python -m pipeline film        # the whole film, mock mode if you have no keys yet
python app.py                  # or the Studio web app at http://127.0.0.1:7860
```

`python -m pipeline film` validates the storyboard, then runs narration, subtitles, keyframes, shots, music and assembly in order. It always finishes: a missing asset becomes a labelled placeholder with a warning.

## Bring your own keys

The studio never uses the author's keys. Each user adds their own free keys, which stay in a local `.env` (git-ignored):

```bash
python -m pipeline setup       # step by step, with signup links; tests each key before saving
python -m pipeline keys        # what's set and what's missing
```

Or use the Studio's **Setup** page. The categories:

| Category | Provider | Key | Free tier |
|---|---|---|---|
| Story agent, English narration | Google AI Studio (Gemini) | `GEMINI_API_KEY` | free tier, low daily limits |
| Amharic narration (optional) | Addis AI | `ADDIS_API_KEY` | signup credit |
| Characters and keyframes | Cloudflare Workers AI | `CF_ACCOUNT_ID`, `CF_API_TOKEN` | 10,000 neurons a day |
| GPU: Wan 2.2 clips, ACE-Step music | Kaggle (T4 x2) | `KAGGLE_USERNAME`, `KAGGLE_KEY` | free weekly GPU hours; phone-verified account |
| Model downloads (optional) | Hugging Face | `HF_TOKEN` | free |

A stage without its key runs in mock mode and tells you which key unlocks it. `providers_catalog.json` lists every provider, link and test call.

## Run the whole film

```bash
python -m pipeline film --report     # every stage, then what was rebuilt vs. reused
python -m pipeline status            # every shot: status, keyframes, clip source, narration
```

GPU stages run on your own Kaggle account:

```bash
python -m pipeline kaggle send wan      # upload inputs, start notebooks/wan_shots.ipynb on a free T4
python -m pipeline kaggle check wan     # status; downloads and merges the clips when it's done
python -m pipeline shots                # use the Wan clips (Ken Burns where there is none)
python -m pipeline kaggle send music    # three ACE-Step score candidates
```

Without the API, upload `outputs/tmp/wan_input.zip` (from `python -m pipeline shots --kaggle-pack`) as a Kaggle dataset, run the notebook by hand, and run `python -m pipeline merge-kaggle <downloaded zip>`.

## Hand-made assets (this cut)

The pictures and moving shots in the current cut were generated **manually** by the author: 17 stills in the Gemini app and 3 clips in Veo, listed with the shot each belongs to in [assets/manual/mapping.json](assets/manual/mapping.json). They were brought in with

```
python -m pipeline manual --images <folder of pictures> --veo <folder of clips>
```

which copies them into `assets/manual/` (never overwriting a file already there), points each shot at its copy (`keyframe_image`, `clip_file`, and S11's `dissolve_from_image`), marks the shot approved and logs one `runs.jsonl` line per file with provider `manual`. Everything downstream (crops for both ratios, Ken Burns, the mix) is the pipeline's own. The pipeline's keyframe and shot stages can still regenerate any of these shots: remove the field, or press "use generated" in the Studio, and run `python -m pipeline keyframes --shot ID`. S06, S12c and S13a have no hand-made picture yet and use the pipeline's own keyframes.

## Work on one shot

Every generating command takes `--shot ID`, `--all` and `--force`. Change one shot and only that shot (and the final mix) is rebuilt.

```bash
python -m pipeline keyframes --shot S03      # one square master, cropped to 9:16 and 16:9
python -m pipeline shots --shot S03          # its clip (Wan if merged, else Ken Burns)
python -m pipeline approve S03               # or: redo S03 (remade on the next run)
python -m pipeline translate --to am         # AI draft of the Amharic lines, to review on the Sound page
python -m pipeline narration --shot S05
python -m pipeline direct --edit "make S07 two seconds shorter"   # proposes a new version and shows the diff
python -m pipeline assemble
```

## What it costs

$0. Every provider is used on its free tier with your own keys. `python -m pipeline costs` writes [COSTS.md](COSTS.md) from `runs.jsonl`: calls, cache hits, latency, GPU minutes and a list-price equivalent per stage.

## Repository map

| Path | What |
|---|---|
| `storyboard.json`, `schema/` | the contract and its JSON Schema (checked before every command) |
| `pipeline/` | the five modules plus `core/` (cache, retries, run log, keys, Kaggle runner) |
| `notebooks/` | Kaggle notebooks (Wan 2.2, ACE-Step), generated from the pipeline's code |
| `web/`, `app.py` | the Studio web app |
| `outputs/` | everything generated, named by input hash; `outputs/film/` holds the exports |
| `references/` | the character reference images R1–R4 |
| `runs.jsonl` | one line per model call or cache hit |
| `tests/` | `python -m pytest` |
| [DESIGN.md](DESIGN.md), [DECISIONS.md](DECISIONS.md), [EXPERIMENTS.md](EXPERIMENTS.md), [FAILURES.md](FAILURES.md), [COSTS.md](COSTS.md), [ETHICS.md](ETHICS.md) | why it's built this way, what was tried, what broke, what it cost, and the ethics |
