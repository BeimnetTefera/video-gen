"""Retime: rebuild the timeline from the narration's real lengths, so no line overlaps
another and no picture rushes by. Picture follows the narration.

    python -m pipeline retime            show the proposed timeline
    python -m pipeline retime --apply    write it into storyboard.json

Rules:
  * Shots are grouped into blocks. A block starts at a shot that carries a narration line
    and runs on through the following shots that carry none (S03 -> S04a, S04b).
  * Shots that sit wholly inside a narration silence are silent blocks (S09, S11). They
    keep their length, grown if needed so the silence is at least as long as before.
  * Every shot keeps at least its designed length, and a still (KB/EDIT) at least
    min_still_s. A block grows to lead + its lines (with breaths between) + tail;
    the extra is shared between its shots in proportion to their lengths.
  * Each line starts `lead_s` into its block. Music cues are moved with the shots
    they sit in, the end card is shifted, and the silences are rewritten.
Lines not voiced yet are estimated from their word count and marked as estimates.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from pipeline.core import storyboard as sb

LEAD_S, TAIL_S, MIN_STILL_S = 0.5, 0.7, 3.0
WORDS_PER_S = 1.65         # Algieba measured: N01, N05, N10 (2026-11-26); only for lines not voiced yet


@dataclass
class Row:
    shot: str
    old: tuple[float, float]
    new: tuple[float, float]
    lines: list[str]


def _silent_shots(board: dict) -> set[str]:
    rules = sb.narration_rules(board)
    voiced = {l["shot"] for l in sb.narration_lines(board)}
    out = set()
    for s in board["shots"]:
        if s["id"] in voiced:            # a shot that carries a line is never silent
            continue
        a, b = s["start_s"], s["start_s"] + s["duration_s"]
        if any(lo - sb.EPS <= a and b <= hi + sb.EPS for lo, hi in rules["silences"]):
            out.add(s["id"])
    return out


def estimate(text: str, pause_s: float) -> float:
    return round(len(text.split()) / WORDS_PER_S + pause_s * (text.count("…") + text.count("...")), 2)


def lengths(board: dict, manifest: dict | None) -> tuple[dict[str, float], set[str]]:
    """Real voiced length per line, or an estimate (returned in the second set)."""
    pause = sb.narration_rules(board)["pause_s"]
    real = {e["id"]: e["duration_s"] for e in (manifest or {}).get("lines", [])
            if e.get("duration_s") and e.get("file")}
    out, est = {}, set()
    for l in sb.narration_lines(board):
        if l["id"] in real:
            out[l["id"]] = float(real[l["id"]])
        else:
            out[l["id"]], _ = estimate(l["text"], pause), est.add(l["id"])
    return out, est


def plan(board: dict, length: dict[str, float], lead: float = LEAD_S, tail: float = TAIL_S,
         min_still: float = MIN_STILL_S, min_clip: float | None = None) -> tuple[dict, list[Row]]:
    """Return (new timing, rows). New timing: shots {id: (start, dur)}, lines {id: start},
    silences, total. Does not touch the board."""
    shots = [s for s in board["shots"] if s["timeline"] != "end_card"]
    end_card = [s for s in board["shots"] if s["timeline"] == "end_card"]
    silent = _silent_shots(board)
    by_shot: dict[str, list[dict]] = {}
    for l in sb.narration_lines(board):
        by_shot.setdefault(l["shot"], []).append(l)
    rules = sb.narration_rules(board)

    def min_len(s):
        """A shot's shortest length: its designed length, or with min_clip set (a tight cut),
        just min_still for a still and min_clip for a moving shot."""
        if min_clip is not None:
            return min_still if s["method"] in ("KB", "EDIT") else min_clip
        m = float(s["duration_s"])
        return max(m, min_still) if s["method"] in ("KB", "EDIT") else m

    # blocks
    blocks: list[dict] = []
    for s in shots:
        if s["id"] in silent:
            blocks.append({"kind": "silent", "shots": [s]})
        elif s["id"] in by_shot or not blocks or blocks[-1]["kind"] == "silent":
            blocks.append({"kind": "voice", "shots": [s]})
        else:
            blocks[-1]["shots"].append(s)

    t, shot_t, line_t, silences = 0.0, {}, {}, []
    for i, blk in enumerate(blocks):
        mins = [min_len(s) for s in blk["shots"]]
        need = sum(mins)
        lines = [l for s in blk["shots"] for l in by_shot.get(s["id"], [])]
        if blk["kind"] == "silent":
            # the silence spans tail (before) + these shots + lead (after); keep it as long as it was
            old = [hi - lo for lo, hi in rules["silences"]
                   if lo - sb.EPS <= blk["shots"][0]["start_s"] < hi]
            if min_clip is None:          # a tight cut lets the silence shrink to the shot's minimum
                need = max(need, (old[0] if old else 0) - tail - lead)
        elif lines:
            cur = t + lead
            for k, l in enumerate(lines):
                if k:
                    cur += tail + lead           # a breath between two lines in one block
                line_t[l["id"]] = round(cur, 2)
                cur += length[l["id"]]
            need = max(need, cur + tail - t)
        scale = need / sum(mins)
        start = t
        for s, m in zip(blk["shots"], mins):
            d = round(m * scale, 2)
            shot_t[s["id"]] = (round(start, 2), d)
            start += d
        if blk["kind"] == "silent":
            silences.append([round(t, 2), round(start, 2)])
        t = round(start, 2)
    for s in end_card:
        shot_t[s["id"]] = (t, float(s["duration_s"]))
        t = round(t + s["duration_s"], 2)

    rows = [Row(s["id"], (s["start_s"], s["start_s"] + s["duration_s"]),
                (shot_t[s["id"]][0], round(shot_t[s["id"]][0] + shot_t[s["id"]][1], 2)),
                [l["id"] for l in by_shot.get(s["id"], [])]) for s in board["shots"]]
    return {"shots": shot_t, "lines": line_t, "silences": silences, "total": t}, rows


def remap(board: dict, shot_t: dict, x: float) -> float:
    """Move an old time to the new timeline: same fraction of the same shot."""
    for s in board["shots"]:
        a, d = s["start_s"], s["duration_s"]
        if a - sb.EPS <= x <= a + d + sb.EPS:
            na, nd = shot_t[s["id"]]
            return round(na + (x - a) / d * nd, 2)
    return x


def set_end_card(board: dict, seconds: float) -> None:
    """Shorten or lengthen the end card, scaling its text lines to fit (order and roles kept)."""
    end = next(s for s in board["shots"] if s["timeline"] == "end_card")
    k = seconds / end["duration_s"]
    for l in board.get("end_card", {}).get("lines", []):
        l["start_s"] = round(end["start_s"] + (l["start_s"] - end["start_s"]) * k, 2)
        l["end_s"] = round(end["start_s"] + (l["end_s"] - end["start_s"]) * k, 2)
    end["duration_s"] = seconds


def apply(board: dict, timing: dict) -> dict:
    shot_t = timing["shots"]
    end_old = next((s["start_s"] for s in board["shots"] if s["timeline"] == "end_card"), None)
    for c in board.get("music_cues", []):
        c["start_s"], c["end_s"] = remap(board, shot_t, c["start_s"]), remap(board, shot_t, c["end_s"])
    if end_old is not None:
        end_new = next(shot_t[s["id"]][0] for s in board["shots"] if s["timeline"] == "end_card")
        for l in board.get("end_card", {}).get("lines", []):
            l["start_s"] = round(l["start_s"] - end_old + end_new, 2)
            l["end_s"] = round(l["end_s"] - end_old + end_new, 2)
    for s in board["shots"]:
        s["start_s"], s["duration_s"] = shot_t[s["id"]]
    for l in board["narration"]:
        l["start_s"] = timing["lines"][l["id"]]
    board.setdefault("narration_rules", dict(sb.narration_rules(board)))["silences"] = timing["silences"]
    board["duration_target_s"] = timing["total"]
    return board


def table(rows: list[Row], timing: dict, length: dict, est: set) -> str:
    out = [f"{'shot':5} {'old':>13} {'new':>15} {'len':>6}  lines"]
    for r in rows:
        lines = ", ".join(f"{i} @{timing['lines'][i]:.2f} ({length[i]:.2f}s{'~' if i in est else ''})"
                          for i in r.lines)
        out.append(f"{r.shot:5} {r.old[0]:6.2f}-{r.old[1]:<6.2f} {r.new[0]:7.2f}-{r.new[1]:<7.2f} "
                   f"{r.new[1] - r.new[0]:6.2f}  {lines}")
    out.append(f"film: {rows[-1].old[1]:g} s -> {timing['total']:g} s; silences {timing['silences']}")
    if est:
        out.append(f"~ = estimated (not voiced yet): {', '.join(sorted(est))}. Run retime again after voicing.")
    return "\n".join(out)


def cmd_retime(args) -> int:
    from pipeline.audio import narration
    board, path = args.board, Path(args.storyboard)
    manifest = narration.write_manifest(board)
    length, est = lengths(board, manifest)
    params = board["providers"]["narration"]["params"]
    if args.tempo:                       # lengths were measured at the current pace
        now = float(params.get("tempo") or 1.0)
        length = {k: round(v * now / args.tempo, 2) for k, v in length.items()}
        params["tempo"] = args.tempo
    if args.end_card:
        set_end_card(board, args.end_card)
    timing, rows = plan(board, length, lead=args.lead, tail=args.tail, min_still=args.min_still,
                        min_clip=args.min_clip)
    print(table(rows, timing, length, est))
    if not args.apply:
        print("\nNothing changed. Add --apply to write this into storyboard.json.")
        return 0
    if est and not args.allow_estimates:
        print(f"\nNot applied: {', '.join(sorted(est))} not voiced yet. Voice them first "
              "(python -m pipeline narration --all) or pass --allow-estimates.")
        return 1
    apply(board, timing)
    rep = sb.validate(board)
    if rep.errors:
        print("\nNot applied; the result would be invalid:\n  " + "\n  ".join(map(str, rep.errors)))
        return 1
    sb.save(board, path)
    print(f"\nApplied. storyboard.json now runs {timing['total']:g} s.")
    return 0


def make(board: dict, manifest: dict | None, tempo: float | None = None, lead: float = LEAD_S,
         tail: float = TAIL_S, min_still: float = MIN_STILL_S, min_clip: float | None = None,
         end_card: float | None = None) -> tuple[dict, dict, list[Row], dict, set]:
    """The whole retime on a copy of the board: (new board, timing, rows, lengths, estimated ids).
    Used by the Studio; the CLI does the same steps in place."""
    import copy
    b = copy.deepcopy(board)
    length, est = lengths(b, manifest)
    params = b["providers"]["narration"]["params"]
    if tempo:
        now = float(params.get("tempo") or 1.0)
        length = {k: round(v * now / tempo, 2) for k, v in length.items()}
        if abs(tempo - 1.0) < 1e-3:
            params.pop("tempo", None)
        else:
            params["tempo"] = tempo
    if end_card:
        set_end_card(b, end_card)
    timing, rows = plan(b, length, lead=lead, tail=tail, min_still=min_still, min_clip=min_clip)
    apply(b, timing)
    return b, timing, rows, length, est
