"""Subtitles: an SRT built from the narration manifest's real timings.

Rules: at most 2 lines per cue, about 40 characters per line. A narration line
too long for one cue is split at word boundaries into several cues, with time
shared in proportion to their length. Each cue stays on screen a little after
the voice ends (HOLD_S), but never into the next line.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from pipeline.core import paths, runlog
from pipeline.audio import narration

MAX_CHARS = 40
MAX_LINES = 2
HOLD_S = 0.4
MIN_GAP_S = 0.05


def wrap(text: str) -> list[str]:
    return textwrap.wrap(text, width=MAX_CHARS, break_long_words=False) or [""]


def chunks(text: str) -> list[str]:
    """Split text into cue-sized pieces of at most MAX_LINES wrapped lines, preferring sentence breaks."""
    lines = wrap(text)
    if len(lines) <= MAX_LINES:
        return ["\n".join(lines)]
    # Prefer splitting after a sentence end, if both halves fit.
    for sep in (". ", "? ", "! ", ", "):
        if sep in text:
            head, tail = text.split(sep, 1)
            head += sep.strip()
            if len(wrap(head)) <= MAX_LINES:
                return ["\n".join(wrap(head))] + chunks(tail)
    return ["\n".join(lines[:MAX_LINES])] + chunks(" ".join(lines[MAX_LINES:]))


def stamp(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def cues(manifest: dict, texts: dict[str, str] | None = None) -> list[tuple[float, float, str]]:
    """(start, end, text) for every cue. texts overrides the spoken text per shot (other language)."""
    lines = sorted(manifest["lines"], key=lambda l: l["start_s"])   # lines can be added anywhere
    out = []
    for i, l in enumerate(lines):
        nxt = lines[i + 1]["start_s"] if i + 1 < len(lines) else float("inf")
        text = (texts or {}).get(l["shot_id"], l["text"])
        pieces = chunks(text)
        total_chars = sum(len(p) for p in pieces)
        # If the voice runs into the next line, squeeze this line's cues to fit before it,
        # so cues never overlap or end before they start. (narration warns about the overrun.)
        room = nxt - MIN_GAP_S - l["start_s"]
        span = min(l["duration_s"], room)
        t = l["start_s"]
        for j, piece in enumerate(pieces):
            share = span * len(piece) / total_chars
            end = t + share + (HOLD_S if j == len(pieces) - 1 else 0)
            end = min(end, nxt - MIN_GAP_S)
            out.append((round(t, 3), round(end, 3), piece))
            t += share
    return out


def to_srt(items: list[tuple[float, float, str]]) -> str:
    return "\n".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n" for i, (a, b, text) in enumerate(items, 1))


def subtitle_texts(board: dict) -> dict[str, str] | None:
    """Text per shot in subtitle_language, when it differs from the spoken language."""
    lang = board["subtitle_language"]
    if lang == board["language"]:
        return None
    from pipeline.core import storyboard as sb
    return {l["id"]: narration.line_text(l, lang) for l in sb.narration_lines(board)}


def build(board: dict, out_dir: Path | None = None) -> tuple[Path, bool]:
    out_dir = Path(out_dir or paths.SUBTITLES)
    out_dir.mkdir(parents=True, exist_ok=True)
    srt = to_srt(cues(narration.read_manifest(), subtitle_texts(board)))
    path = out_dir / f"subtitles_{board['subtitle_language']}.srt"
    unchanged = path.is_file() and path.read_text(encoding="utf-8") == srt
    if not unchanged:
        path.write_text(srt, encoding="utf-8")
    runlog.append(module="audio", stage="subtitles", model="local", cache_hit=unchanged, output=path,
                  params={"language": board["subtitle_language"], "max_chars": MAX_CHARS})
    return path, unchanged


def cmd_subtitles(args) -> int:
    try:
        path, unchanged = build(args.board)
    except narration.NarrationError as e:
        print(e)
        return 1
    print(f"{'unchanged' if unchanged else 'written'}: {path.relative_to(paths.OUTPUTS.parent)}")
    print(path.read_text(encoding="utf-8"))
    return 0
