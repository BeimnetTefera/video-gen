"""merge-kaggle: bring results downloaded from a Kaggle notebook into the project.

The notebooks write files named by input hash into outputs/<stage>/ and their own
runs.jsonl. Download the notebook's output folder (or zip), then:

    python -m pipeline merge-kaggle path/to/download

Files are copied only into known output folders and only if they look like
pipeline outputs. Log lines are appended to runs.jsonl, skipping ones already there.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from pipeline.core import paths, runlog

# Which downloaded files go where. Names must match what the pipeline itself would use.
ACCEPT = {
    "music": (re.compile(r"^music_[0-9a-f]{12}_c\d+_s\d+\.(flac|wav|mp3)$"), lambda: paths.MUSIC),
    # Wan clips from the Kaggle notebook; the shots stage fits them to the film from here.
    "shots": (re.compile(r"^S\d{2}[a-z]?_\d+x\d+_[0-9a-f]{12}\.mp4$"), lambda: paths.SHOTS / "wan"),
}


class MergeError(Exception):
    pass


def _source_dir(src: Path) -> tuple[Path, tempfile.TemporaryDirectory | None]:
    src = Path(src)
    if src.is_file() and src.suffix == ".zip":
        tmp = tempfile.TemporaryDirectory()
        with zipfile.ZipFile(src) as z:
            for member in z.namelist():           # refuse paths that escape the folder
                if member.startswith(("/", "\\")) or ".." in Path(member).parts:
                    raise MergeError(f"Unsafe path in zip: {member}")
            z.extractall(tmp.name)
        return Path(tmp.name), tmp
    if not src.is_dir():
        raise MergeError(f"Not a folder or .zip: {src}")
    return src, None


def _key(line: dict) -> tuple:
    return (line.get("ts"), line.get("stage"), line.get("shot_id"), line.get("output"), line.get("status"))


def merge(src: Path) -> dict:
    root, tmp = _source_dir(src)
    try:
        copied, skipped = [], []
        for f in sorted(p for p in root.rglob("*") if p.is_file()):
            for stage, (pattern, dest) in ACCEPT.items():
                if pattern.match(f.name):
                    target = dest() / f.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_file() and target.stat().st_size == f.stat().st_size:
                        skipped.append(f.name)
                    else:
                        shutil.copy2(f, target)
                        copied.append(f"{stage}/{f.name}")
                    break

        existing = {_key(l) for l in runlog.read()}
        added = 0
        for log in root.rglob("runs.jsonl"):
            for raw in log.read_text(encoding="utf-8").splitlines():
                if not raw.strip():
                    continue
                try:
                    line = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if _key(line) in existing or not line.get("module") or not line.get("stage"):
                    continue
                fields = {k: line[k] for k in runlog.FIELDS if k in line}
                runlog.append(**fields)
                existing.add(_key(line))
                added += 1
        return {"copied": copied, "skipped": skipped, "log_lines": added}
    finally:
        if tmp:
            tmp.cleanup()


def cmd_merge_kaggle(args) -> int:
    try:
        r = merge(Path(args.path))
    except MergeError as e:
        print(e)
        return 1
    for name in r["copied"]:
        print(f"  copied  {name}")
    if r["skipped"]:
        print(f"  {len(r['skipped'])} file(s) already here, skipped")
    print(f"  {r['log_lines']} log line(s) merged into runs.jsonl")
    if not r["copied"] and not r["skipped"]:
        print("No pipeline outputs found. Point at the notebook's downloaded output folder or zip.")
    return 0
