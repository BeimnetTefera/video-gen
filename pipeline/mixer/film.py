"""`python -m pipeline film`: every stage in order, from a clean clone to both exports.

    validate -> narration -> subtitles -> keyframes -> shots -> music -> assemble

Each stage uses its cache, so a second run only redoes what changed. A stage
that can't finish (no key, a used-up free quota, no network) is reported and the
run carries on with what exists: the film always assembles.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from pipeline.core import runlog
from pipeline.core import storyboard as sb

STAGES = ["narration", "subtitles", "keyframes", "shots", "music", "assemble"]


@dataclass
class StageResult:
    name: str
    ok: bool
    seconds: float
    note: str


def _narration(board, path):
    from pipeline.audio import narration
    made, note = narration.generate(board)
    manifest = narration.write_manifest(board)
    fresh = sum(1 for m in made if not m.cache_hit)
    _, problems = narration.timing_report(board, manifest)
    if problems:   # reported as a failed stage; the film still assembles with what exists
        raise RuntimeError("timing check failed: " + "; ".join(problems))
    return f"{fresh} made, {len(made) - fresh} cached, timing ok" + (f" ({note})" if note else "")


def _subtitles(board, path):
    from pipeline.audio import subtitles
    out, unchanged = subtitles.build(board)
    return f"{out.name} {'unchanged' if unchanged else 'written'}"


def _keyframes(board, path):
    from pipeline.scenes import keyframes
    out = keyframes.generate(board)
    sb.save(board, path)
    keyframes.write_manifest(board)
    fresh = sum(1 for m in out.made if not m.cache_hit)
    note = f"{fresh} made, {len(out.made) - fresh} cached"
    if out.skipped:
        note += f", {len(out.skipped)} approved kept"
    if out.stopped:
        note += f"; stopped early: {out.stopped}"
    return note


def _shots(board, path):
    from pipeline.scenes import shots
    made = shots.generate(board)
    shots.write_manifest(board)
    fresh = sum(1 for m in made if not m.cache_hit)
    srcs = {}
    for m in made:
        srcs[m.source] = srcs.get(m.source, 0) + 1
    return f"{fresh} rendered, {len(made) - fresh} cached; " + ", ".join(f"{n} {k}" for k, n in sorted(srcs.items()))


def _music(board, path):
    from pipeline.audio import music
    music.write_manifest(board)
    pick = music.chosen(board)
    return f"score: {pick.id}" if pick else "no score chosen (the film will have no music)"


RUNNERS = {"narration": _narration, "subtitles": _subtitles, "keyframes": _keyframes,
           "shots": _shots, "music": _music}


def run_film(board: dict, path: Path, force_final: bool = False) -> tuple[list[StageResult], object]:
    from pipeline.mixer import assemble
    results, final = [], None
    for name in STAGES:
        t0 = time.perf_counter()
        try:
            if name == "assemble":
                final = assemble.assemble(board, force=force_final)
                note = ", ".join(f"{r.ratio} {'cached' if r.cache_hit else 'built'}" for r in final[0])
            else:
                note = RUNNERS[name](board, path)
            results.append(StageResult(name, True, time.perf_counter() - t0, note))
        except Exception as e:  # noqa: BLE001 - report and carry on; the film must assemble
            runlog.append(module="mixer", stage=f"film:{name}", status="error", error=f"{type(e).__name__}: {e}")
            results.append(StageResult(name, False, time.perf_counter() - t0, f"{type(e).__name__}: {e}"))
    return results, final


def cache_report(lines: list[dict]) -> str:
    """What this run regenerated and what it reused, per stage and item, from its runs.jsonl lines."""
    rows: dict[tuple[str, str], dict[str, list[str]]] = {}
    for l in lines:
        if l.get("status") not in (None, "ok"):
            continue
        key = (l.get("module") or "", l.get("stage") or "")
        item = l.get("shot_id") or (l.get("params") or {}).get("ratio") or "-"
        bucket = rows.setdefault(key, {"made": [], "hit": []})
        bucket["hit" if l.get("cache_hit") else "made"].append(str(item))
    out = [f"{'module':8} {'stage':15} {'regenerated':>11} {'cache hits':>10}  regenerated items"]
    for (module, stage), b in rows.items():
        made = list(dict.fromkeys(b["made"]))
        out.append(f"{module:8} {stage:15} {len(b['made']):>11} {len(b['hit']):>10}  {', '.join(made) or '-'}")
    total_made = sum(len(b["made"]) for b in rows.values())
    total_hit = sum(len(b["hit"]) for b in rows.values())
    out.append(f"total: {total_made} regenerated, {total_hit} cache hits")
    return "\n".join(out)


def cmd_film(args) -> int:
    from pipeline.mixer import assemble
    board, path = args.board, Path(args.storyboard)
    print("storyboard.json is valid")
    before = len(runlog.read())
    results, final = run_film(board, path)
    for r in results:
        print(f"{'ok ' if r.ok else 'ERR'} {r.name:10} {r.seconds:6.1f}s  {r.note}")
    if final:
        print()
        assemble.report(*final)
    if getattr(args, "report", False):
        print("\nCache report (this run):")
        print(cache_report(runlog.read()[before:]))
    if not final:
        print("\nThe film could not be assembled. See the error above and runs.jsonl.")
        return 1
    return 0
