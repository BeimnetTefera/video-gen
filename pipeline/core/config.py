"""The user's own API keys, read from their local .env.

Bring your own key: the repository ships with no keys. Values are read from
the environment first, then from .env. They are never printed; secret_values()
exists only so the run log can redact them.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values

from pipeline import ROOT

ENV_PATH = ROOT / ".env"

# Every key the studio knows about. Which stage needs which key lives in
# providers_catalog.json (step 3b); this list is only for loading and redaction.
KNOWN_KEYS = [
    "GEMINI_API_KEY",
    "CF_ACCOUNT_ID",
    "CF_API_TOKEN",
    "KAGGLE_USERNAME",
    "KAGGLE_KEY",
    "HF_TOKEN",
    "ADDIS_API_KEY",
    "KAGGLE_API_TOKEN",
]

_MIN_SECRET_LEN = 8  # don't redact short values like "1" that would mangle logs


def env_values(path: Path | None = None) -> dict[str, str]:
    """All known keys that have a value. The process environment wins over .env."""
    path = Path(path or ENV_PATH)
    file_vals = dotenv_values(path) if path.is_file() else {}
    out = {}
    for name in KNOWN_KEYS:
        val = os.environ.get(name) or file_vals.get(name)
        if val and val.strip():
            out[name] = val.strip()
    return out


def get_key(name: str, path: Path | None = None) -> str | None:
    return env_values(path).get(name)


def has_keys(names: list[str], path: Path | None = None) -> bool:
    vals = env_values(path)
    return all(n in vals for n in names)


def secret_values(path: Path | None = None) -> set[str]:
    """Key values to scrub from anything written to disk."""
    return {v for v in env_values(path).values() if len(v) >= _MIN_SECRET_LEN}
