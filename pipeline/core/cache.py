"""Content-addressed cache: an output's name includes a hash of its inputs.

    outputs/keyframes/S03_16x9_a91f2c03b7e4.png
                      ^shot ^ratio ^hash of prompt, references, seed, model, params

If that file exists, the work is already done: skip it and log a cache hit.
Change anything that affects the output and the hash changes, so only that
output is regenerated. Reference images are hashed by content, so replacing
an image also invalidates everything that used it.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pipeline.core import runlog

HASH_LEN = 12  # 48 bits: plenty for a few thousand outputs, short enough to read


def file_hash(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def _normalize(value: Any) -> Any:
    """Make inputs hashable in a stable way. Paths become their file content hash."""
    if isinstance(value, Path):
        return {"file_sha256": file_hash(value)} if value.is_file() else {"missing_file": value.name}
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)  # 5.0 and 5 must hash the same
    return value


def input_hash(inputs: dict) -> str:
    """Stable short hash of everything that affects an output. Key order doesn't matter."""
    canonical = json.dumps(_normalize(inputs), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:HASH_LEN]


def output_path(folder: Path, stem: str, inputs: dict, ext: str) -> Path:
    """e.g. output_path(KEYFRAMES, "S03_16x9", {...}, "png") -> .../S03_16x9_<hash>.png"""
    return Path(folder) / f"{stem}_{input_hash(inputs)}.{ext.lstrip('.')}"


@dataclass
class Result:
    path: Path
    cache_hit: bool
    latency_s: float


def get_or_generate(
    path: Path,
    generate: Callable[[Path], dict | None],
    *,
    log: dict,
    force: bool = False,
    runlog_path: Path | None = None,
) -> Result:
    """Return the cached file at `path`, or call generate(tmp_path) to create it.

    generate writes to a temporary path, which is renamed into place only on
    success, so a crash never leaves a half-written file that looks cached.
    It may return extra log fields, e.g. {"gpu_minutes": 2.5}.
    `log` holds the run log context: module, stage, shot_id, model, params, seed.
    """
    path = Path(path)
    if path.exists() and not force:
        runlog.append(runlog_path, **log, cache_hit=True, output=path)
        return Result(path, True, 0.0)

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.stem}.partial{path.suffix}")
    start = time.perf_counter()
    try:
        extra = generate(tmp) or {}
        if not tmp.exists():
            raise RuntimeError(f"generator did not write {tmp.name}")
        tmp.replace(path)
    except Exception as e:
        tmp.unlink(missing_ok=True)
        runlog.append(runlog_path, **log, status="error", error=f"{type(e).__name__}: {e}",
                      latency_s=time.perf_counter() - start)
        raise
    latency = time.perf_counter() - start
    runlog.append(runlog_path, **{**log, **extra}, latency_s=latency, output=path)
    return Result(path, False, latency)
