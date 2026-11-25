# The 20 Birr Studio: Build Plan

Build the studio one step at a time. Paste one prompt into Claude Code, wait for it to finish and stop, run the "Done when" check yourself, commit, then move on. The `film-studio` skill makes Claude work this way, and every prompt starts with "Use the film-studio skill" to be sure it loads.

**Modules:** Director (story), Characters (reference sheets), Audio (narration, music, subtitles), Scenes (keyframes, moving shots), Mixer (the final edit).

**Rule:** everything runs in mock mode first, so the whole film assembles from placeholders before any quota is spent. Real models are switched on one module at a time.

| Phase | Steps | Result |
|---|---|---|
| 0. Foundation | 1–3b | Skeleton, contract, core engine, bring-your-own-key setup |
| 1. Director | 4 | Story agent that writes and edits the storyboard |
| 2. Characters | 5 | Reference sheets, approved and locked |
| 3. Audio | 6–7 | Narration, subtitles, radio cut, music |
| 4. Scenes | 8–9 | Keyframes and moving shots |
| 5. Mixer | 10 | The finished film, both aspect ratios |
| 6. Proof | 11–12 | Caching demo, costs, docs |
| 7. Studio UI (optional) | 13 | A Gradio app for other people |

---

## Phase 0: Foundation

### Step 1: Skeleton

```
Use the film-studio skill. Step 1 of PLAN.md.
Read CLAUDE.md, CHALLENGE.md and PLAN.md. Create the repository skeleton:
- the pipeline/ package with subpackages core, director, characters, audio, scenes, mixer, each with an empty __init__.py and a short docstring of its job
- pipeline/__main__.py with an argparse CLI that has placeholder subcommands: validate, status, approve, redo, smoke, direct, characters, narration, subtitles, radio-cut, music, keyframes, shots, merge-kaggle, assemble, film, costs
- folders: schema/, notebooks/, outputs/ (with keyframes, shots, narration, music, subtitles, characters, film, tmp), storyboard_history/, references/ (already has images, don't touch)
- README.md, ARCHITECTURE.md, DESIGN.md, EXPERIMENTS.md, FAILURES.md, COSTS.md, ETHICS.md with headings only
- .gitignore (.env, .venv, outputs/tmp/, __pycache__), .env.example (GEMINI_API_KEY, CF_ACCOUNT_ID, CF_API_TOKEN), requirements.txt
- a Makefile that mirrors the CLI, for Mac/Linux users
Don't write stage logic.
```

**Done when:** `python -m pipeline --help` lists every subcommand, and `git status` doesn't show `.env`.
**Commit:** `Skeleton: modules, CLI, docs`

### Step 2: The contract

```
Use the film-studio skill. Step 2 of PLAN.md.
Write schema/storyboard.schema.json and storyboard.json.
Top level: title, language, subtitle_language, duration_target_s, aspect_ratios, style_blocks (present, flashback, global_constraints), characters (R1–R4 with id, description block, reference image path, status), providers (per module: mode mock|real, model id, endpoint, params), music_cues, end_card.
Each shot: id, start_s, duration_s, timeline (present|memory), method (WAN|KB|EDIT), references, keyframe_prompt, motion_prompt, camera, ken_burns (direction, zoom), narration (text or null), transition_in, reason, seed, status.
Fill it from CLAUDE.md sections 4–8, every provider in mock mode.
Implement pipeline/core/storyboard.py (load, validate, save with a timestamped copy in storyboard_history/) and the validate command. Check that shot timings are continuous and the total is 60–90 seconds.
```

**Done when:** `python -m pipeline validate` passes. Delete a required field on purpose and confirm it fails with a clear message, then restore it.
**Commit:** `Contract: storyboard schema and validated storyboard`

### Step 3: Core engine

```
Use the film-studio skill. Step 3 of PLAN.md.
Build pipeline/core:
- cache.py: input-hash function and get-or-generate helper
- runlog.py: append-only runs.jsonl writer with the fields in the skill
- retry.py: retry with exponential backoff, 3 attempts
- config.py: .env loading
- status.py: status / approve ID / redo ID commands, and a status table (shot, status, keyframe, clip, narration present?)
- providers.py: a registry that returns the mock or real provider for each module from storyboard.json
Add tests in tests/ for cache hits and runlog lines.
```

**Done when:** the tests pass, and `python -m pipeline status` prints a table of all shots as `draft`.
**Commit:** `Core: cache, runlog, retry, status, providers`

### Step 3b: Bring-your-own-key setup

The studio never uses the author's keys. Each user brings their own free keys. The studio shows, for each category, which free providers work, links to sign up and get a key, and a place to paste it.

```
Use the film-studio skill. Step 3b of PLAN.md.
Build bring-your-own-key provider setup:
- providers_catalog.json: for each category (director/text, narration/TTS, characters+keyframes/image, motion/video GPU, music/GPU, mixer/local), list the free providers with: name, what it is used for, free-tier note, signup_url, key_url, the env variable names it needs, a short "how to get the key" in 2–3 steps, a cheap test call, and last_checked date. Start with: Google AI Studio for Gemini text + TTS (GEMINI_API_KEY); Cloudflare Workers AI for FLUX (CF_ACCOUNT_ID, CF_API_TOKEN); Kaggle for Wan 2.2 and ACE-Step GPU runs (KAGGLE_USERNAME, KAGGLE_KEY; phone verification needed for GPU); Hugging Face as optional (HF_TOKEN) for model downloads; FFmpeg as local, no key. Mark alternatives "verify availability" rather than guessing. Check every URL resolves and record the result.
- `python -m pipeline setup`: a terminal wizard that walks through each category, prints the provider, the link and the steps, asks the user to paste the key (hidden input), runs the test call, and on success writes it to the user's local .env. It shows a final table: category, provider, key found, test passed.
- `python -m pipeline keys`: shows that table again at any time, with links for anything missing.
- Any module without a working key falls back to mock mode, and says which key would unlock it and where to get it.
- Keys are never printed, never written to runs.jsonl (redact), never committed, and the repository ships with no keys at all.
```

**Done when:** on a clean clone with no `.env`, `python -m pipeline keys` lists every category with its links, `setup` saves and tests a key you paste, and `python -m pipeline film` still runs in mock mode without any keys.
**Commit:** `Bring-your-own-key provider setup`

---

## Phase 1: Director

### Step 4: The story agent

```
Use the film-studio skill. Step 4 of PLAN.md.
Build pipeline/director:
- `direct --edit "instruction"`: sends the current storyboard plus the instruction to Gemini (real mode) and asks for an updated storyboard as JSON. Validate it against the schema, show a readable diff (shots and fields that changed), and save it only after the user types yes. The previous version goes to storyboard_history/.
- `direct --new`: an interactive interview in the terminal (who is the story about, what happened, who is the audience, what should they feel) that drafts a new storyboard against the schema.
- System prompt rule: never invent facts about real events; ask the user instead. Mark memory shots as timeline "memory".
- Mock mode: returns the storyboard unchanged and logs the call.
Log every Gemini call.
```

**Done when:** in mock mode, `direct --edit "test"` runs and logs. With a real key, `direct --edit "shorten the narration in S07"` shows a diff and saves only after you type yes.
**Commit:** `Director: storyboard edit and story interview`

---

## Phase 2: Characters

### Step 5: Reference sheets

```
Use the film-studio skill. Step 5 of PLAN.md.
Build pipeline/characters:
- `characters --import`: registers the existing images in references/ as the approved reference for R1–R4 (status approved), records their hash, and adds a provenance note to ETHICS.md.
- `characters --id R1 [--force]`: generates a new reference sheet with FLUX on Cloudflare (real mode) from the character's description block, saved to outputs/characters/, status generated. Mock: a labeled grey image.
- Approval uses the core approve/redo commands.
```

**Done when:** `characters --import` marks R1–R4 approved in `status`, and `characters --id R1` in mock mode makes a placeholder and logs it.
**Commit:** `Characters: import and generate reference sheets`

---

## Phase 3: Audio

### Step 6: Narration, subtitles, radio cut

```
Use the film-studio skill. Step 6 of PLAN.md.
Build pipeline/audio:
- `narration [--shot ID|--all] [--force]`: one WAV per narration line with Gemini TTS (real) using the storyboard's language and a voice style instruction (calm, warm, slow, remembering). Cache by text + voice + language. Mock: silence of the estimated length (2.3 words per second). Record each file's real duration.
- `subtitles`: an SRT built from the narration timings, at most 2 lines of about 40 characters each, in subtitle_language.
- `radio-cut`: narration placed at each shot's start over quiet placeholder music on a black screen, both aspect ratios, to outputs/film/radio_cut_*.mp4.
Then switch narration to real mode and run it.
```

**Done when:** `radio-cut` plays end to end with real narration at the right times. **Play it to three people from your audience now** and write what they said in DESIGN.md (user test 1).
**Commit:** `Audio: narration, subtitles, radio cut`

### Step 7: Music

```
Use the film-studio skill. Step 7 of PLAN.md.
Write notebooks/ace_step_music.ipynb for Kaggle: install ACE-Step 1.5, read storyboard.json (upload it as a Kaggle dataset or paste it), generate 3 instrumental candidates from the music cue caption with tempo and duration in metadata, save them named by input hash with the seed, and write runs.jsonl lines with latency and GPU minutes.
Build `music`: mock makes a quiet tone bed; `--choose N` marks a candidate as the chosen score in storyboard.json.
Build `merge-kaggle PATH`: copies the downloaded outputs and merges the logs into runs.jsonl.
Add an EXPERIMENTS.md entry template for the candidate choice.
```

**Done when:** the notebook runs on Kaggle, `merge-kaggle` brings the 3 candidates in, and `music --choose N` records your pick and your reason.
**Commit:** `Audio: ACE-Step notebook, music selection, Kaggle merge`

---

## Phase 4: Scenes

### Step 8: Keyframes

```
Use the film-studio skill. Step 8 of PLAN.md.
Build pipeline/scenes/keyframes.py:
- `keyframes [--shot ID|--all] [--ratio 9:16|16:9|both] [--force]`: builds each prompt in code (shot prompt + character blocks + style block + global constraints), calls FLUX on Cloudflare Workers AI conditioned on the shot's reference images if the endpoint supports it (check the current docs; otherwise use prompt-only and note it in FAILURES.md), saves both ratios named by input hash, and sets status generated.
- Mock: grey frames labeled with the shot id and ratio.
- Respect the daily free allowance: stop cleanly when the quota is hit, log it, and resume from the cache.
Generate all keyframes in real mode at draft size first.
```

**Done when:** every shot has a keyframe in both ratios. Review them, then `approve` the good ones and `redo` the rest.
**Commit:** `Scenes: keyframes`

### Step 9: Moving shots

```
Use the film-studio skill. Step 9 of PLAN.md.
Write notebooks/wan_shots.ipynb for Kaggle (2x T4): install Wan 2.2 TI2V-5B, read storyboard.json and the approved keyframes, and for each shot with method WAN generate an image-to-video clip at 480p from the keyframe and motion_prompt, with a fixed seed. Save it named by input hash and log latency and GPU minutes. Process shots in the priority order from CLAUDE.md, saving after each so a session timeout loses nothing.
Build `shots [--shot ID|--all]`: for WAN shots, use the merged clip if one exists, else fall back to Ken Burns; for KB shots, render the Ken Burns move with FFmpeg zoompan from the approved keyframe, using the shot's ken_burns settings and duration.
```

**Done when:** every shot has a clip, either a Wan clip or a Ken Burns fallback, and `status` shows which.
**Commit:** `Scenes: Wan notebook and Ken Burns shots`

---

## Phase 5: Mixer

### Step 10: Assembly

```
Use the film-studio skill. Step 10 of PLAN.md.
Build pipeline/mixer `assemble` for both aspect ratios:
- picture: shots in order, trimmed to duration (drop weak first and last frames), transitions from transition_in (xfade dissolves for S04b and S11, cuts elsewhere), a present and a flashback color grade applied by timeline
- sound: narration placed at shot starts; the chosen score with sidechaincompress ducking under the voice (threshold 0.02, ratio 6, attack 300 ms, release 1500 ms); music volume following the music_cues (silent 0:48–0:59)
- burned-in subtitles inside the safe area; the end card text and AI disclosure rendered by FFmpeg
- two-pass loudnorm to -14 LUFS, true peak -1 dBTP; H.264 + AAC, 24 fps
- `film` runs every module in order: validate, narration, subtitles, keyframes, shots, music, assemble
It must assemble even when assets are missing, using mock placeholders with a warning.
```

**Done when:** `python -m pipeline film` produces `outputs/film/the_20_birr_9x16.mp4` and `the_20_birr_16x9.mp4`. **Show the near-final cut to three people** and write their reactions in DESIGN.md (user test 2).
**Commit:** `Mixer: assembly, ducking, loudness, both exports`

---

## Phase 6: Proof

### Step 11: Caching demo and costs

```
Use the film-studio skill. Step 11 of PLAN.md.
Add `film --report`: after a run, print what was regenerated and what was a cache hit, per module and per shot.
Add a test: run film twice (second run all cache hits), change one narration line, rerun, and assert that only that narration file, the subtitles and the final mix regenerate.
Add `costs`: read runs.jsonl and write COSTS.md with latency and GPU minutes per stage, call counts, and a list-price equivalent per provider.
Add `smoke`: one call per real provider, logged.
```

**Done when:** the test passes. This is the live demo for your walkthrough video, so rehearse it.
**Commit:** `Proof: selective regeneration, costs, smoke test`

### Step 12: Documentation

```
Use the film-studio skill. Step 12 of PLAN.md.
Write README.md (what it is, setup, one-command run from a clean clone, per-shot commands, what it costs), ARCHITECTURE.md (the five modules, the storyboard contract, caching, retries, mock/real modes, the status lifecycle, the Kaggle hand-off, fallbacks), and ETHICS.md (consent: the author's own story told with his consent; all characters fictional; the real family not depicted; the TTS voice not a clone; reference provenance; model and output licences; labelling plan). Check EXPERIMENTS.md has about 10 real entries and FAILURES.md has real blockers, all backed by runs.jsonl. List any gaps for me to fill in.
```

**Done when:** a stranger could follow the README, and every claim in the docs points to a log or file.
**Commit:** `Docs`

---

## Phase 7: Studio UI (optional, ceiling work)

### Step 13: Gradio studio

```
Use the film-studio skill. Step 13 of PLAN.md.
Build app.py, a Gradio app that calls the same pipeline functions, with a Setup tab first and one tab per module:
- Setup: for each category, the free providers from providers_catalog.json with their signup and key links, a password field to paste the key, a Test button, and a green or red status. Keys entered here live only in the user's session (or their own local .env when running locally); never write them to disk on a hosted Space and never log them.
- Story: chat with the Director, see the diff, approve.
- Characters: view, generate, approve or redo each sheet.
- Scenes: a grid of shots showing keyframe and clip with status; regenerate, approve or redo per shot.
- Audio: play each narration line and music candidate; regenerate or choose.
- Film: assemble and play both versions.
It must work in mock mode with no keys, so anyone can try it, and each tab says which key would unlock its real mode. Add how to run it to the README.
```

**Done when:** you can redo one shot in the UI and reassemble without touching anything else.
**Commit:** `Studio UI`
