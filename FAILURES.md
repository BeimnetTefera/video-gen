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

## F-10 FFmpeg hung on the radio cut: mono audio at 192 kbps AAC

- **What broke:** `radio-cut` never finished. With progress output on, the encode froze at frame 440 (18.3 s) with 0 KiB written, and never moved again.
- **What I tried (in order, each disproved):** (1) FFmpeg waiting on stdin: added `-nostdin` and closed stdin, still hung. (2) A sparse subtitle track deadlocking the muxer: moved subtitles to a separate pass, still hung. (3) Generated video and a multi-input audio graph in one process: split into mix and picture passes, and the picture pass still hung. (4) Leading digital silence in the mix: an all-silent WAV encoded fine. Then I bisected the remaining options on the exact failing command.
- **What fixed it:** the trigger was `-b:a 192k` with **mono** audio. Same command, same file: without `-b:a 192k` 12 s; with it, timeout every time; stereo at 192k 19 s; mono at 128k 10 s. The mix is now stereo (`-ac 2`), which a film should be anyway. The three-pass structure was kept because it is cleaner (the sound is mixed once for both ratios). Every FFmpeg call also has `-nostdin` and a 300 s timeout, so nothing can hang forever.
- **Evidence:** progress line repeating `frame= 440 ... size= 0KiB time=00:00:30.95 ... speed=0.661x`; bisect results: `neither exit=0 12s`, `-r 24 only exit=0 14s`, `-b:a 192k only exit=124 40s`, `stereo 192k exit=0 19s`. F-08 stays open: it happened before any FFmpeg code existed.

## F-11 Gemini TTS free tier: 3 requests per minute

- **What broke:** the first real narration run made 6 of 7 lines, then failed with `HTTP 429: Rate limit exceeded for model gemini-3.8-flash-tts (limit: 3 requests per minute on Free Tier). Please retry in 43s`.
- **What I tried:** our backoff waited 1 s, then 2 s, far too short for a per-minute limit.
- **What fixed it:** a `RateLimited` error that carries the wait the server asked for (the `Retry-After` header, or "retry in 43s" in the message). The retry loop waits that long plus 1 s, capped at 90 s, for Gemini text, Gemini TTS and Cloudflare. A daily quota is still `QuotaExceeded` and stops at once. The 6 finished lines were cache hits on the rerun, so only S11 was requested.
- **Evidence:** runs.jsonl: S08 `retry` then `ok`; S11 `retry`, `retry`, `error`. After the fix: `S11 generated`, the other six `cache hit`.

## F-12 A subtitle cue ended before it started

- **What broke:** with real durations, S05's line overruns S06's start, and the SRT contained `00:00:31,693 --> 00:00:30,950` for "We had to leave."
- **What I tried:** cues were clipped at the next line's start, but a second piece starting after that point was clipped to an end before its own start. Mock timings never overlap, so tests didn't catch it.
- **What fixed it:** when a line overruns, its cues are compressed into the time before the next line, so they can never invert or overlap. A regression test uses the real S05/S06 numbers.
- **Evidence:** after the fix: cue 3 `00:00:25,000 --> 00:00:29,729`, cue 4 `00:00:29,729 --> 00:00:30,950`.

## F-13 Output file locked by a video player

- **What broke:** rebuilding the radio cut failed with `PermissionError: [WinError 5] Access is denied` while replacing `radio_cut_9x16.mp4`; the file was open in a player.
- **What fixed it:** the studio now says "radio_cut_9x16.mp4 is open in another program (a video player?). Close it and run radio-cut again." and removes its temp file.

## F-14 Gemini TTS free tier: 10 requests per day

- **What broke:** switching the voice to Enceladus needs all 7 lines again. After 2 lines: `QuotaExceeded: ... (limit: 10 requests per day on Free Tier). Please retry in 19h54m42s`. The day's 10 went on 7 Algieba lines, 3 audition samples (E-02), then S01a and S01b in Enceladus (some earlier attempts were 429s).
- **What happened:** the daily limit is classified as `QuotaExceeded`, so the run stopped immediately with no retries. Finished lines stayed cached. The S08 audition sample had exactly the pipeline's inputs (same text, model, voice, style), so it was placed in the cache as S08 instead of being requested again.
- **Workaround:** the remaining 4 lines (S05, S06, S07, S11) generate on the next run after the reset. Meanwhile, setting the voice back to Algieba restores all 7 lines instantly from cache, and switching back to Enceladus later costs only the missing lines.
- **Lesson for the budget:** at 10 TTS requests a day, auditions and voice changes must be planned. One full voice change costs 7 of the 10.

## F-15 A user mistake turned into a server crash

- **What broke:** in tests, "approve a draft shot" raised through the API as a crash instead of returning a friendly HTTP 400.
- **What I tried:** the error handler was registered for bare `Exception` and sorted known errors from unknown ones inside it. In Starlette, a handler for `Exception` runs in the server-error middleware, which re-raises after responding.
- **What fixed it:** one 400 handler registered per user-fixable error type (UserError, StoryboardError, StatusError, NarrationError), and the `Exception` handler kept only for real 500s.
- **Evidence:** `4 failed, 12 passed`, then `16 passed`.

## F-16 New Studio wouldn't start: port 7860 held by the old Gradio app

- **What broke:** starting the new server printed "running at http://127.0.0.1:7860", but every API call returned 404. The old Gradio app (still open from earlier) owned the port, and uvicorn had failed to bind (`WinError 10048`) after the message was printed.
- **What fixed it:** `app.py` checks the port before printing anything and explains: "Port 7860 is already in use, probably by an older Studio window … python app.py --port 7861". Added `--port` and `--no-browser`.
- **Evidence:** `netstat` showed PID 6668 listening on 7860 and serving a Gradio page; on port 7862 every endpoint answered correctly.

## F-17 Switching the narration language broke the whole Studio

- **What broke:** a new test switched the language to Amharic before any Amharic text existed; the next request failed. Building the narration manifest (which every Studio page loads) raised "S01a has no 'am' text" instead of describing the situation.
- **What I tried:** traced it to `narration.plan()`, which called `line_text()` and let its error escape. Planning should describe, not fail.
- **What fixed it:** planning marks such lines `needs_text` (no file, no hash) and carries the English for display; only *generating* voice for them stops, with a message naming every line that needs words. The Sound page shows a "needed" tag on each one.
- **Evidence:** test `test_language_line_and_endcard_through_api` failed with `KeyError: 'ok'`, then passed; a render check of every page in the "Amharic, nothing written yet" state is clean.

## F-18 The notebook guard caught a stale notebook (working as intended)

- **What happened:** editing the docstring of `music.music_inputs` made `test_notebook_is_up_to_date` fail, because the notebook embeds that function's source.
- **What fixed it:** `python notebooks/build_notebooks.py`. Logged because it shows D-53 doing its job: the notebook can't silently drift from the pipeline.

## F-19 Hugging Face Space: anonymous GPU allowance is about one song a day

- **What broke:** the second test call to the ACE-Step Space failed: `You have exceeded your ZeroGPU quota (180s requested vs. 178s left). Try again in 23:59:34.`
- **What I tried:** the Space reserves 180 s of shared GPU per call; without an account the daily allowance is about that much.
- **Workaround:** a free Hugging Face token raises the allowance (Setup page, optional "Model downloads" key). Quota errors from the Space are `QuotaExceeded`, shown plainly in the Studio. Kaggle and import remain available.

## F-20 The mother appeared three times in one frame

- **What broke:** first live S03 keyframe (16:9): three women in white netela behind him instead of one.
- **What I tried:** looked at the reference: R3 (like R1, R2, R4) is a 2752×1536 sheet with three views of the same people side by side. FLUX.2 klein read each view as another person.
- **What fixed it:** `reference_crop` per character in storyboard.json; only the front panel is sent (D-64, E-04).
- **Evidence:** `outputs/experiments/E-04_S03_16x9_whole_sheet.png`; runs.jsonl S03 2026-11-25T13:55:19Z.

## F-21 Reference images leak their studio look into scenes (open)

- **What broke:** in 6 of 19 shots the keyframe copies the reference panel itself: a plain studio backdrop and a full-body front pose (S04a, S11, S12a, S12c, S10b, S13b). Two 16:9 frames came out as two side-by-side panels, like the sheet.
- **What I tried:** nothing yet; this is the first full pass. Close-ups and unusual angles (feet on the road, a face close-up) are hit hardest: the prompt asks for a framing the reference doesn't show, and the reference wins.
- **Workaround / next:** E-05 proposal: tell the model the references are for identity and clothing only. If that isn't enough: drop references for shots where faces aren't visible (S01b, S12b, S13b) and per-shot crops (face panel for close-ups).
- **Evidence:** contact sheets in `outputs/tmp/`; files listed in `outputs/keyframes/manifest.json`.

## F-22 Running the tests rewrote the real music library

- **What broke:** after `pytest`, `outputs/music/library.json` and `manifest.json` showed as modified (only a `created` timestamp changed). The Studio test client redirected narration, subtitle and film folders to a temp dir, but not music, so the music-import test wrote into the real project.
- **What fixed it:** `tests/test_web.py` now redirects `paths.MUSIC` too (found during step 8). Same family as F-02 and F-09: tests must never touch real outputs.
- **Evidence:** `git diff outputs/music` after a test run: `"created": "2026-11-25T13:19:27"` → `"13:54:54"`.

## F-23 xfade refused the dissolve: "timebase do not match"

- **What broke:** first assembly: `First input link main timebase (1/1000000) do not match the corresponding second input link xfade timebase (1/24)`, then "Invalid argument" and an empty file.
- **What I tried:** reading only the last 3 stderr lines showed just "Invalid argument"; rerunning the same graph with warnings on showed the cause: `concat` (used for cuts) outputs microsecond timestamps.
- **What fixed it:** `settb=1/24` after the hold frame (`tpad`) that feeds every `xfade`.
- **Evidence:** runs.jsonl mixer/assemble error 2026-11-25 ~17:30.

## F-24 loudnorm crashed on a silent mix

- **What broke:** in mock mode the voices are silence and no score is chosen; loudnorm measured -inf LUFS and pass 2 failed: `Error applying option 'measured_I' ... Result too large`.
- **What fixed it:** below -70 LUFS the mix is copied unnormalised and the log says `normalization: skipped: silent mix`. The loudness test chooses a mock score bed so there is sound to measure.
- **Evidence:** tests/test_mixer.py first run.

## F-25 Translation: the Gemini model was "experiencing high demand" (503), then 429

- **What broke:** `translate --to am` failed three times: `Gemini HTTP 503: This model is currently experiencing high demand`; retrying then ran into the per-minute free quota (429). The first version also crashed with a traceback.
- **What I tried:** waiting and retrying the same model (same result); listing the models the key can use (15 Flash models).
- **What fixed it:** `providers.director.params.fallback_models` (gemini-3.7-flash, gemini-3.6-flash), tried in order on 503/429; the translation records which model made it. 3.7 was also busy; 3.6 translated all 7 lines. Failures now print a clear message and save nothing.
- **Evidence:** runs.jsonl stage `translate`, 2026-11-25 16:06–16:08 UTC: 12 errors on gemini-3.8-flash, 3 on 3.7, ok on 3.6.

## F-26 Changing a voice setting returned the old clip

- **What broke:** testing Addis AI's `speed`, a request with speed 0.85 came back exactly as long as the one without it (3.66 s both times).
- **Cause:** the `client_request_id` (which makes a retried request free and idempotent) was built from voice and text only. Addis treated the second request as a replay of the first and returned the same clip.
- **What fixed it:** the id is now a hash of the whole request body, so any setting change is a new request. Test: `test_request_id_changes_with_every_setting`.
- **Evidence:** speed test 2026-11-25: before the fix 3.66 s / 3.66 s; after, 3.19 s / 3.16 s (two real generations).

## F-27 Amharic narration did not sound natural; narration switched to English

- **What broke:** the Amharic narration from Addis AI (voices `am-hamen`, then `am-yohanes-calm`, with the studio's own atempo pace, E-10) was intelligible but did not sound natural to the author: the rhythm and stress read as a machine voice, which works against a quiet, personal memory.
- **What I tried:** a male voice instead of the female default, a calmer catalogue voice, slower pace (0.85–0.9 through atempo, since Addis `speed` had no effect at first, F-26).
- **What fixed it / workaround:** the author decided to switch narration and subtitles to English (`language: en`, `subtitle_language: en`), voiced by Gemini TTS ("Enceladus") with a documentary-style direction. The narration became a top-level list of lines with their own start times (N01–N11), locked by the author. Amharic stays a one-field switch (`language: am`) for a later version.
- **Evidence:** Amharic takes in `outputs/narration/` (earlier commits, `runs.jsonl` stage `narration`, provider Addis AI); the English lines log as `N01`…`N11` with model `gemini-3.8-flash-tts`. The first English run measured three overruns against the locked starts (N01 +1.70 s, N02 +1.68 s, N05 +0.95 s), which validation now reports instead of hiding.

## F-28 Critic: a used-up daily quota was retried as a per-minute limit

- **What broke:** the first critic runs failed on every model. The judging run and the loop ran at the same time, and the 3.8/3.7/3.5 Flash models returned HTTP 429. The code treated it as a per-minute limit and retried with short waits on every model, for every shot: about 150 wasted calls. The last model in the chain, `gemini-2.5-flash`, returned 404 "no longer available to new users".
- **What I tried:** checked the full error body. It was the **daily** free-tier limit (`GenerateRequestsPerDay…` in `error.details`); the top-level `message` doesn't say "per day", which is where the code looked.
- **What fixed it:** the critic now looks for "per day" anywhere in the error body. It then marks that model as used up for the rest of the run and goes straight to the next one, with no retries. The chain is now `gemini-3.8-flash → 3.7-flash → 3.5-flash → 3.5-flash-lite → flash-lite-latest → 3.1-flash-lite`, with a 6 s gap between calls (`min_interval_s`). Jobs that call the same API run one at a time.
- **Evidence:** `runs.jsonl` stages `critic`/`critic_judge`, 2026-11-26 10:46–10:48: `RateLimited: Gemini HTTP 429: You exceeded your current quota` and `PermanentError: Gemini HTTP 404: This model models/gemini-2.5-flash is no longer available to new users`.

## F-29 One critic call hung for 47 minutes despite a 120 s timeout

- **What broke:** judging S13a took 2812.6 s on `gemini-3.5-flash-lite`.
- **Why:** in `requests`, `timeout=120` limits each wait for data, not the whole call, so a server that keeps sending bytes slowly can hold a connection open indefinitely.
- **Workaround:** none yet; the run finished on its own. If it happens again: stream the response and stop after a fixed total time, or run the call in a worker thread with a deadline.
- **Evidence:** `runs.jsonl` `critic_judge` S13a, 2026-11-26 11:40:20, `latency_s` 2812.579.
