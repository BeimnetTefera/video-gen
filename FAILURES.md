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
