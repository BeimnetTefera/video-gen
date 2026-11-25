---
name: film-studio
description: Working rules, module contracts and step-by-step build process for the "The 20 Birr" film studio pipeline (director, characters, audio, scenes, mixer). Use this skill for ANY work in this repository, including building or changing a pipeline stage, editing storyboard.json or its schema, generating or regenerating a shot, keyframe, narration line or music cue, writing the Kaggle notebooks, the Gradio studio, the docs (README, ARCHITECTURE, EXPERIMENTS, FAILURES, COSTS, ETHICS), or when the user says "next step", "step N", "build", "regenerate", "approve" or "redo", even if the skill is not named.
---

# Film Studio

This repository is a small film studio in code. It turns a storyboard into a finished short film through five modules: **Director, Characters, Audio, Scenes, Mixer**. It is built for the challenge in `CHALLENGE.md`, and the story and production decisions are in `CLAUDE.md`. Read both before your first step in a session.

## How to work: one step at a time

The build follows `PLAN.md`. The user drives it one step at a time.

1. At the start, say which step you are on and restate its goal in one or two sentences.
2. Give a short plan: the files you will create or change.
3. Implement only that step. Never start the next one.
4. Run the step's "Done when" check yourself, and show the output.
5. Report what works, what doesn't, and anything that belongs in FAILURES.md or EXPERIMENTS.md, and add those entries.
6. Propose a commit message, then stop and wait for the user.

If a step is too big for one pass, split it, say so, and stop after the first part. If something outside the step is broken, report it; don't fix it silently.

## Non-negotiable architecture rules

- **`storyboard.json` is the only contract.** Every module reads it, and no module reads another module's internal state. Modules exchange data only through `storyboard.json` and files in `outputs/`.
- **Validate first.** Every command validates `storyboard.json` against `schema/storyboard.schema.json` before doing anything, and fails with a clear message.
- **Everything works per shot.** Every generating command accepts `--shot ID`, `--all` and `--force`. Changing one shot must regenerate only that shot plus the final mix.
- **Cache by content hash.** An output's filename includes a hash of everything that affects it (prompt, references, seed, model, parameters, duration). If the file exists, skip and log `cache_hit: true`.
- **Mock and real modes.** Each module has both, set per module in `storyboard.json` (`providers.<module>.mode`). Mock mode makes correct-shaped placeholders instantly. The whole pipeline must always run end to end in mock mode.
- **Log every call.** Append one JSON line to `runs.jsonl` per model call or cache hit: `ts, module, stage, shot_id, model, params, seed, latency_s, gpu_minutes, cost_estimate_usd, status, error, cache_hit, output`.
- **Retries.** Wrap every network call in retries with exponential backoff (3 attempts). Log each failure.
- **Bring your own key.** The studio never ships or uses the author's keys. Every user supplies their own free keys through `python -m pipeline setup` or the Setup tab. `providers_catalog.json` lists, per category, the free providers, their signup and key links, the env variable names and a test call. Keys live only in the user's local `.env` (never committed) or, on a hosted app, in the user's session (never written to disk). Keys are never printed and are redacted from `runs.jsonl`. A module with no working key falls back to mock mode and tells the user which key unlocks it and where to get it. `.env.example` lists the names with links.
- **Importable logic.** Put stage logic in functions inside `pipeline/` modules; CLI commands are thin wrappers. The Gradio app will call the same functions.
- **Cross-platform.** The user may be on Windows. The single entry point is `python -m pipeline` (a Makefile may mirror it). Use `pathlib`, and call FFmpeg through `subprocess` with argument lists.
- **Outputs are kept.** `outputs/` is committed so a run can be inspected (the challenge requires this). Ignore only `outputs/tmp/` and large intermediate files.

## Module map

| Module | Package | Reads | Writes | Commands |
|---|---|---|---|---|
| Core | `pipeline/core/` | storyboard, `.env`, `providers_catalog.json` | `runs.jsonl`, user's `.env` | `validate`, `status`, `approve ID`, `redo ID`, `smoke`, `setup`, `keys` |
| Director | `pipeline/director/` | storyboard, user messages | new storyboard version in `storyboard_history/` | `direct` (interview a new story), `direct --edit "instruction"` |
| Characters | `pipeline/characters/` | character blocks, `references/` | `outputs/characters/` | `characters --id R1`, `characters --import` |
| Audio | `pipeline/audio/` | narration lines, music cues | `outputs/narration/`, `outputs/music/`, `outputs/subtitles/` | `narration`, `music`, `subtitles`, `radio-cut` |
| Scenes | `pipeline/scenes/` | shots, references | `outputs/keyframes/`, `outputs/shots/` | `keyframes`, `shots` |
| Mixer | `pipeline/mixer/` | approved outputs | `outputs/film/` | `assemble` |

Kaggle work (Wan 2.2 video, ACE-Step music) lives in `notebooks/`. Notebooks read `storyboard.json`, write outputs named by the same input hash, and write their own `runs.jsonl` lines. `python -m pipeline merge-kaggle PATH` copies downloaded outputs and merges logs.

## Status lifecycle

Every shot and every character has `status`: `draft`, then `generated`, then `approved`, or `needs_redo`.

- Generating sets `generated`.
- `approve` and `redo` set the others.
- `redo` also forces regeneration on the next run.
- The Mixer uses the best available asset per shot: an approved clip, else an approved keyframe with a Ken Burns move, else a mock placeholder. It never fails because one shot is missing, but it prints a warning.

## Story integrity rules

- The Woldia memory is real. Never add events, dialogue or details to it. The confirmed facts are in CLAUDE.md section 3.
- Present-day scenes are fiction. All characters are fictional; never imitate a real person's face or voice.
- Dignity: the mother is not selling or begging. No hardship framing. The host family is generous, never shown as poor.
- The Director module may propose story changes, but it writes them as a new storyboard version and shows a diff. It never overwrites without the user's approval.

## Prompt-building rules (Scenes and Characters)

A keyframe prompt is built in code, not hand-written per shot:

`shot.keyframe_prompt + character blocks for shot.references + style block (present or flashback) + global constraints`

The global constraints are: no readable text or numbers, no logos, subject centered so both aspect ratios work, photorealistic and not an illustration. Video (motion) prompts describe only motion and camera, never the subject again. Generate one square master per shot and crop it to 9:16 and 16:9 (centred, or moved by the shot's `framing`), so both ratios show the same picture.

## Provider notes

Tools change fast (see CHALLENGE.md). Provider choices, links and limits live in `providers_catalog.json`, not in code. Before writing a provider, check its current official docs, and record the model ID and endpoint in `storyboard.json` under `providers`, never hard-coded. If the docs differ from what CLAUDE.md or CHALLENGE.md says, follow the docs and note the change in FAILURES.md.

- Keyframes: Cloudflare Workers AI, FLUX.2 klein or FLUX.1 schnell.
- Narration: Gemini TTS, one file per narration line.
- Motion: Wan 2.2 TI2V-5B on Kaggle, drafts at 480p. With the user's KAGGLE_USERNAME and KAGGLE_KEY, the pipeline can push the notebook with the Kaggle API, poll it, and download its outputs, so the GPU stage needs no manual upload.
- Music: ACE-Step 1.5 on Kaggle, instrumental, 3 candidates.
- Mixer: FFmpeg (zoompan, xfade, subtitles, sidechaincompress, loudnorm two-pass).

## Documentation as you go

Add entries in the same turn as the work, using real numbers from `runs.jsonl`:

- **EXPERIMENTS.md:** `## E-NN title` / Hypothesis / Change (one variable, seed fixed) / Result / Decision.
- **FAILURES.md:** `## F-NN title` / What broke / What I tried / What fixed it or the workaround / Evidence (log line or error).
- **COSTS.md:** generated from `runs.jsonl` by `python -m pipeline costs`.
