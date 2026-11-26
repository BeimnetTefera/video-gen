# The 20 Birr: an AI Film Studio

Welcome to **The 20 Birr Studio** repository!

This project is an AI engineering pipeline that makes a short film from a true story. Several generative models work in a chain: a language model edits the storyboard, an image model draws each shot, a vision model checks those pictures, speech models voice the narration in English and Amharic, and plain code (FFmpeg) cuts it all together. The film is **The 20 Birr**, made for the "AI-Content Generation: The Heritage Short" challenge.

The interesting part isn't any single model. It's the engineering around them: keeping the same faces across 20 shots, checking one model's output with another, surviving free-tier limits and overloaded APIs, and keeping a person in charge of every decision that matters.

# How It Works
Every model in the pipeline, what goes in and what comes out:

<img width="900" alt="How the film is made" src="docs/model_pipeline.svg" />

1. **Story:** the author's memory becomes `storyboard.json`, one file that describes every shot, character, narration line and music cue. A story agent (Gemini) can edit it, but only as a new version the author accepts.
2. **Picture:** for each shot, the prompt is built in code, and FLUX.2 klein draws one square picture conditioned on the character's reference image. A Gemini vision critic checks it, and the picture is cropped to the vertical and horizontal films. A moving shot comes from a Veo clip, Wan 2.2, or a slow Ken Burns move.
3. **Voice:** narration is voiced line by line, in English by Gemini TTS and in Amharic by Addis AI, after a machine translation the author reviews. Subtitles come from the real voice timings.
4. **Music:** ACE-Step makes three score candidates and the author picks one by ear.
5. **Assembly:** FFmpeg, no model: colour grade, dissolves, music muted under the voice, loudness at −14 LUFS, burned-in English subtitles, and an end card that says the film was made with AI.

## 🎬 The Film
A young man in Addis Ababa has only 20 birr for the minibus home. At the stop he sees a mother with three children, and remembers a family in Woldia who once gave their own sleeping mattress to him and four other students, and slept on the floor themselves. He gives her the 20 birr, and walks home.

The Woldia memory is real: it's the author's own. The present-day scene is fiction, and every character is fictional and AI-generated. See [ETHICS.md](ETHICS.md).

The films are in `outputs/film/`, each in 9:16 and 16:9:

| Cut | Length | Narration | Files |
|---|---|---|---|
| Long | 120 s | English | `version_long_*.mp4` |
| 90 s | 89.6 s | English | `version_90s_*.mp4` |
| Long, Amharic | 109.8 s | Amharic | `version_long_am_*.mp4` |
| 90 s, Amharic | 88.3 s | Amharic | `version_90s_am_*.mp4` |

## 🧠 AI Engineering Highlights

  1. **Prompts are built in code, never by hand.** Each picture prompt is assembled from the storyboard in the same order (shot, camera, characters, style, constraints), so a character gets the same words in every shot. See [Prompt Design](docs/prompting.md).
  2. **Character consistency is engineered.** Every picture is conditioned on a reference image; only its front panel is sent (the whole sheet made the model draw the mother three times); and each shot is one picture cropped twice, because the same seed at two sizes gives two different pictures. See [the three lessons](docs/prompt_assembly.svg).
  3. **One model checks another.** A vision model checks every picture against a checklist built from the film's rules. It caught all 5 problems already known in the film. See [Evaluation](docs/evaluation.md).
  4. **Built for models that fail.** Every call goes through the same path: cache check, retries with backoff, the server's own wait on rate limits, a chain of fallback models, and a clean stop when a daily quota runs out. The film always assembles. See [When a Model Fails](docs/fallbacks.svg).
  5. **A person stays in charge.** The story agent proposes a diff, and asks instead of guessing when it lacks a fact about the real events. The author approves every shot, reviews every translation and picks the music.
  6. **Measured, not guessed.** Every model call is one line in `runs.jsonl`. 15 experiments, 29 recorded failures and 89 decisions explain why the system is built the way it is.

## 🤖 Model Stack

| Task | Model | Runs on |
|---|---|---|
| Story agent | Gemini 3.8 Flash (+ fallback chain) | Gemini API |
| Pictures | FLUX.2 klein 4B, with reference images | Cloudflare Workers AI |
| Picture critic | Gemini Flash (vision) | Gemini API |
| English voice | Gemini 3.8 Flash Lite TTS, voice Algieba | Gemini API |
| Amharic translation and voice | Addis AI translate, Addis Voices 2 | Addis AI |
| Moving shots | Wan 2.2 TI2V-5B (image → video) | Kaggle T4 notebook |
| Score | ACE-Step 1.5 | Kaggle T4 notebook |

Why each one was chosen, what was tried instead, and how each behaved: [Model Stack](docs/models.md). Every model runs on a free tier, with your own keys.

## 📊 Results

- **Critic as a reviewer:** caught **5 of 5** known problems in the film's 19 pictures, plus new ones.
- **Critic as a redo loop:** **1/6 → 3/6** hard shots passing, at 2.3× the images. Useful, but limited by what the image model can draw, so it's opt-in.
- **Cost:** **$0** on free tiers. 1,013 cache hits meant finished work was never paid for twice.
- **Sound:** −14.18 LUFS and −1.0 dBTP, against targets of −14 and −1.
- **Tests:** 280, all offline in mock mode.
- **Not done yet:** Wan 2.2 and ACE-Step are built but haven't run (this cut uses Veo clips and Ken Burns moves, with no score), and the audience tests in [DESIGN.md](DESIGN.md) are still to do.

## 🚀 Quick Start

You need Python 3.11+ and FFmpeg.

```bash
git clone <this repo> && cd Video-gen-harness
python -m venv .venv
# Windows (Git Bash): source .venv/Scripts/activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m pipeline film        # the whole film; placeholders (mock mode) until you add keys
python app.py                  # or the Studio web app at http://127.0.0.1:7860
```

**Bring your own keys.** The studio never uses the author's keys. `python -m pipeline setup` (or the Studio's Setup page) lists the free providers with signup links, tests each key, and saves it to your own git-ignored `.env`: `GEMINI_API_KEY`, `CF_ACCOUNT_ID` + `CF_API_TOKEN`, and optionally `ADDIS_API_KEY`, `KAGGLE_USERNAME` + `KAGGLE_KEY`, `HF_TOKEN`.

**Work on one shot.** Every generating command takes `--shot ID`, `--all` and `--force`, and changing one shot regenerates only that shot:

```bash
python -m pipeline keyframes --shot S03       # one picture, cropped to both shapes
python -m pipeline critic --judge-only        # check every picture against the rules
python -m pipeline narration --shot S05       # one voice line
python -m pipeline direct --edit "make S07 two seconds shorter"   # the story agent proposes a diff
python -m pipeline kaggle send wan            # run the Wan notebook on your own Kaggle GPU
python -m pipeline assemble                   # cut the film
```

## 🗓️ Project Requirements

### Building the AI Pipeline (Engineering)

#### Objective
Chain free generative models into a pipeline that turns one storyboard into a finished film, reliably and reproducibly, so that anyone can run it from a clean clone with their own keys.

#### Specifications
- **One contract:** `storyboard.json`, validated against a JSON Schema before every run. Model IDs and fallback chains live there, not in code.
- **Per-shot work:** every output is named by a hash of its inputs, so changing one shot regenerates only that shot.
- **Reliability:** retries with backoff, fallback models, and graceful fallbacks so the film always assembles.
- **Observability:** every model call logs stage, shot, model, parameters, seed, latency, cost, status and error to `runs.jsonl`.
- **Outputs:** 9:16 and 16:9 MP4, H.264 + AAC, 24 fps, English subtitles burned in, music muted under the voice, about −14 LUFS.

----

### 🎞️ Responsible AI (Film)

#### Objective
Use AI to tell a true memory without changing it, and without misleading anyone about what is real and what is generated.

- **The memory is protected:** the story agent may not add events, people or details to the real scenes, and must ask when it lacks a fact.
- **Fictional people only:** no real person's face or voice is reproduced; the narrator's voice is a stock voice, not a clone.
- **Dignity:** a checklist item for the critic and a rule for the story agent: the mother is calm, never begging; the host family is generous, never shown as poor.
- **Disclosure:** the end card says the film was made with AI-generated images, video, voice and music.
- **Licences:** every model's licence and terms are listed in [ETHICS.md](ETHICS.md#model-and-output-licences).

## 🗂️ Repository Structure

```
Video-gen-harness/
├── storyboard.json            # the one contract: shots, characters, narration, music, providers
├── schema/                    # JSON Schema that storyboard.json is validated against before every run
├── pipeline/                  # the studio: python -m pipeline <command>
│   ├── core/                  #   shared plumbing: cache, retries, run log, keys, providers, FFmpeg
│   ├── director/              #   story agent: edits the storyboard as a new version with a diff
│   ├── characters/            #   character reference sheets
│   ├── audio/                 #   narration (TTS), translation, subtitles, music, radio cut
│   ├── scenes/                #   keyframes (FLUX), vision critic, moving shots (Veo / Wan / Ken Burns)
│   ├── mixer/                 #   assembly: grade, dissolves, ducking, loudness, end card
│   ├── web/                   #   Studio web app server
│   └── cli.py                 #   thin CLI over the functions above
├── web/                       # Studio web app front end (HTML, CSS)
├── notebooks/                 # Kaggle GPU notebooks: Wan 2.2 video, ACE-Step music
├── references/                # character reference images R1–R4
├── assets/manual/             # hand-made pictures and Veo clips, mapped to shots in mapping.json
├── outputs/                   # everything generated, named by input hash (see outputs/README.md)
├── storyboard_history/        # every earlier storyboard version, kept before each change
├── storyboard_versions/       # the saved cuts: long, 90s, and their Amharic versions
├── tests/                     # 280 offline tests (mock mode, no keys, no network)
├── docs/                      # model stack, prompt design, evaluation, diagrams
├── runs.jsonl                 # one line per model call: model, params, seed, latency, cost, status
├── providers_catalog.json     # free providers per task, signup links, test calls
├── app.py                     # starts the Studio web app
└── .claude/skills/            # the working rules the coding agent followed (with CLAUDE.md, PLAN.md)
```

## 📂 Documentation

| Document | What it covers |
|---|---|
| [docs/models.md](docs/models.md) | Each model: why it was chosen, alternatives, limits, measured latency |
| [docs/prompting.md](docs/prompting.md) | How picture, motion, voice, critic and story-agent prompts are built |
| [docs/evaluation.md](docs/evaluation.md) | The four layers of quality checks, with results |
| [docs/model_pipeline.svg](docs/model_pipeline.svg) · [prompt_assembly.svg](docs/prompt_assembly.svg) · [quality_loop.svg](docs/quality_loop.svg) · [fallbacks.svg](docs/fallbacks.svg) | The diagrams |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Modules, caching, retries, mock mode, the Kaggle hand-off |
| [DECISIONS.md](DECISIONS.md) · [EXPERIMENTS.md](EXPERIMENTS.md) · [FAILURES.md](FAILURES.md) | Every decision, experiment and failure, with reasons and evidence |
| [COSTS.md](COSTS.md) · [ETHICS.md](ETHICS.md) · [DESIGN.md](DESIGN.md) | Cost from the run log; consent and licences; story and style intent |

## 🤵‍♂️ About Me

Hi there! I'm **Beimnet Tefera**, a data scientist and electrical engineer who's passionate about turning data into insights that drive meaningful outcomes. I love sharing what I know, learning what I don't, and staying curious about the stories hidden in data. This one is a story of my own, from my first year at Woldia University, told with the AI tools I'm learning to build with.
