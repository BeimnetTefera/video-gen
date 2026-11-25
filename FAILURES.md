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
