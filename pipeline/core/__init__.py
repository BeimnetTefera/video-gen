"""Core: the shared engine every module uses.

- storyboard: load, validate against the schema, save with a history copy
- cache: name outputs by a hash of their inputs; skip work that already exists
- runlog: append one line per model call or cache hit to runs.jsonl
- retry: exponential backoff (3 attempts) around every network call
- config / setup: the user's own keys from .env, and the key setup wizard
- status: draft -> generated -> approved | needs_redo, per shot and character
- providers: pick the mock or real provider for each module from storyboard.json
"""
