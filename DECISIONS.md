# Decisions

Each entry records one design decision: what we chose, what else we considered, and why. Newest at the bottom.

## Architecture at a glance

The 20 Birr studio turns one storyboard file into a finished short film.

- **One contract.** `storyboard.json` describes the whole film: every shot, character, narration line, music cue and model setting. A schema checks it before every command.
- **Five modules plus core.** Director (story), Characters (reference images), Audio (narration, subtitles, music), Scenes (keyframes, moving shots), Mixer (final edit). Core holds the shared engine: validation, caching, logging, retries, statuses, keys.
- **Modules never talk to each other.** They communicate only through `storyboard.json` and files in `outputs/`. So any module can be rebuilt, swapped or rerun on its own.
- **Per-shot and cached.** Every output is named by a hash of its inputs. Change one shot and only that shot, plus the final mix, regenerates.
- **Mock first.** Each module has a mock mode that makes correct-shaped placeholders instantly. The whole film always assembles, with or without keys.
- **Bring your own key.** The studio ships with no keys. Each user adds their own free keys locally.
- **Split compute.** Light work (API calls, FFmpeg) runs locally. Heavy GPU work (Wan 2.2 video, ACE-Step music) runs as Kaggle notebooks, and their results are merged back.

---

## D-01 One JSON file as the only contract between modules

- **Chose:** a single `storyboard.json`, validated by a JSON Schema.
- **Considered:** a database (SQLite); modules calling each other's functions directly.
- **Why:** a single readable file can be diffed, versioned in git and edited by hand or by the Director agent. Modules stay independent, and the Kaggle notebooks can read the same file without any shared code.

## D-02 Five modules with one command line entry point

- **Chose:** a `pipeline/` Python package with `core`, `director`, `characters`, `audio`, `scenes` and `mixer`, all run through `python -m pipeline <command>`.
- **Considered:** one big script; a separate script per stage.
- **Why:** each module maps to a real film role, so the code reads like a production. One entry point works the same on Windows, Mac and Linux. Logic lives in importable functions, so the optional Gradio app reuses it without duplication.

## D-03 Free tools only, heavy GPU work on Kaggle

- **Chose:** Cloudflare Workers AI (FLUX images), Gemini (text and TTS), Kaggle notebooks (Wan 2.2 video, ACE-Step music), local FFmpeg (editing).
- **Considered:** paid APIs (Runway, ElevenLabs, Suno); a rented GPU.
- **Why:** the challenge rewards a reproducible pipeline anyone can run at no cost. Kaggle gives free T4 GPUs but can't be called from a local run, so notebooks write outputs named by the same input hash and a `merge-kaggle` command brings them back.

## D-04 Project setup: git from day one, isolated Python environment

- **Chose:** `git init` before any code; a `.venv` virtual environment; `.env` in `.gitignore`; `.env.example` listing key names with signup links.
- **Considered:** global Python packages; adding git later.
- **Why:** every step ends in a commit, so we can show the build history and roll back any step. The virtual environment keeps dependencies reproducible. Ignoring `.env` from the first commit means a key can never leak into history.

## D-05 Add dependencies only when a step needs them

- **Chose:** a short `requirements.txt` that grows step by step, each line commented with the step that needs it.
- **Considered:** installing the full stack up front.
- **Why:** fewer moving parts, faster installs, and every dependency has a stated reason. Python 3.14 is very new, so adding libraries one at a time shows quickly if one doesn't support it yet.

## D-06 The film-studio skill lives in the repository

- **Chose:** `.claude/skills/film-studio/SKILL.md`, committed with the code.
- **Why:** the working rules (one step at a time, validate first, mock before real, log every call) travel with the project, so any coding session follows the same process.
