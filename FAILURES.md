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
