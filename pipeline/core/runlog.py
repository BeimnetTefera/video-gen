"""Append-only run log: one JSON line per model call or cache hit in runs.jsonl.

This file is the evidence behind EXPERIMENTS.md, FAILURES.md and COSTS.md, so
every line has the same fields. Secrets are redacted before anything is written.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline import ROOT
from pipeline.core import config

RUNLOG_PATH = ROOT / "runs.jsonl"

FIELDS = [
    "ts", "module", "stage", "shot_id", "model", "params", "seed", "latency_s",
    "gpu_minutes", "cost_estimate_usd", "status", "error", "cache_hit", "output",
]
DEFAULTS: dict[str, Any] = {
    "shot_id": None, "model": None, "params": {}, "seed": None, "latency_s": 0.0,
    "gpu_minutes": 0.0, "cost_estimate_usd": 0.0, "status": "ok", "error": None,
    "cache_hit": False, "output": None,
}
STATUSES = {"ok", "error", "retry", "quota", "skipped"}

# Param names whose values are always hidden, whatever they contain.
_SECRET_NAME = re.compile(r"(key|token|secret|password|authorization)", re.I)
REDACTED = "***"


def _redact(value: Any, secrets: set[str]) -> Any:
    if isinstance(value, dict):
        return {k: (REDACTED if _SECRET_NAME.search(str(k)) and v else _redact(v, secrets))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v, secrets) for v in value]
    if isinstance(value, str):
        for s in secrets:
            value = value.replace(s, REDACTED)
        return value
    return value


def make_entry(**fields: Any) -> dict:
    """Build a complete, ordered log entry. Unknown fields are an error."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"unknown run log field(s): {sorted(unknown)}")
    for required in ("module", "stage"):
        if not fields.get(required):
            raise ValueError(f"run log entry needs '{required}'")
    entry = {**DEFAULTS, **fields}
    entry.setdefault("ts", datetime.now(timezone.utc).isoformat(timespec="seconds"))
    if entry["status"] not in STATUSES:
        raise ValueError(f"status must be one of {sorted(STATUSES)}")
    entry["latency_s"] = round(float(entry["latency_s"]), 3)
    if entry["output"] is not None:
        entry["output"] = _rel(entry["output"])
    return {k: entry[k] for k in FIELDS}


def _rel(path: Any) -> str:
    p = Path(path)
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def append(path: Path | None = None, **fields: Any) -> dict:
    """Write one line. Returns the entry as written (redacted)."""
    entry = _redact(make_entry(**fields), config.secret_values())
    path = Path(path or RUNLOG_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read(path: Path | None = None) -> list[dict]:
    path = Path(path or RUNLOG_PATH)
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
