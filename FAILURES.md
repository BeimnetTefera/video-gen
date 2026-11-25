# Failures

Format: `## F-NN title` / What broke / What I tried / What fixed it or the workaround / Evidence (log line or error).

## F-01 Windows console printed "·" as "�"

- **What broke:** `python -m pipeline validate` printed `valid � 20 shots � 85 s` in Git Bash on Windows.
- **What I tried:** checked the output encoding. Python on Windows wrote to the console in the legacy code page (cp1252), not UTF-8.
- **What fixed it:** `main()` reconfigures stdout and stderr to UTF-8 before running any command. This also matters for Amharic narration text later.
- **Evidence:** before: `storyboard.json is valid � 20 shots`; after: `storyboard.json is valid · 20 shots`.

## F-02 Tests wrote backups into the real storyboard_history/

- **What broke:** after running the test suite, two files appeared in `storyboard_history/`, although every test used a temporary copy of the storyboard.
- **What I tried:** traced it to `approve`. It saved the temporary storyboard correctly, but `save()` always put its backup in the project's history folder.
- **What fixed it:** backups now go beside the file being saved (`<folder>/storyboard_history/`). A test asserts that the real history folder stays empty after the suite runs.
- **Evidence:** `git status` showed `?? storyboard_history/storyboard_20261125-125542-708368.json` after `pytest`; after the fix, history is clean and all 54 tests pass.

## F-03 Gemini and Cloudflare reject a bad key with HTTP 400, not 401

- **What broke:** the key test treated only 401/403 as "key rejected". Sending deliberately fake keys to the real APIs showed Gemini and Cloudflare answer 400, so a user with a mistyped key would have seen the unhelpful "HTTP 400: unexpected reply".
- **What I tried:** probed each real endpoint with a fake key and compared the raw status with our message.
- **What fixed it:** 400, 401 and 403 all count as rejection, and the message includes the provider's own short reason, scrubbed of key values. A test reproduces Gemini's real 400 body.
- **Evidence (2026-11-25, fake keys):** Gemini `HTTP 400 (API key not valid. Please pass a valid API key)`; Cloudflare `HTTP 400 (Authentication failed (status: 400))`; Kaggle `HTTP 401 (Unauthenticated)`; Hugging Face `HTTP 401 (Invalid username or password)`.

## F-04 The planned Gemini model is deprecated

- **What broke:** CLAUDE.md and the first storyboard used `gemini-2.5-flash` for the Director (and `gemini-2.5-flash-preview-tts` was the expected TTS model).
- **What I tried:** checked the official models page before writing the provider, as the skill requires.
- **What fixed it:** the docs (checked 2026-11-25) say `gemini-2.5-flash` is deprecated, that requests are routed to `gemini-3.8-flash`, and that model strings should be updated. `providers.director.model` is now `gemini-3.8-flash`. The docs also list `gemini-3.8-flash-tts`, which will be verified in step 6. This was a one-field data change because model ids live in `storyboard.json`, not in code (D-12).
- **Evidence:** ai.google.dev/gemini-api/docs/models: "`gemini-2.5-flash` is deprecated ... Update your model string to `gemini-3.8-flash`".
- **Follow-up (2026-11-25, with the author's key):** free model lookups confirm the key can reach `gemini-3.8-flash` (generateContent, 1,048,576 input tokens) and `gemini-3.8-flash-tts` (generateContent, 8,192 input tokens).

## F-05 FFmpeg installed but "not on PATH"

- **What broke:** after `winget install Gyan.FFmpeg` succeeded, `keys --test` still said `ffmpeg is not installed or not on PATH`, even after reopening the terminal. Also, `winget` itself was "command not found" in Git Bash.
- **What I tried:** confirmed `ffmpeg.exe` exists and runs from its install folder, and that winget added that folder to the user PATH in the registry. The running terminals had inherited the old PATH from VS Code, which only picks up the new one after a full restart. Separately, `%LOCALAPPDATA%\Microsoft\WindowsApps` (where `winget.exe` lives) isn't on this machine's PATH.
- **What fixed it:** `pipeline/core/tools.py` finds tools in order: `FFMPEG_BINARY` override, the process PATH, the PATH saved in the registry (fresh), then winget's install folders. The key test and the mixer fallback both use it. winget was run by its full path.
- **Evidence:** in a shell where `command -v ffmpeg` finds nothing, `keys --test` now reports `pass: ffmpeg version 9.1-full_build-www.gyan.dev`.

## F-06 First live Director call: Gemini overloaded (503)

- **What broke:** the first live `direct --edit "shorten the narration in S07"` (2026-11-25, `gemini-3.8-flash`) got `HTTP 503: This model is currently experiencing high demand` on all 3 attempts.
- **What I tried:** nothing to fix on our side. The key, endpoint and model were accepted (no 4xx). This is a provider-side capacity limit, common on free tiers.
- **What happened:** the retry path behaved as designed: 2 `retry` lines and 1 `error` line in runs.jsonl, a clean message ("Nothing was saved"), exit code 1, storyboard unchanged.
- **Workaround:** retry later. If it persists, set `providers.director.model` to another available model (e.g. `gemini-3.5-flash-lite`). That's a data change, no code.
- **Evidence:** runs.jsonl, 2026-11-25T10:40:37Z: `"status": "error", "error": "attempt 3: RuntimeError: Gemini HTTP 503: This model is currently experiencing high demand..."`

## F-07 The planned fallback image model can't use reference images

- **What broke:** the plan allowed FLUX.1 schnell as the keyframe model, and the first storyboard used it. Its Workers AI input schema (checked 2026-11-25) accepts only `prompt` (max 2,048 chars) and `steps` (max 8): no width/height, no reference images.
- **What I tried:** read the model pages and raw input schemas for flux-1-schnell, flux-2-klein-4b, flux-2-klein-9b and flux-2-dev. The FLUX.2 pages list "multipart" input and multi-reference support, but not the form field names.
- **What fixed it:** switched characters and keyframes to `flux-2-klein-4b` (D-36), using the field names from Cloudflare's FLUX.2 examples. Marked as pending live verification.
- **Evidence:** `schema-input.json` for flux-1-schnell: `{"prompt":{...,"maxLength":2048},"steps":{...,"maximum":8}}, "additionalProperties":false`; flux-2-klein-4b: `{"multipart":{"body":...,"contentType":...}}`.

## F-08 One test run stalled (open)

- **What broke:** once, during step 5, `pytest` didn't finish within 180 s (normally about 7 s).
- **What I tried:** reran with `-o faulthandler_timeout=20`, which would dump a stack trace for any test stuck over 20 s, plus 4 more runs. All 103 tests passed every time in 6–8 s, so I couldn't reproduce it.
- **Workaround / suspicion:** unconfirmed. The project lives in a OneDrive-synced folder, and sync can briefly lock files that tests write and rename. If it happens again, the faulthandler output will show where. Moving the project out of OneDrive would rule this out.
- **Evidence:** background task stopped after 180 s with no output; next runs: `103 passed in 6.21s`, `6.50s`, `8.05s`, `7.51s`.

## F-09 Tests broke when the real project changed

- **What broke:** after the step 5 Done-when check generated R1 in the real project, 12 tests failed and 2 errored, with no code change in between.
- **What I tried:** every failure said `R1 ... generated, but outputs/characters/R1_746f607c95c3.png doesn't exist`. The character tests copied the *live* storyboard.json and ETHICS.md into a temp folder, so they inherited R1's new state without its image. Two older tests had the same flaw: one asserted the real history folder was empty, one assumed R1's image didn't exist.
- **What fixed it:** tests now build a known clean state (characters reset to draft with their original paths, a fresh ETHICS.md) and check *relative* facts ("this test added no history files") instead of absolute ones ("the folder is empty").
- **Evidence:** before: `12 failed, 89 passed, 2 errors`; after: `103 passed`. Lesson: as the studio gets used, the project's own state changes, so tests must never depend on it.
