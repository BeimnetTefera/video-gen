# Failures

Format: `## F-NN title` / What broke / What I tried / What fixed it or the workaround / Evidence (log line or error).

## F-01 Windows console printed "·" as "�"

- **What broke:** `python -m pipeline validate` printed `valid � 20 shots � 85 s` in Git Bash on Windows.
- **What I tried:** checked the output encoding. Python on Windows wrote to the console in the legacy code page (cp1252), not UTF-8.
- **What fixed it:** `main()` reconfigures stdout and stderr to UTF-8 before running any command. This also matters for Amharic narration text later.
- **Evidence:** before: `storyboard.json is valid � 20 shots`; after: `storyboard.json is valid · 20 shots`.
