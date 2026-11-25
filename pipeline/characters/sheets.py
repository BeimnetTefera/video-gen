"""Character reference sheets: import the author's images, or generate them.

Every keyframe of a shot that shows R1-R4 is conditioned on that character's
reference image, so these images decide how consistent the film looks.
storyboard.json records, per character, which image is the reference and its
content hash, so replacing an image automatically invalidates every keyframe
that used it (see core/cache.py).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pipeline.core import cache, imagegen, paths
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.core.status import StatusError, find

SEED_BASE = 500  # character seeds: 501, 502, ... by position, stable across runs

PROMPT_TEMPLATE = (
    "Character reference image for a film. {description}. "
    "Whole figure clearly visible, facing the camera, relaxed and calm expression, "
    "plain light-grey studio background, soft even daylight, sharp focus on faces and clothing. "
    "{constraints}"
)


def _root() -> Path:
    return sb.ROOT   # one place to point at another project root (tests)


def character_prompt(board: dict, char: dict) -> str:
    return PROMPT_TEMPLATE.format(description=char["description"],
                                  constraints=board["style_blocks"]["global_constraints"])


def _rel(path: Path) -> str:
    return Path(path).resolve().relative_to(_root().resolve()).as_posix()


# ---------- import ----------

def import_references(board: dict) -> list[tuple[str, str]]:
    """Mark every character whose reference image exists as approved, with its hash.

    Returns (id, message) rows. Missing images are reported, not invented.
    """
    rows = []
    for c in board["characters"]:
        f = _root() / c["reference"]
        if not f.is_file():
            rows.append((c["id"], f"missing: put the image at {c['reference']}"))
            continue
        h = cache.file_hash(f)
        changed = c.get("reference_hash") not in (None, h)
        c["reference_hash"], c["status"] = h, "approved"
        rows.append((c["id"], f"approved {c['reference']} (sha256 {h[:12]})"
                     + ("  [image changed since last import]" if changed else "")))
        record_provenance(c, source=None)
    return rows


# ---------- generate ----------

def generate(board: dict, char_id: str, force: bool = False) -> tuple[str, bool]:
    """Generate one reference sheet. Returns (message, cache_hit). Updates board in memory."""
    kind, char = find(board, char_id)
    if kind != "character":
        raise StatusError(f"{char_id} is a shot, not a character. Characters are "
                          + ", ".join(c["id"] for c in board["characters"]))
    if char["status"] == "approved" and not force:
        raise StatusError(f"{char['id']} already has an approved reference ({char['reference']}). "
                          f"Use --force to generate a new one, or 'redo {char['id']}' first.")
    force = force or char["status"] == "needs_redo"

    choice = registry.get(board, "characters")
    cfg = choice.config
    width = int(cfg["params"].get("width", 768))
    height = int(cfg["params"].get("height", 1024))
    seed = SEED_BASE + board["characters"].index(char) + 1
    prompt = character_prompt(board, char)
    inputs = {"prompt": prompt, "model": cfg["model"] if choice.mode == "real" else "mock",
              "params": cfg["params"], "seed": seed, "size": [width, height]}
    out = cache.output_path(paths.CHARACTERS, char["id"], inputs, "png")
    req = imagegen.ImageRequest(prompt, width, height, seed, label=f"{char['id']} {char['label']}")
    log = {"module": "characters", "stage": "reference_sheet", "shot_id": char["id"],
           "model": inputs["model"], "params": cfg["params"], "seed": seed}

    result = cache.get_or_generate(out, lambda tmp: imagegen.run(choice.provider, req, tmp, log),
                                   log=log, force=force)
    char["reference"] = _rel(result.path)
    char["reference_hash"] = cache.file_hash(result.path)
    if not (result.cache_hit and char["status"] == "approved"):
        char["status"] = "generated"
    record_provenance(char, source=f"generated with {inputs['model']} ({choice.mode} mode), seed {seed}")
    note = f" ({choice.reason})" if choice.reason else ""
    return (f"{char['id']}: {'cache hit' if result.cache_hit else 'generated'} {char['reference']}{note}",
            result.cache_hit)


# ---------- provenance in ETHICS.md ----------

ETHICS_HEADING = "## Reference image provenance"


def record_provenance(char: dict, source: str | None, ethics_path: Path | None = None) -> None:
    """Keep one line per character under the provenance heading, updated in place."""
    path = Path(ethics_path or _root() / "ETHICS.md")
    if not path.is_file():
        return
    marker = f"<!-- ref:{char['id']} -->"
    how = source or "imported by the author. SOURCE AND TERMS: fill in (who made it, which tool, licence)"
    line = (f"- {marker} **{char['id']}** ({char['label']}): `{char['reference']}`, "
            f"sha256 `{(char.get('reference_hash') or '')[:12]}`, {how}. Recorded {date.today().isoformat()}.")
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = [l for l in lines if marker not in l]
    if ETHICS_HEADING not in lines:
        lines += ["", ETHICS_HEADING]
    i = lines.index(ETHICS_HEADING) + 1
    while i < len(lines) and lines[i].startswith("- <!-- ref:") and lines[i] < line:
        i += 1
    lines.insert(i, line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------- command ----------

def cmd_characters(args) -> int:
    board, path = args.board, Path(args.storyboard)
    try:
        if args.import_refs:
            rows = import_references(board)
            for cid, msg in rows:
                print(f"{cid}: {msg}")
            if not any(m.startswith("approved") for _, m in rows):
                print("Nothing imported. Add images to references/ with the names above, "
                      "or generate them: python -m pipeline characters --id all")
                return 0
        elif args.id:
            ids = [c["id"] for c in board["characters"]] if args.id.lower() == "all" else [args.id]
            for cid in ids:
                print(generate(board, cid, force=args.force)[0])
        else:
            print("Use --import to register images in references/, or --id R1 (or --id all) to generate.")
            return 2
    except StatusError as e:
        print(e)
        return 1
    except Exception as e:  # provider failures: report cleanly, keep what's done
        sb.save(board, path)
        print(f"Character generation failed: {type(e).__name__}: {e}\nDetails are in runs.jsonl.")
        return 1
    sb.save(board, path)
    print("Review the images, then: python -m pipeline approve R1  (or redo R1)")
    return 0
