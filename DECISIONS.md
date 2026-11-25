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

## D-07 Every command declared once, in one table

- **Chose:** `pipeline/cli.py` holds a single `COMMANDS` list. Each entry names the command, its owning module, the PLAN.md step that builds it, and whether it works per shot. Generating commands get `--shot ID`, `--all` and `--force` automatically.
- **Considered:** writing each argparse subcommand by hand.
- **Why:** the full surface of the studio is visible in one place from day one, so it's easy to explain and review. Per-shot flags can't be forgotten on a new generating command. Commands not built yet say which step builds them and exit with code 3, so a script can never mistake a stub for success.

## D-08 Thin CLI, logic in modules

- **Chose:** a command only parses arguments and calls a function in its module.
- **Why:** the same functions serve the terminal, the tests and the optional Gradio app (step 13), so there is one implementation of each stage.

## D-09 Empty folders kept in git, line endings normalized

- **Chose:** `.gitkeep` files in each `outputs/` subfolder (except `tmp/`), and `.gitattributes` storing text as LF.
- **Why:** a fresh clone has the full folder layout, and the challenge requires `outputs/` to be committed. LF in git means Windows and Mac/Linux contributors produce identical files and hashes.

## D-10 Validation in two layers: schema, then film rules

- **Chose:** JSON Schema (draft 2020-12) checks the shape: required fields, types, allowed values such as `method: WAN|KB|EDIT`. Python code then checks what a schema can't: shots run continuously from 0 with no gaps or overlaps, the film is 60–90 s, references name real characters, WAN shots have a motion prompt, music cues and end-card lines fit inside the film.
- **Considered:** schema only; Python only (e.g. Pydantic models).
- **Why:** the schema is a language-neutral document that the Kaggle notebooks and other tools can use. The film rules need arithmetic across shots, which belongs in code. Film rules run only once the shape is right, so the user sees the root problem first, not a cascade.

## D-11 Every command validates first, and stops with a readable message

- **Chose:** `main()` loads and validates the storyboard before any command that needs it. Errors name the exact place, e.g. `shots[3] (S03): missing required field 'method'`, and the command exits with code 1.
- **Why:** a typo in the storyboard should cost nothing. It must never reach a model call that spends quota or a render that takes minutes.

## D-12 One provider per stage, not per module

- **Chose:** `providers` has seven entries (director, characters, narration, music, keyframes, motion, mixer), each with `mode`, `model`, `endpoint` and `params`.
- **Considered:** one entry per module, as first sketched in PLAN.md.
- **Why:** Audio uses two different models (Gemini TTS and ACE-Step), and so does Scenes (FLUX and Wan). Per-stage entries let us switch narration to real while music stays mock, which is exactly how the plan turns models on one at a time. Model ids live in the storyboard, never in code, because free model offerings change often.

## D-13 Narration stored with its absolute start time, language as one field

- **Chose:** `shot.narration = {text, start_s, translations?}`, with `start_s` measured from the start of the film. `language` and `subtitle_language` are top-level fields. English is the default until the language decision is made.
- **Why:** CLAUDE.md's timings don't always line up with shot starts (the S01b line starts at 0:05, inside S01a). An absolute time keeps them exact. The optional `translations` map holds author-approved Amharic lines, so both versions can be generated without anything being invented.

## D-14 Safe saving: validate, back up, then swap

- **Chose:** `save()` refuses an invalid storyboard, copies the current file to `storyboard_history/` with a timestamp, writes to a temp file, and renames it into place.
- **Why:** the storyboard is the single source of truth, so a bad edit or a crash mid-write must never destroy it. The history folder means every Director edit can be undone.

## D-15 How CLAUDE.md's shot table was mapped to the schema

- **Chose:** S04b ("EDIT+KB") is stored as `method: KB` with `transition_in: dissolve`, since the dissolve is the transition and the image is a Ken Burns still. S14 gets `timeline: end_card` (neither present nor memory, so no color grade). Ken Burns direction and zoom were chosen per shot as subtle defaults (zoom 1.03–1.06) and can be tuned with the Director. Seeds are fixed (1001–1020) for reproducibility.
- **Why:** the schema stays strict, with one method per shot, without losing anything the table describes.
