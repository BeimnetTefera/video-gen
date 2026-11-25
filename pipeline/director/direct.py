"""The Director's two flows: edit the storyboard, or interview for a new one.

Both follow the same safety path:
  ask the model -> parse -> validate (one repair attempt) -> show diff -> 'yes' -> save
Nothing is written unless the result is valid AND the user types yes. The old
version always goes to storyboard_history/ first (storyboard.save does that).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import requests

from pipeline.core import config, retry
from pipeline.core import providers as registry
from pipeline.core import storyboard as sb
from pipeline.director import prompts
from pipeline.director import providers as _director_providers  # noqa: F401  registers mock + real
from pipeline.director.diff import Change, diff, format_diff
from pipeline.director.providers import Conversation, Reply

MAX_REPAIRS = 1


@dataclass
class Proposal:
    reply: Reply | None
    changes: list[Change] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)   # set if no usable storyboard came back
    mode: str = "mock"
    fallback_reason: str | None = None

    @property
    def usable(self) -> bool:
        return self.reply is not None and not self.problems


def parse_reply(text: str) -> tuple[Reply | None, list[str]]:
    """Turn the model's text into a Reply, or a list of problems to send back."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as e:
        return None, [f"not valid JSON: {e.msg} at line {e.lineno}"]
    if not isinstance(data, dict) or not isinstance(data.get("storyboard"), dict):
        return None, ["reply must be an object with a 'storyboard' object"]
    reply = Reply(storyboard=data["storyboard"], summary=str(data.get("summary", "")).strip(),
                  questions=[str(q) for q in data.get("questions") or []], raw=text)
    report = sb.validate(reply.storyboard)
    return reply, [str(e) for e in report.errors]


def propose(board: dict, user_text: str, stage: str) -> Proposal:
    """Ask the Director for a new storyboard. Never saves anything."""
    choice = registry.get(board, "director")
    schema = json.dumps(sb.load_schema(), separators=(",", ":"))
    current = json.dumps(board, indent=1, ensure_ascii=False)
    if stage == "edit":
        first = prompts.EDIT_TEMPLATE.format(schema=schema, storyboard=current, instruction=user_text)
    else:
        first = prompts.DRAFT_TEMPLATE.format(schema=schema, storyboard=current, answers=user_text)

    convo = Conversation(prompts.SYSTEM_PROMPT, [("user", first)])
    reply, problems = None, []
    for attempt in range(MAX_REPAIRS + 1):
        text = choice.provider.ask(convo, board, stage)
        reply, problems = parse_reply(text)
        if not problems:
            break
        if attempt < MAX_REPAIRS:
            convo.turns += [("model", text),
                            ("user", prompts.REPAIR_TEMPLATE.format(problems="\n".join(f"- {p}" for p in problems)))]

    p = Proposal(reply, mode=choice.mode, fallback_reason=choice.reason, problems=problems)
    if p.usable:
        p.changes = diff(board, reply.storyboard)
    return p


def review_and_save(p: Proposal, path: Path, confirm: Callable[[str], str], out: Callable[[str], None]) -> int:
    """Show what the Director proposes; save only on an exact 'yes'."""
    if p.fallback_reason:
        out(p.fallback_reason)
    if not p.usable:
        out("The Director's reply couldn't be used, so nothing changed:")
        for prob in p.problems[:10]:
            out(f"  - {prob}")
        return 1

    out(f"Director ({p.mode}): {p.reply.summary or '(no summary)'}")
    if p.reply.questions:
        out("\nThe Director needs answers before it can do this fully:")
        for q in p.reply.questions:
            out(f"  ? {q}")
        out("Answer them in a new instruction: python -m pipeline direct --edit \"...\"")

    out("\n" + format_diff(p.changes))
    if not p.changes:
        return 0

    if confirm("\nType yes to save this version (anything else cancels): ").strip().lower() != "yes":
        out("Not saved. storyboard.json is unchanged.")
        return 0
    backup = sb.save(p.reply.storyboard, path)
    out(f"Saved {Path(path).name}." + (f" Previous version kept at {backup.relative_to(backup.parents[1])}." if backup else ""))
    return 0


def run_edit(board: dict, instruction: str, path: Path,
             confirm: Callable[[str], str] = input, out: Callable[[str], None] = print) -> int:
    return review_and_save(propose(board, instruction, "edit"), path, confirm, out)


def interview(ask: Callable[[str], str] = input, out: Callable[[str], None] = print) -> dict[str, str]:
    out("New story interview. Answer in your own words; only real facts for real events.\n")
    answers = {}
    for key, question in prompts.INTERVIEW:
        answers[key] = ask(f"{question}\n> ").strip()
    return answers


def run_new(board: dict, path: Path, ask: Callable[[str], str] = input,
            confirm: Callable[[str], str] | None = None, out: Callable[[str], None] = print) -> int:
    answers = interview(ask, out)
    text = "\n".join(f"{k}: {v or '(no answer)'}" for k, v in answers.items())
    p = propose(board, text, "draft")
    if p.usable and p.changes:
        shots = p.reply.storyboard["shots"]
        out(f"\nDraft: {len(shots)} shots, "
            f"{shots[-1]['start_s'] + shots[-1]['duration_s']:g} s")
        for s in shots:
            out(f"  {s['id']:5} {s['timeline']:8} {s['duration_s']:>4g}s  {s['reason']}")
    return review_and_save(p, path, confirm or ask, out)


def cmd_direct(args) -> int:
    path = Path(args.storyboard)
    try:
        if args.edit:
            return run_edit(args.board, args.edit, path)
        if args.new:
            return run_new(args.board, path)
    except (retry.PermanentError, RuntimeError, requests.RequestException) as e:
        msg = str(e)
        for secret in config.secret_values():
            msg = msg.replace(secret, "***")
        print(f"The Director call failed: {msg}\nNothing was saved. Details are in runs.jsonl.")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Nothing was saved.")
        return 130
    print('Use --edit "instruction" to change the storyboard, or --new to draft a new story.')
    return 2
