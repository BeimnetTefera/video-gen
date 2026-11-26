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

## D-16 Cache by content hash, in the file name

- **Chose:** each output is named `<shot>_<ratio>_<hash>.<ext>`, where the hash is the first 12 hex characters of SHA-256 over everything that shapes the output (prompt, references, seed, model, params, duration), serialized as sorted JSON. Reference images are hashed by their bytes, not their names.
- **Considered:** timestamps or version numbers in file names; a separate cache database.
- **Why:** if a file with the right name exists, the work is done. No database to get out of sync, and the Kaggle notebooks can compute the same names. Change one shot's prompt and only that shot's hash changes, which is what makes selective regeneration (the step 11 demo) automatic. Replacing a reference image invalidates every shot that used it, with no manual bookkeeping.

## D-17 Generate to a temp file, then rename

- **Chose:** `get_or_generate()` has the generator write `.<name>.partial`, then renames it into place only on success, and deletes it on failure.
- **Why:** a crash or a Kaggle timeout must never leave a half-written file that looks like a valid cache hit.

## D-18 One log line per call, same fields every time, keys redacted

- **Chose:** `runs.jsonl` gets one JSON line per model call or cache hit with fixed fields (ts, module, stage, shot_id, model, params, seed, latency_s, gpu_minutes, cost_estimate_usd, status, error, cache_hit, output). Unknown fields are rejected. Any param named like key/token/secret is masked, and the user's actual key values are scrubbed from every field, including error messages.
- **Why:** this log is the evidence behind EXPERIMENTS, FAILURES and COSTS. Fixed fields make it analyzable. Error messages from HTTP libraries often include the request URL, and some APIs put the key in the URL, so redacting by value matters, not only by field name.

## D-19 Retries: 3 attempts with backoff, but never on permanent errors

- **Chose:** waits of 1 s then 2 s (plus jitter). `PermanentError` and `QuotaExceeded` stop immediately. Every failure is reported to a callback, so it gets logged.
- **Why:** free tiers have transient failures (timeouts, 429/503) worth retrying. Retrying a wrong key or a used-up daily quota only wastes time. `QuotaExceeded` lets keyframe generation stop cleanly and resume from cache the next day.

## D-20 Status lifecycle enforced in code

- **Chose:** `draft → generated → approved | needs_redo`. You can't approve something never generated, `redo` on a draft explains that it will be generated anyway, and typos get suggestions ("Did you mean S03?"). Every change is saved through `storyboard.save()`, so it is validated and backed up.
- **Why:** status is the human-in-the-loop part of the studio. It has to be hard to put into a state that doesn't make sense.

## D-21 Provider registry with automatic mock fallback

- **Chose:** modules register implementations with `@register(stage, mode)`. `choose()` reads the mode from the storyboard and, if real mode lacks a key, falls back to mock with a message naming the missing key and the setup command.
- **Why:** the film must always assemble, even on a fresh clone with no keys. Asking for real and silently getting mock would be confusing, so the status table marks fallbacks with `*` and explains them.

## D-22 Storyboard history lives beside the storyboard it backs up

- **Chose:** `save()` writes backups to `<storyboard folder>/storyboard_history/`.
- **Why:** found by a test (see F-02). A storyboard saved elsewhere (a test copy, an alternate-language version) must never write into the main project's history.

## Known limit (to tighten later)

`status` currently finds assets by file name prefix (any `S03_16x9_*.png`). Once keyframes and narration exist (steps 6 and 8), each module will also confirm the hash matches the *current* inputs, so a stale file from an old prompt isn't reported as present.

## D-23 Provider facts live in a catalog file, not in code

- **Chose:** `providers_catalog.json` lists, for each category (text, TTS, image, GPU, model downloads, local), the default free provider and any alternatives, with signup/key/docs links, env variable names, 2–3 setup steps, a free-tier note and a cheap test call. Alternatives are marked "verify availability" and aren't wired in.
- **Considered:** hard-coding provider details in Python.
- **Why:** free AI offerings change month to month. Updating a link, a limit or a test endpoint is a one-line data edit, with no code change or redeploy. The same file feeds the terminal wizard, the `keys` table, the fallback messages and, later, the Gradio Setup tab.

## D-24 A key is saved only after a test call accepts it

- **Chose:** `setup` asks for each key, runs a free read-only call (list models, verify token, who-am-I), and writes to `.env` only on success. Keys go in request headers or basic auth, never in URLs. Shared keys are asked for once (one Gemini key unlocks both Director and narration). `write_env` replaces or adds lines without touching anything else in the file, writes atomically, and refuses to write if `.env` isn't in `.gitignore`.
- **Why:** a wrong key found during the setup wizard costs seconds. Found halfway through generating 40 keyframes, it costs a whole run. Keys in URLs end up in logs and error messages; headers don't.

## D-25 Keys are never printed, even partially

- **Chose:** no masked previews like `AIza...x7Q`. The wizard and tables say only "set" or "MISSING". Provider error messages are scrubbed of key values before being shown.
- **Why:** the safest key display is none. Terminals get screen-shared and recorded, which matters for the walkthrough video.

## D-26 Fallback messages say exactly how to unlock real mode

- **Chose:** when a stage is set to real without its key, the message names the missing variable, the URL to get it, and the setup command. For the mixer, it checks FFmpeg is installed and gives the install command.
- **Why:** "running in mock mode" alone leaves the user stuck. The message is the documentation, at the moment they need it.

## D-27 Honest about terminals that can't hide input

- **Chose:** use hidden input (`getpass`) when the terminal is a real console. In Git Bash (mintty), where Python can't control echo, say so and suggest PowerShell or `winpty`, rather than hanging or pretending input is hidden.
- **Why:** `getpass` can freeze or silently echo under mintty. Telling the user is better than both.

## D-28 Link checks are a command, with results recorded

- **Chose:** `keys --check-links` GETs every catalog URL and stores the status code and date in the catalog. Sites that block bots are recorded as such, not as broken.
- **Why:** the challenge asks that setup instructions work. Recording the check makes "all links resolved on date X" a fact in the repo, not a claim.

## D-29 The Director proposes; the human decides

- **Chose:** every Director run follows the same path: ask the model, parse, validate against the schema and film rules, show a diff, save only on an exact `yes`. The old version always goes to history first.
- **Considered:** letting the agent write `storyboard.json` directly.
- **Why:** the storyboard drives every paid or quota-limited call after it. An AI edit that breaks timing or adds an invented fact to a real memory must be impossible to apply by accident. Typing `yes` is a small cost for that guarantee.

## D-30 Story integrity is enforced in three layers

- **Chose:** (1) the system prompt forbids adding facts to `memory` shots and tells the model to ask instead, with a `questions` field in the reply format; (2) the diff flags every change to a memory shot with "check no facts were added"; (3) the human approves.
- **Why:** a prompt alone can't guarantee a model won't invent details. The author's real story is the one thing in the film that must not be fabricated, so the code makes those changes impossible to miss, and the model has a legitimate way to say "I need more information" instead of guessing.

## D-31 A readable diff that matches shots by id

- **Chose:** the diff compares shots and characters by `id`, prints `~ S07.narration.text` with was/now values, and reports added or removed shots and reordering separately.
- **Considered:** a plain text diff of the JSON.
- **Why:** a text diff turns one inserted shot into twenty changed blocks. Matching by id shows what a director would say: "you added S02b".

## D-32 One repair attempt when the model's reply is invalid

- **Chose:** if the reply isn't valid JSON or fails validation, the exact problems are sent back once in the same conversation. If the second reply also fails, nothing is saved and the problems are shown.
- **Why:** most model formatting slips are fixed by showing the error, but unlimited loops burn free-tier quota. One retry is the cheap middle ground.

## D-33 Gemini over plain REST, JSON mode on

- **Chose:** `requests` to `models/{model}:generateContent` with `responseMimeType: application/json`, the key in the `x-goog-api-key` header, and the model id and temperature taken from `storyboard.json`. 400/401/403/404 are permanent (no retry); 429/5xx and network errors are retried with backoff. Every attempt is logged.
- **Considered:** the `google-genai` SDK.
- **Why:** one fewer dependency on brand-new Python 3.14, a request we can fully see and test, and the same header-auth pattern as the key test in step 3b. JSON mode makes the model return parseable output far more reliably.

## Pending: real-mode check of the Director

The real Gemini path is covered by tests with a faked API (diff, yes/no, repair, retries, bad key). It has not yet run against the live API, because no key is set on this machine. Keys will be added through the Studio UI later. The first live `direct --edit` should be logged in EXPERIMENTS.md.

## D-34 Find local tools robustly instead of trusting PATH

- **Chose:** one helper, `tools.which()`, used for FFmpeg everywhere: explicit `FFMPEG_BINARY` override, then PATH, then on Windows the registry's saved PATH and winget's install folder.
- **Why:** "installed but not found" is the most common Windows setup failure (see F-05), and it would otherwise block the whole mixer. The override also lets anyone point the studio at a specific FFmpeg build.

## D-35 Optional providers never show as failures

- **Chose:** an optional provider with no key shows "optional, not set" and isn't listed under "To unlock real mode".
- **Why:** a red FAIL on something the user doesn't need teaches them to ignore red FAILs.

## D-36 FLUX.2 klein instead of FLUX.1 schnell for every image

- **Chose:** `@cf/black-forest-labs/flux-2-klein-4b` for both character sheets and keyframes, set in `storyboard.json`.
- **Considered:** FLUX.1 schnell, the plan's fallback.
- **Why:** the Cloudflare docs (checked 2026-11-25) show schnell takes a prompt only, with no size and no reference images. FLUX.2 klein takes multipart input with reference images and supports image editing. Conditioning every keyframe on R1–R4 is our main tool for keeping the same faces across 20 shots, so the model choice follows from the consistency requirement. The provider still supports schnell (JSON mode, prompt capped at 2,048 characters, steps capped at 8) if anyone switches back.

## D-37 One image provider shared by Characters and Scenes

- **Chose:** `pipeline/core/imagegen.py` holds the mock and Cloudflare image providers, registered for both the `characters` and `keyframes` stages.
- **Why:** both stages make the same kind of call. Sharing the provider (code) doesn't break the "modules only share data through storyboard.json and outputs/" rule. That rule is about state, and each module still reads and writes only through the contract. Reference images are downscaled to 512 px before upload to keep requests small.

## D-38 The storyboard records which image is each character's reference

- **Chose:** importing points `reference` at `references/R1_adult.png`. Generating points it at `outputs/characters/R1_<hash>.png`. Either way `reference_hash` holds the image's SHA-256. An approved reference can't be overwritten without `--force` or `redo`. Validation refuses a `generated` or `approved` character whose image is missing.
- **Why:** keyframes (step 8) hash the reference image into their cache key, so swapping a face automatically marks every keyframe that used it for regeneration, and only those. Protecting approved references stops an accidental rerun from replacing a face you already signed off on.

## D-39 Mock images show their prompt

- **Chose:** mock placeholders are grey images of the right size, labeled with what they stand for and the full prompt printed on them.
- **Why:** you can review composition and prompt wording for every shot before spending any free quota, and the rest of the pipeline (Ken Burns, assembly) gets correctly sized inputs.

## D-40 Provenance written as we go

- **Chose:** every import or generation adds or updates one line per character under "Reference image provenance" in ETHICS.md: path, hash, how it was made, date. Imported images get a "SOURCE AND TERMS: fill in" marker for the author.
- **Why:** the challenge requires stating where R1–R4 came from and under what terms. Recording it at the moment the image enters the project is the only reliable way.

## Resolved: live check of Cloudflare FLUX.2 (2026-11-25, see EXPERIMENTS E-01)

The multipart field names (`prompt`, `width`, `height`, `seed`, `input_image_0..3`) come from Cloudflare's FLUX.2 examples. The model page doesn't list them. They're covered by tests with a faked API, and get verified on the first live call once a Cloudflare key is added.

## D-41 The author's own reference images, stored unconverted

- **Chose:** R1–R4 are the author's own character sheets, stored as the original JPGs in `references/` (`R1_adult.jpg` and so on), with `reference` paths updated in storyboard.json and imported as approved.
- **Why:** converting to PNG would change the bytes and make the recorded hash describe a different file than the author supplied. Provenance stays exact.

## D-42 Narration through Gemini's Interactions API, voice and style as data

- **Chose:** `POST /v1beta/interactions` with `gemini-3.8-flash-tts`, the style ("calm, warm, slow, like someone remembering, not performing") as a `speech_metadata` annotation, and a prebuilt voice, all set in `providers.narration`.
- **Why:** the docs (2026-11-25) moved TTS to this endpoint, which returns a complete WAV (24 kHz mono). The model supports Amharic, so the language decision is only about who writes the Amharic text.

## D-43 The narration manifest is the hand-off between Audio and the Mixer

- **Chose:** `outputs/narration/manifest.json` lists every line with its start, its **measured** duration, its current file and any overrun. It is written from a `plan()` that computes expected file names without generating anything. Subtitles and the radio cut (and later the Mixer) read the manifest, not narration code.
- **Why:** modules exchange data only through storyboard.json and outputs/. Real durations differ from estimates (E-03), so downstream timing must use measured values. A manifest that never triggers generation can't spend quota by accident.

## D-44 The studio never translates the real memory

- **Chose:** narration text is written in English. If `language` is another language (e.g. `am`), each line needs `narration.translations.<lang>` from the author; otherwise narration stops and says which line is missing.
- **Why:** a machine translation of a real memory is an invented wording of real events. The author decides the words.

## D-45 Subtitles from real timings, never overlapping

- **Chose:** at most 2 lines of 40 characters per cue; long lines split at sentence or comma breaks with time shared by length; a 0.4 s hold after the voice ends; cues compressed when a line overruns the next.
- **Why:** readable on a phone in 9:16, and always valid SRT even when the timeline has a problem. The overrun itself is reported by `narration` for the author to fix.

## D-46 Radio cut in three passes

- **Chose:** (1) mix the sound once: a placeholder tone whose level follows `music_cues`, plus narration at its start times, in stereo; (2) per ratio, a black picture plus that mix, H.264/AAC 24 fps; (3) add the SRT as a soft `mov_text` track by stream copy.
- **Why:** the sound is mixed once and shared by both ratios; each pass is simple enough to debug alone, which mattered in F-10; the Mixer can reuse the structure with real pictures.

## D-47 Respect the server's rate-limit wait

- **Chose:** on HTTP 429 with a per-minute limit, wait as long as the server asks (Retry-After or "retry in Ns", capped at 90 s). A daily quota stops immediately. Retries never switch keys or accounts.
- **Why:** the legitimate way to live within free-tier limits (F-11). With caching, a rerun only requests what is missing.

## D-48 Studio UI brought forward, built on the same functions

- **Chose:** `app.py`, a Gradio 6 app (PLAN.md step 13) built now, after step 6, because the author drives generation by clicking. Tabs: Setup, Story, Characters, Narration & radio cut, Status & log; Music, Scenes and Film say which step brings them. Every button calls the same pipeline functions as the CLI.
- **Considered:** waiting until step 13; a separate web backend.
- **Why:** the importable-logic rule (D-08) made this cheap, with no duplicated logic, so the UI and the terminal can't disagree. Building it early means each later step adds its tab as it's built.

## D-49 The UI is local-only and key-safe

- **Chose:** binds to 127.0.0.1, `share=False`, one job at a time (`default_concurrency_limit=1`). Only `outputs/` and `references/` are served as files; `.env` returns 403 (checked). Key fields are password boxes, cleared after every attempt; a key is saved only after its test call passes; error messages are scrubbed of key values.
- **Why:** the Setup tab writes real keys to disk, so the page must never be reachable from outside the machine or able to serve `.env`. One job at a time because stages write shared files (storyboard, manifest).

## D-50 A custom Studio app replaces the Gradio prototype

- **Chose:** the author picked direction A ("Edit Bay": dark, editor-style, sidebar with progress, shot inspector, bottom timeline) mixed with C ("Timeline First": picture, voice, music and subtitle tracks across the whole 85 s, plus a script view). Built as a FastAPI JSON API (`pipeline/web/server.py`) and a hand-written HTML/CSS/JS page (`web/`). No Node or build step: `python app.py` runs it. The Gradio version (D-48) is removed, and so is its heavy dependency.
- **Considered:** restyling Gradio (it controls most layout, so it can't reach a product-quality design); React with a build step (adds Node to the toolchain for little gain at this size).
- **Why:** the UI is what people see in the demo, so it should look like a film tool. Every endpoint still calls the same pipeline functions as the CLI (D-08), so the design changed without touching any stage logic. Designs compared on a canvas: three directions over the same real project data.

## D-51 Web app safety rules (replacing D-49 for the new app)

- **Chose:** binds to 127.0.0.1 only; no CORS; `/files` serves only `outputs/` and `references/` (`.env`, `../.env`, code and storyboard return 404: tested); key values are accepted, tested and written to `.env` but never returned, and the page clears key fields immediately after sending; one mutating job at a time (a lock); user-fixable errors return HTTP 400 with the message, anything else 500, both scrubbed of key values; the launcher checks the port first and explains what to do if it's taken.

## D-52 Music: three ACE-Step candidates on Kaggle, chosen by ear

- **Chose:** ACE-Step 1.5 (MIT licence; docs checked 2026-11-25), the 2B turbo model (8 steps) with the 0.6B planner, on a Kaggle T4. Three candidates that differ only in seed (7001–7003); caption from the storyboard; `instrumental=True`; BPM and duration as metadata, not in the caption (as CLAUDE.md asked). The author picks one with `music --choose N --reason "..."` or in the Studio; the pick goes into `providers.music.params.chosen` and an EXPERIMENTS.md entry is written automatically.
- **Why:** taste can't be automated, but it can be recorded. One variable (the seed) keeps the comparison fair. Under 4 GB of VRAM fits a free GPU easily.

## D-53 The Kaggle notebook is generated from the pipeline's own code

- **Chose:** `notebooks/build_notebooks.py` writes `ace_step_music.ipynb`, copying the real hash and input functions in with `inspect.getsource`. Two tests guard it: the committed notebook must equal a fresh build, and the notebook's hash cell, executed, must give the same hash as the pipeline.
- **Considered:** hand-copying the hash code into the notebook.
- **Why:** the hand-off only works if the notebook names files with exactly the local hash. A hand copy drifts silently the first time someone changes the inputs; generation plus a test makes drift a failing build.

## D-54 merge-kaggle: copy only what looks like pipeline output, merge logs once

- **Chose:** accepts a folder or zip; copies only files whose names match pipeline naming (`music_<hash>_c<n>_s<seed>.*`, and shot clips for step 9) into their output folders; appends the notebook's `runs.jsonl` lines, skipping ones already merged; refuses zip entries with `..` or absolute paths.
- **Why:** downloads contain other files, and imports get repeated. Idempotent merging keeps COSTS (GPU minutes) honest, and the zip-slip check stops a crafted archive writing outside the project.

## D-55 Mock music and the radio cut

- **Chose:** mock candidates are quiet chord beds (A, G, F major) of full film length, named `mock_music_<hash>_...` so a real file with the same hash always wins. The radio cut uses the chosen score (real or mock) at per-cue levels (silent until 0:18, near silence for the discovery), falling back to the test tone when nothing is chosen.
- **Why:** the whole flow (choose, hear it under the voice, change your mind) works before any GPU is touched.

## Pending: first live Kaggle run

The notebook's code cells compile and its hash matches the pipeline, but ACE-Step itself hasn't been run yet (it needs a Kaggle account with phone verification for GPU). On the first run, check: the install on Kaggle's Python, `thinking=False` with explicit BPM and duration, and the output length (should be 85 s). Log the result as an experiment.

## D-56 Mandatory: no music under the narration

- **Chose (the author's rule, 2026-11-25):** while any narration line plays, the score is silent. Each line gets a mute window from 0.15 s before to 0.15 s after it, with 0.4 s linear fades; windows closer than two fades are merged so the music doesn't bob up between sentences. One implementation (`music.voice_windows`, `music.voice_gate_expr`) is used by every mix: the radio cut now, the final film in step 10. It's not a setting.
- **Considered:** CLAUDE.md's original plan, sidechain ducking (music quieter, not silent, under the voice).
- **Why:** the author wants the voice alone when it speaks. Making it code, not a mixing preference, means no later change can quietly break it. It's tested on rendered audio: below −85 dB inside every line, audible in the gaps.
- **Consequence:** with real line lengths the score plays mainly at 0:18–0:25, 0:35–0:37, 0:50–0:59 (near silence by design) and 1:02–1:25. The Studio timeline draws the mute windows on the music track.

## D-57 Music generation from the Studio: two routes checked

- **Found:** the official ACE-Step 1.5 Hugging Face Space works through its API (`/generation_wrapper`, about 50 positional parameters, mostly unnamed) and answers in about 10 s, but it runs on shared ZeroGPU. Each song reserves 180 s of GPU, and the anonymous daily allowance is about 180 s (`You have exceeded your ZeroGPU quota (180s requested vs. 178s left)`), so roughly one song a day without a token. A free Hugging Face token raises it, still to a handful a day.
- **The other route:** Kaggle (about 30 GPU hours a week) through its API: slower per run (install and model download each time), but enough for many candidates.
- **Decision:** pending the author's choice of route.

## D-58 Music library: several sources, one choice, with a cut

- **Chose:** every track, whatever its source, sits in one library (`outputs/music/library.json` plus generated candidates found by hash): **Kaggle** (ACE-Step on a free T4, via the notebook), **Hugging Face** (ACE-Step on the official Space: type a prompt in the Studio, about 10 s per track, small free daily GPU allowance), **import** (a track the author may use, with title, artist, link and licence), and **mock**. The author chooses one track and where it starts (`start_at_s`, the cut); the choice, reason and credit go into `providers.music.params` and an EXPERIMENTS.md entry.
- **Why:** quick prompt trials on one source, plentiful GPU on another, and human-made music when it fits better. The film and the credits only care about which track is chosen.

## D-59 No downloading from YouTube videos; licensed tracks are imported with credit

- **Chose:** the studio does not download audio from YouTube videos. Tracks from the YouTube Audio Library (which YouTube provides for creators to download and use), Pixabay Music, Free Music Archive or the author's own work are imported as files, with a required licence choice, and credited in the end card.
- **Considered:** a YouTube URL downloader (yt-dlp), as first suggested.
- **Why:** downloading from YouTube videos breaks YouTube's terms, and most music there isn't licensed for reuse; a credit line doesn't make it legal. The import route gives the same result for music that may actually be used.

## D-60 Credits and disclosure derived from what the film uses

- **Chose:** `pipeline/mixer/credits.py` writes the disclosure from the real sources ("AI-generated images, video, voice and music", without "and music" when the chosen score is imported) and adds a credit line for an imported track ("Music: "Title" by Artist · licence · link"). The author can't delete the disclosure line in the end-card editor; its text is set by the studio.
- **Why:** the disclosure is a public claim about the film, so it must be true by construction, not by remembering to edit it.

## D-61 The author edits language, lines and the end card directly

- **Chose:** the Studio's Sound page sets the narration and subtitle languages (English and Amharic offered) and edits each line's words, its translation and its start time; the Film page edits end-card lines and times. These are the author's own edits, applied directly (unlike the Director, which proposes), but still validated and versioned through `storyboard.save()`.
- **Why:** the author writes the Amharic, so the tool must make that easy, and must never write it for them (D-44).

## Pending: first real Hugging Face track

The Space's generate endpoint is reached by position (about 50 unnamed parameters, mapped by type and default on 2026-11-25). The first test call returned an error status that couldn't be read (the console couldn't print its emoji), and the second hit the anonymous daily GPU limit. With a Hugging Face token, the first real generation will confirm the mapping. If the Space changes its interface, this source breaks; Kaggle and import don't depend on it.

## D-62 Keyframe prompts are assembled by one function

- **Chose:** `pipeline/scenes/keyframes.py: build_prompt()` makes every keyframe prompt the same way: the shot's picture prompt, its camera line, one block per character ("Adult protagonist (description), as in reference image 1"), the style block chosen by timeline (present or flashback), then the global constraints. No prompt is hand-written per shot.
- **Why:** consistency across 19 shots comes from repeating the same character text and style text word for word. Numbering the characters ("reference image 1, 2") tells the model which uploaded image belongs to which person when a shot has two.

## D-63 Draft sizes first, both ratios generated separately

- **Chose:** draft keyframes at 576×1024 (9:16) and 1024×576 (16:9); finals at 1088×1920 / 1920×1088 by setting `providers.keyframes.params.draft` to false. Sizes can be overridden in `params.sizes`. Each ratio is its own call with the same seed, never a crop of the other.
- **Why:** drafts are cheap enough to review all 38 frames in one day's free allowance; only approved frames need the expensive size. The brief says don't crop, because a 16:9 crop of a 9:16 frame loses the composition.

## D-64 Send one panel of each reference sheet, not the whole sheet

- **Chose:** an optional `reference_crop` per character in storyboard.json ([left, top, right, bottom] as fractions). All four are set to the first, front-facing panel ([0, 0, 0.3333, 1]). The crop is part of the keyframe's input hash.
- **Considered:** sending the full sheet (what E-01 did), or cutting new single-panel files into `references/`.
- **Why:** each sheet holds three views side by side, and the model treated them as three people: in S03 the mother appeared three times (E-04). A crop in the contract keeps the author's original files untouched, is visible and editable, and changing it regenerates exactly the shots that use that character.
- **Limit:** one crop per character. R4's front panel shows the family standing; S04b (children on the doorstep) might match better with panel 2 and S07 (parents at the door) with panel 3. If those frames come out wrong, the next step is a per-shot override.

## D-65 A used-up daily allowance stops the run cleanly

- **Chose:** when Cloudflare reports the free daily neurons are spent, `keyframes` stops, saves the storyboard and manifest, reports how many frames are still to make and exits 0. Running the same command after the reset continues from the cache.
- **Why:** a quota is expected, not an error, on a free tier. Nothing finished is lost and nothing is retried pointlessly.

## D-66 Every shot always gets a clip: Wan, else Ken Burns, else placeholder

- **Chose:** `python -m pipeline shots` picks the best source per shot and ratio: a merged Wan 2.2 clip (WAN shots only, and only if its hash matches the current keyframe), else a Ken Burns move over the current keyframe, else a Ken Burns move over a grey labelled still. Every clip is normalised to the film size (1080×1920 / 1920×1080), 24 fps, the shot's exact length and no audio. A Wan clip shorter than its shot holds its last frame; one with a different shape is filled and cropped, never stretched.
- **Why:** the film must always assemble (CLAUDE.md). Normalising here means the Mixer only joins equal clips. `status` and the Studio show which source each clip uses.

## D-67 Wan clips are hashed by the keyframe they started from

- **Chose:** the Wan clip name hashes the keyframe image's content, the motion prompt (plus a fixed style suffix), seed, model, size, frame count, steps and guidance (`pipeline/scenes/motion.py`). The Kaggle notebook copies those functions verbatim (`notebooks/build_notebooks.py`), and a test runs the notebook's own cells against an unpacked hand-off zip and checks it names the same 10 files.
- **Why:** if a keyframe is remade, its old Wan clip silently stops matching and the shot falls back to Ken Burns, instead of a clip of the wrong picture appearing in the film.

## D-68 Kaggle hand-off: one zip in, one zip out

- **Chose:** `python -m pipeline shots --kaggle-pack` writes `outputs/tmp/wan_input.zip` (storyboard.json, keyframe manifest, the 10 keyframes of the 5 WAN shots). Upload it as a Kaggle dataset, run `notebooks/wan_shots.ipynb` on a free T4, download `twenty_birr_shots.zip`, and `merge-kaggle` puts the clips into `outputs/shots/wan/`. The notebook works in the priority order (S01a, S03, S09, S02, S13a), saves after every clip, and stops starting new ones after 8.5 hours.
- **Considered:** the official Wan 2.2 5B Hugging Face Space (needs login; its free GPU allowance is minutes a day, F-19), and pushing the notebook with the Kaggle API (needs the user's Kaggle key; can be added later on top of the same zip).
- **Why:** Kaggle's free T4 time (about 30 h a week) is the only free GPU big enough for several clips. Raw Wan clips sit in their own folder so they are never mistaken for finished clips.

## D-69 Wan on a T4: float16 transformer, float32 VAE, CPU offload

- **Chose:** diffusers `WanImageToVideoPipeline` from `Wan-AI/Wan2.2-TI2V-5B-Diffusers`, transformer in float16 (a T4 has no bfloat16), VAE in float32 (diffusers' advice for decoding), `enable_model_cpu_offload()`, 480p (832×480 / 480×832), 30 steps, guidance 5.0, 24 fps, up to 121 frames (5 s). Blank or NaN output is logged as an error and not saved.
- **Why:** the official repo says the 5B model needs a 24 GB GPU; CPU offload is the documented way to fit less. The settings live in `providers.motion.params` (defaults in code), so they can change without touching the notebook.

## Pending: first live Wan run on Kaggle

The notebook is generated and its hashing is tested, but it has not run on Kaggle yet (the account needs phone verification and the user's key). Unknowns: whether `WanImageToVideoPipeline` loads the 5B repo as-is (the model card only shows text-to-video), float16 stability, and minutes per clip on a T4. Until then all five WAN shots use Ken Burns.

## D-70 The Mixer reads manifests, never other modules' internals

- **Chose:** `pipeline/mixer/assemble.py` builds the film from `storyboard.json` plus three files other stages write: `outputs/shots/manifest.json` (clip per shot and ratio), `outputs/narration/manifest.json` (lines with real durations) and the chosen score. If a clip is missing it uses a grey placeholder; a missing voice line is left out; with no chosen score there is no music. Each case prints a warning, and the film still comes out at exactly 85 s.
- **Why:** the contract rule (storyboard + outputs only) and "the film must always assemble".

## D-71 The voice gate replaces sidechain ducking in the final mix

- **Chose:** the final mix uses the same rule as the radio cut (D-56): the score is silent under every narration line, with 0.4 s fades, at the music-cue levels elsewhere. No `sidechaincompress`.
- **Considered:** PLAN.md's sidechain ducking (threshold 0.02, ratio 6, 300/1500 ms).
- **Why:** the author made "no music under the narration" mandatory. Ducking only lowers the music, so running both adds nothing. The ducking settings stay in storyboard.json for reference.

## D-72 Dissolves hold the outgoing frame, so no shot moves in time

- **Chose:** for a `dissolve` shot (S04b, S11) the previous clip's last frame is held for the dissolve length (at most 0.8 s, at most half of either shot), and `xfade` starts exactly at the incoming shot's storyboard start time. Cuts use `concat`; `fade_in` fades from black.
- **Why:** a plain `xfade` overlaps two clips and shortens the film by the overlap, so every later shot (and its narration, subtitles and music cue) would drift earlier. A test checks every dissolve offset equals the shot's start.

## D-73 Subtitles and end card drawn as images, not with libass

- **Chose:** each subtitle cue and end-card line is drawn by Pillow as a transparent PNG (white text, soft shadow for subtitles) and overlaid for its time with short alpha fades. Font: Segoe UI / Arial / DejaVu for Latin; Ebrima / Nyala / Noto Sans Ethiopic when the text has Ethiopic letters. Subtitles sit 7.5% above the bottom in 16:9 and 20% in 9:16 (clear of phone app controls), wrapped by measured width to 86% of the frame.
- **Considered:** FFmpeg `subtitles` (libass) and `drawtext`.
- **Why:** those need fontconfig to find a font and Windows paths escaped inside the filter string, and whether Amharic renders depends on the system. Images look the same everywhere, and the font choice is explicit and testable.

## D-74 Two-pass loudness on the mix, once for both ratios

- **Chose:** the sound is mixed once (cached in `outputs/tmp/mix_<hash>.wav`), measured with `loudnorm` (pass 1), then normalised linearly to -14 LUFS / -1 dBTP / LRA 11 (pass 2). Both exports use the same audio. H.264 (crf 18) + AAC 192 kb/s, 24 fps, `+faststart`.
- **Why:** -14 LUFS is what streaming platforms normalise to. Two-pass linear normalisation keeps the quiet, sparse dynamics this film needs instead of compressing them.

## D-75 Present and flashback grades in the Mixer

- **Chose:** present: contrast 1.04, saturation 1.05, slightly warm. Flashback: contrast 0.93, saturation 0.78, warmer balance, fine moving grain (`noise=alls=5:allf=t`). Applied per clip by timeline.
- **Why:** CLAUDE.md's style blocks ask for a warmer, desaturated, softer flashback. Grading in the Mixer (not in the keyframe prompt alone) makes every memory shot match, whatever the image model did.

## D-76 One master image per shot; both ratios are crops of it (replaces D-63)

- **Chose (the author's request, 2026-11-25):** each shot gets one square master from the image model (1024 px draft, 1536 px final), saved in `outputs/keyframes/masters/`. The 9:16 keyframe is a full-height column of it (576×1024) and the 16:9 keyframe a full-width band (1024×576). The column is centred; the band sits a little above centre (42%), because heads are in the upper part of a square frame and a centred band cut them off in the first pass. A shot can move either crop with `framing` (new optional field, 0–1). CLAUDE.md section 5 and the film-studio skill now say this.
- **Considered:** D-63's two separate generations (same prompt and seed). The author saw that the two versions showed different people and places: a seed fixes the starting noise, and noise of a different shape gives a different picture. Also considered: generating 16:9 and re-drawing it as 9:16 with the image as a reference (similar but never identical), and outpainting.
- **Why:** both films must tell the same story with the same picture. Cropping is exact, free and instant. One model call per shot instead of two also halves image quota use (19 calls for the whole film).
- **Cost:** crops lose part of the frame, so the composition has to work in the centre (already a global constraint). Full-body standing shots (a reference-image problem, F-21) still lose feet in 16:9.

## D-77 Amharic narration with Addis AI; English subtitles

- **Chose (the author's request, 2026-11-25):** when `language` is `am` (also `om`, `ti`), real narration uses Addis AI's "Addis Voices 2" (`POST https://api.addisassistant.com/api/v1/voice/generations`, header `x-api-key`, voice `am-hamen`, `wav_44100`); the reply's signed `audio_url` is downloaded at once, and anything that isn't WAV is converted with FFmpeg. English stays on Gemini TTS. `subtitle_language` stays `en`, so the burned-in subtitles are the English lines, timed to the Amharic voice. Engine and voice are part of each line's hash, so switching language never reuses the other language's file. Settings can be overridden in `providers.narration.params.addis` (voice per language, `speed`).
- **Why:** Gemini's Amharic voice was a fallback; Addis AI is built for Ethiopian languages. Its free signup credit (about $3) covers this film many times (5 ETB per generated minute; the narration is under a minute). A `client_request_id` derived from voice and text makes a retried request idempotent, so it isn't billed twice.
- **Still the author's job:** the Amharic words. The studio doesn't translate the real story (D-44); `narration.generate` stops and names the lines that still need Amharic text.
- **Without the key:** mock voices, with a message naming `ADDIS_API_KEY` and where to get it. Setup has a new optional "Amharic narration (Addis AI)" card that tests the key against the Amharic voice list.

## D-78 GPU work runs on the user's Kaggle account, started from the studio

- **Chose:** `pipeline/core/kaggle_runner.py` drives the official `kaggle` tool with the user's own keys: it uploads a flat dataset `<user>/twenty-birr-inputs` (storyboard.json, keyframe manifest, the 10 WAN keyframes), pushes `notebooks/wan_shots.ipynb` or `ace_step_music.ipynb` as a private notebook on **GPU T4 ×2** with internet on, polls its status, downloads only `.mp4`/`.flac`/`.wav`/`runs.jsonl` from its output, and merges them (`merge-kaggle`). CLI: `python -m pipeline kaggle send|check|fetch|run wan|music`. Studio: "Make Wan clips on Kaggle" / "Check Kaggle" (Scenes) and "Run on my Kaggle" / "Check Kaggle" (Music); sending returns at once, checking merges when the run is complete.
- **Considered:** Hugging Face Spaces for Wan. The official Wan 2.2 5B Space needs a login, and free ZeroGPU time is a few minutes a day (F-19), not enough for 10 clips. Hugging Face stays the quick route for music (one track at a time). Hugging Face Inference Providers have no free credits for free accounts (checked 2026-11-25), and no free Google TPU route fits these PyTorch notebooks.
- **Why:** Kaggle's free GPU hours are the only free GPU big enough for Wan 2.2. Sending and checking separately keeps the Studio responsive during an hour-long run, and downloading only the result files avoids pulling the cloned model repositories.
- **Needs:** KAGGLE_USERNAME + KAGGLE_KEY (from kaggle.json) or KAGGLE_API_TOKEN, and a phone-verified Kaggle account (GPU and internet). The `kaggle` 2.2.5 package needs `six` but doesn't declare it, so requirements.txt lists both.

## D-80 The studio drafts translations; the author reviews them (replaces part of D-44)

- **Chose (the author's request, 2026-11-25):** `python -m pipeline translate --to am` sends all narration lines in one request to the Director's model (Gemini) with a fixed brief: natural spoken Amharic in Ge'ez script, first person, calm, the same meaning with nothing added or dropped (a true story), about the same spoken length. The lines go into `narration.translations.am`, and `narration.translation_source.am` records "machine: <model>, <date>". When the author edits a line on the Sound page, it becomes "author". The English text is never touched, so the subtitles stay as they were. If the model skips a line, nothing is saved.
- **Fallback:** the free tier often answers 503 "high demand" or 429. `providers.director.params.fallback_models` lists models tried in order (gemini-3.7-flash, gemini-3.6-flash). The first run on 2026-11-25 got 503s from 3.8 and 3.7 and translated with gemini-3.6-flash (runs.jsonl, stage `translate`).
- **Considered:** D-44's rule that the studio never writes the Amharic. The author now wants a draft to start from. The safeguard moves from "never translate" to "always mark a machine draft and keep the facts fixed in the brief".

## D-81 A new opening: the title lands on the palm close-up

- **Chose (the author asked for a better start than "Twenty birr."):** S01a (0:01, office) "Some evenings, everything you have fits in one hand."; S01b (0:05, the folded note in his palm) "That evening, it was twenty birr. Just enough to get home."
- **Why:** the old opening said the title before the audience had a reason to care. The new first line is a small riddle (what fits in one hand?) answered by the next shot, the palm with the note, so the title arrives as a reveal. Both lines belong to the present-day fiction, not the real memory, so changing them doesn't touch the facts in CLAUDE.md section 3. Timing is unchanged: the S01b line still starts at 0:05.

## D-82 Tone controls for Amharic, and one "Update film" button

- **Chose:** the Sound page shows Addis AI's live voice catalogue for the narration language (19 Amharic voices on 2026-11-25), grouped with the "Narration" voices first, each with a free sample and name, gender, style and tags. A pace slider (0.75–1.25) is applied by the studio with FFmpeg `atempo` after the voice is made (E-10). "Try it" voices one chosen line with the chosen voice and pace into `outputs/narration/auditions/` without touching the film; "Use for all lines" saves the voice (`providers.narration.params.addis.voices.am`) and pace (`params.tempo`), which changes every line's hash so they are re-voiced. The page warns that `am-hamen`, used so far, is a female voice while the narrator is a man.
- **And:** an **Update film** button on every page runs every stage in order (the same as `python -m pipeline film`); the cache means only what changed is remade. A badge says "Film up to date" or "Film out of date", by comparing each export's stored hash with what the current storyboard and assets would produce (about 0.5 s, nothing rendered).
- **Why:** the author asked to make changes in the Studio and have them flow into the whole film; tone in Addis AI comes from the voice, since its `speed` and style settings had no effect.

## D-83 Scene player with sound and subtitles; crop editor; the author's own pictures

- **Scene player (the author's request, 2026-11-25):** a shot's preview on the Scenes page plays its clip together with the narration that falls inside the shot and the subtitles drawn over it, in 16:9 or 9:16. The server sends, per shot, each overlapping voice line with its offset from the shot's start (negative when the line began in the previous shot) and each overlapping subtitle cue; the browser starts each line at the right moment and follows seeking and pausing. Nothing is rendered, so it shows edits at once.
- **Crop editor:** "Crop / my image" opens the shot's original (the generated square master, or the author's picture) with a fixed-ratio box for 9:16 and for 16:9. The author drags the box and can shrink it to 30% for a closer crop; "Apply" stores `framing.<ratio> = {x, y, scale}` and re-cuts that ratio, then re-renders that shot's clips only. The browser and `keyframes.crop_box_wh` use the same maths. The old single-number framing still gives the same boxes (tested), so no existing crop changed.
- **Own pictures:** the author can upload an image for any shot. It is stored as PNG named by its content (`outputs/keyframes/uploads/`), recorded in `shot.keyframe_image`, and used as the shot's original instead of a generated one; no image model is called. Any shape works: the boxes fit inside it. "Go back to the generated image" removes it.
- **Why:** automatic centre crops cut off heads and important parts of the frame. The author wants to see the whole original and choose the frame himself, for generated and his own images alike.

## D-84 Chosen takes for nine shots; a male narrator

- **Chose (2026-11-25, the author asked to carry on while travelling; every choice is reversible in the Studio):** the best re-prompted take for each problem shot (E-11) is now that shot's original, through the per-shot image feature (`keyframe_image`, D-83): S01b v1, S04a v2, S04b v5, S09 v2, S10b v2, S11 v3, S12a v1, S12c v2, S13b v1. These are generated images (FLUX.2 klein 4B, prompts and seeds in `outputs/candidates/`), not the author's photos. S04b needed two more rounds: "no adults" alone wasn't enough; stating "exactly three Ethiopian children" and sending only the children's panel of R4 worked. S11 needed a "tight close-up" retry.
- **Crops set by hand** where the default cut the subject: S09 16:9 down (keep the frash), S10b 16:9 up (keep his head), S11 16:9 up and 9:16 left (his face), S12a 9:16 left (keep the man giving the note), S13b 16:9 down (keep the shoes).
- **Voice:** Addis AI `am-yohanes-calm` (male, "Narration", "low-key, reflective") replaces `am-hamen`, which is listed as female while the narrator is a man. Yohanes is slower, so two lines start earlier to avoid overlap: S01a 1.0 → 0.6 s, S05 25.0 → 24.3 s (both inside their shots).
- **Why:** these were the open problems from E-05/F-21. The author reviews them on the review page and can swap any take, crop or voice in the Studio.

## D-85 The author adds, removes and rewrites narration lines in the Studio

- **Chose (the author's request, 2026-11-25):** the Sound page can **add a line** to any shot that has none (one line per shot, the storyboard's shape), at a start time the author picks (default 0.3 s into the shot), with optional own translation; **remove** a line (never the last one; the old storyboard stays in `storyboard_history/`); and **draft the translation of one line**, sent with the whole narration as context so the voice stays consistent. Editing the English of a line whose translation is a machine draft marks it "English changed: draft again"; the author's own translations are never flagged or replaced.
- **Also:** subtitles and the "runs into the next line" check now sort lines by start time, since an added line can start before an earlier shot's line ends.
- **Why:** the author wants to shape the narration himself, step by step, before doing the same for scenes. The memory part stays his real story: the studio doesn't write new lines, it only drafts translations of lines he writes.

## D-86 Hand-made pictures and Veo clips become the cut's assets

- **Decision:** the author generated 17 stills (Gemini app) and 3 clips (Veo) by hand; `python -m pipeline manual` copies them into `assets/manual/`, points each shot at its copy and approves it. A shot can now carry its own clip (`clip_file`, used before Wan or Ken Burns) and S11 a second picture (`dissolve_from_image`) for the young-to-present dissolve. Own pictures are always cropped, even on approved shots (free, no model call).
- **Why:** the hand-made images were closer to the story than the FLUX keyframes (F-21), and Veo gives real motion for the three WAN shots without a Kaggle GPU. Keeping them as storyboard fields, not overwritten keyframes, means the pipeline can still regenerate any shot.
- **Mapping:** the files were numbered in film order (part-1 = S01a still … part-17 = S13b), not as first listed; after the flag the author said to continue, so the corrected mapping is in `assets/manual/mapping.json`. S06, S12c and S13a have no hand-made picture and keep the pipeline's keyframes for now.

## D-87 Algieba narrator, the family named as strangers, and a film over 90 s

- **Voice:** the author chose Gemini's Algieba (smooth, warm, male) by ear over Enceladus and Charon, all reading N10 (EXPERIMENTS E-13). It runs on `gemini-3.8-flash-lite-tts`, which has its own free daily quota.
- **N07 text:** "a family opened their door" was heard as "my family". The author confirmed the family were strangers who lived there and didn't know the students, so N07 now reads "The next morning, a family who didn't even know us opened their door to the five of us." The fact is added to CLAUDE.md section 3.
- **Length:** in the first preview, lines overlapped and stills rushed past (1-2 s). With Algieba the lines need about 80 s of speech, so they can't fit in 85 s. The author chose to lengthen the film rather than speed up the voice or cut words. `python -m pipeline retime` rebuilds the timeline from the real line lengths. Each line gets 0.5 s of picture before it and 0.7 s after; no shot gets shorter, and a still lasts at least 3 s. The silences after the discovery keep their length. The film is about 115-120 s, **over the challenge's 60-90 s**. Validation now warns above 90 s and refuses above 180 s. This is a deliberate trade, recorded so reviewers see it.

## D-88 The vertical film shows the whole picture over a blurred fill

- **Decision:** `providers.mixer.params.vertical = "fit_blur"`. Each 9:16 clip is made from that shot's 16:9 clip: the whole picture fitted to the width, over a blurred, darkened, enlarged copy of itself. `"crop"` (the old centre crop) is still available.
- **Why:** E-14. Cropping lost the story in two-shots and wide shots: the mother's face in S12a, the host parents in S07, the man in S13a. The author compared four methods and chose fit+blur, which keeps every detail; subtitles sit in the blurred band below the picture, so they never cover a face.
- **How:** the shots stage plans the 16:9 clip first and builds the tall one from it, named by the wide clip's hash, so a change to the wide clip remakes the tall one. `assemble --draft NAME` now renders both shapes at 480p.

## D-89 Amharic versions of both cuts, translated and voiced by Addis AI

- **Decision:** two more cuts, `long_am` (109.8 s, natural pace) and `90s_am` (88.3 s, pace 1.1x), with Amharic narration and English subtitles. Addis AI translates (`python -m pipeline translate --to am`, now the default for am/om/ti when ADDIS_API_KEY is set; `--engine gemini` still works) and voices (`am-yohanes-calm`, the calm male voice used before). Same lines, same silences, same pictures; each cut is retimed from the Amharic voice lengths.
- **Why:** the author wants both languages. Gemini was overloaded (503s and timeouts) and Addis has a dedicated English-to-Amharic endpoint. The translation is line by line; if a "…" pause doesn't survive, the line is translated segment by segment so the pauses stay real. The translator is told the host family were strangers.
- **Review:** the Amharic is a machine draft (`translation_source: machine: addis-translate`). Spots for the author to check: N01 uses the formal "you" (ከእርስዎ); N08 "ምንም የሚተርፋቸው ነገር የለም" ("nothing to spare") is stronger than "little to spare".
- **Note:** Amharic speech is shorter than English (71 s vs 83 s), so the 90 s Amharic cut needs only a 1.1x pace (the English needs 1.25x).

## D-90 A vision critic reviews keyframes; the redo loop is opt-in

- **Decision:** `python -m pipeline critic` checks keyframes with a vision model against a checklist built in code from the storyboard and CLAUDE.md. `--judge-only` reviews the pictures the film uses; without it, each shot runs generate → judge → redo (max 3), writing only to `outputs/critic/`. The film is never changed automatically: the author chooses. Settings are in `providers.critic` (optional in the schema; defaults to the Director's Gemini).
- **Why:** E-15. As a reviewer it caught all 5 known problems and found new ones. As a loop with FLUX klein 4B it took the pass rate from 1/6 to 3/6 at 2.3x the images, but one of those passes was still wrong, and recurring faults (licence plates, studio backdrop) were not fixed.
- **Design choices:** (1) one question per rule rather than "is it good?" (adding a separate `setting` check caught the studio backdrops); (2) the pass is computed from the checks, a skipped check counts as failed; (3) fixes are written as positive phrases, because FLUX handles "clean-shaven face" better than "no beard"; (4) verdicts are cached by the image's content hash; (5) attempt 1 is the normal keyframe, so the baseline costs nothing extra; (6) no LangGraph: the loop sits inside one stage and is about 30 lines. A graph framework is worth it only when failures need to route across stages (e.g. back to the Director).
