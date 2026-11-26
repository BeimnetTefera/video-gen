"""Command line interface.

Commands are thin wrappers: they parse arguments and call functions inside
the pipeline modules, so the Gradio app (step 13) can call the same functions.

Every command is declared once in COMMANDS. Until its step is built, a command
prints which step will build it and exits with code NOT_BUILT.

Before any command runs, storyboard.json is validated (except for commands that
don't need it, like setup and keys). A broken storyboard stops everything.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from dataclasses import dataclass, field
from typing import Callable

NOT_BUILT = 3  # exit code for a command whose step isn't built yet


@dataclass
class Command:
    name: str
    help: str
    module: str          # which pipeline module owns it
    step: str            # PLAN.md step that builds it
    per_shot: bool = False   # generating command: gets --shot / --all / --force
    add_args: Callable[[argparse.ArgumentParser], None] | None = None
    handler: str | None = None   # "module:function", imported only when run; None = not built
    needs_storyboard: bool = True  # validate storyboard.json before running
    aliases: list[str] = field(default_factory=list)


def _id_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("id", help="shot or character id, e.g. S03 or R1")


def _direct_args(p: argparse.ArgumentParser) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--new", action="store_true", help="interview me to draft a new storyboard")
    g.add_argument("--edit", metavar="INSTRUCTION", help="change the storyboard, e.g. \"shorten S07\"")


def _characters_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--import", dest="import_refs", action="store_true",
                   help="register the images in references/ as approved")
    p.add_argument("--id", help="generate one character sheet, e.g. R1, or 'all'")
    p.add_argument("--force", action="store_true", help="regenerate even if cached")


def _music_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--choose", metavar="ID", help="pick a track as the score, e.g. kaggle-c2, hf-1a2b3c4d, import-...")
    p.add_argument("--reason", help="why you chose it (goes into EXPERIMENTS.md)")
    p.add_argument("--start", type=float, default=0.0, metavar="SECONDS", help="start the track this far in (cut)")
    p.add_argument("--mock", action="store_true", help="make placeholder beds even if music is set to real")


def _keyframes_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--ratio", choices=["9:16", "16:9", "both"], default="both")


def _critic_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--shots", metavar="IDS", help="several shots, comma separated, e.g. S06,S12c")
    p.add_argument("--judge-only", action="store_true",
                   help="only judge the pictures the film uses now; generate nothing")
    p.add_argument("--attempts", type=int, metavar="N", help="tries per shot (default 3)")


def _shots_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--kaggle-pack", action="store_true",
                   help="zip storyboard + WAN keyframes for notebooks/wan_shots.ipynb, then stop")


def _kaggle_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("action", choices=["send", "check", "fetch", "run"],
                   help="send: upload + start; check: status (merges when done); fetch: download + merge; "
                        "run: send and wait")
    p.add_argument("job", choices=["wan", "music"], help="wan: moving shots; music: score candidates")


def _translate_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--to", required=True, metavar="LANG", help="language code, e.g. am (Amharic)")
    p.add_argument("--force", action="store_true", help="redo lines that already have a translation")
    p.add_argument("--engine", choices=["addis", "gemini"],
                   help="who translates (default: Addis AI for am/om/ti when ADDIS_API_KEY is set, else Gemini)")


def _merge_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("path", help="folder of outputs downloaded from Kaggle")


def _setup_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--category", choices=["text", "tts", "image", "gpu", "models", "local"],
                   help="set up only one category")


def _keys_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--test", action="store_true", help="also run each provider's test call")
    p.add_argument("--check-links", action="store_true",
                   help="check every signup/key link resolves and record it in the catalog")


def _assemble_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--force", action="store_true", help="rebuild both films even if nothing changed")
    p.add_argument("--draft", metavar="NAME", help="quick 480p cut in both shapes to outputs/film/NAME_16x9.mp4 and NAME_9x16.mp4 (finals untouched)")


def _manual_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--images", metavar="DIR", help="folder holding the hand-made pictures named in assets/manual/mapping.json")
    p.add_argument("--veo", metavar="DIR", help="folder holding the hand-made clips")


def _retime_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--apply", action="store_true", help="write the new timeline into storyboard.json")
    p.add_argument("--lead", type=float, default=0.5, help="seconds of picture before a line starts (default 0.5)")
    p.add_argument("--tail", type=float, default=0.7, help="seconds after a line ends before the next shot (default 0.7)")
    p.add_argument("--min-still", type=float, default=3.0, help="shortest a still may be on screen (default 3)")
    p.add_argument("--allow-estimates", action="store_true", help="apply even if some lines aren't voiced yet")
    p.add_argument("--tempo", type=float, help="voice pace, e.g. 1.25 (applied locally, no new voice requests)")
    p.add_argument("--min-clip", type=float, help="tight cut: shots may shrink to this (moving) / --min-still (stills)")
    p.add_argument("--end-card", type=float, help="end card length in seconds (its lines are scaled to fit)")


def _film_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--report", action="store_true", help="show cache hits vs regenerated per stage")


COMMANDS: list[Command] = [
    # Core
    Command("validate", "check storyboard.json against the schema", "core", "2",
            handler="pipeline.core.storyboard:cmd_validate", needs_storyboard=False),
    Command("status", "table of every shot: status, keyframe, clip, narration", "core", "3",
            handler="pipeline.core.status:cmd_status"),
    Command("approve", "mark a shot or character approved", "core", "3", add_args=_id_arg,
            handler="pipeline.core.status:cmd_approve"),
    Command("redo", "mark a shot or character for regeneration", "core", "3", add_args=_id_arg,
            handler="pipeline.core.status:cmd_redo"),
    Command("setup", "add your own free API keys, step by step", "core", "3b", needs_storyboard=False,
            add_args=_setup_args, handler="pipeline.core.setup:cmd_setup"),
    Command("keys", "show which keys are set and where to get missing ones", "core", "3b",
            needs_storyboard=False, add_args=_keys_args, handler="pipeline.core.setup:cmd_keys"),
    Command("smoke", "one cheap test call per real provider", "core", "11",
            handler="pipeline.core.proof:cmd_smoke"),
    Command("costs", "write COSTS.md from runs.jsonl", "core", "11",
            handler="pipeline.core.proof:cmd_costs"),
    # Director
    Command("direct", "story agent: edit the storyboard or draft a new one", "director", "4",
            add_args=_direct_args, handler="pipeline.director.direct:cmd_direct"),
    # Characters
    Command("characters", "import or generate character reference sheets", "characters", "5",
            add_args=_characters_args, handler="pipeline.characters.sheets:cmd_characters"),
    # Audio
    Command("narration", "one voice file per narration line", "audio", "6", per_shot=True,
            handler="pipeline.audio.narration:cmd_narration"),
    Command("retime", "rebuild shot and line times from the real narration lengths", "audio", "N",
            add_args=_retime_args, handler="pipeline.core.retime:cmd_retime"),
    Command("translate", "draft the narration in another language (you review it)", "audio", "6",
            add_args=_translate_args, handler="pipeline.audio.translate:cmd_translate"),
    Command("subtitles", "build the SRT from narration timings", "audio", "6",
            handler="pipeline.audio.subtitles:cmd_subtitles"),
    Command("radio-cut", "narration over a black screen, to test the story by ear", "audio", "6",
            handler="pipeline.audio.radio_cut:cmd_radio_cut"),
    Command("music", "make or choose the score", "audio", "7", add_args=_music_args,
            handler="pipeline.audio.music:cmd_music"),
    Command("kaggle", "run a GPU notebook on your Kaggle account: send, check, fetch, run", "core", "9",
            add_args=_kaggle_args, handler="pipeline.core.kaggle_runner:cmd_kaggle"),
    Command("merge-kaggle", "bring in clips, music and logs downloaded from Kaggle", "core", "7",
            add_args=_merge_args, handler="pipeline.core.merge:cmd_merge_kaggle"),
    # Scenes
    Command("keyframes", "still image per shot, both aspect ratios", "scenes", "8",
            per_shot=True, add_args=_keyframes_args, handler="pipeline.scenes.keyframes:cmd_keyframes"),
    Command("critic", "a vision model checks keyframes against the rules; failures are redone", "scenes",
            "C", per_shot=True, add_args=_critic_args, handler="pipeline.scenes.critic:cmd_critic"),
    Command("manual", "import hand-made pictures and clips (Gemini app, Veo) for their shots", "scenes", "M",
            add_args=_manual_args, handler="pipeline.scenes.manual:cmd_manual"),
    Command("shots", "moving clip per shot: Wan clip or Ken Burns", "scenes", "9", per_shot=True,
            add_args=_shots_args, handler="pipeline.scenes.shots:cmd_shots"),
    # Mixer
    Command("assemble", "edit the final film in both aspect ratios", "mixer", "10",
            add_args=_assemble_args, handler="pipeline.mixer.assemble:cmd_assemble"),
    Command("film", "run every stage in order, from validate to assemble", "mixer", "10",
            add_args=_film_args, handler="pipeline.mixer.film:cmd_film"),
    # Studio
    Command("studio", "open the Studio web app at http://127.0.0.1:7860", "core", "13",
            handler="pipeline.cli:cmd_studio"),
]


def _add_per_shot_args(p: argparse.ArgumentParser) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--shot", metavar="ID", help="only this shot, e.g. S03")
    g.add_argument("--all", action="store_true", help="every shot (default)")
    p.add_argument("--force", action="store_true", help="regenerate even if cached")


def _not_built(cmd: Command) -> Callable[[argparse.Namespace], int]:
    def run(_args: argparse.Namespace) -> int:
        print(f"'{cmd.name}' ({cmd.module}) is not built yet. It arrives in PLAN.md step {cmd.step}.")
        return NOT_BUILT
    return run


def _resolve(cmd: Command) -> Callable[[argparse.Namespace], int]:
    if not cmd.handler:
        return _not_built(cmd)
    module, func = cmd.handler.split(":")
    return getattr(importlib.import_module(module), func)


def build_parser() -> argparse.ArgumentParser:
    from pipeline.core.storyboard import STORYBOARD_PATH

    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="The 20 Birr film studio: storyboard.json in, finished film out.",
    )
    parser.add_argument("--storyboard", default=str(STORYBOARD_PATH), metavar="PATH",
                        help="storyboard file to use (default: storyboard.json)")
    sub = parser.add_subparsers(dest="command", metavar="<command>", required=True)
    for cmd in COMMANDS:
        p = sub.add_parser(cmd.name, help=f"[{cmd.module}] {cmd.help}", description=cmd.help)
        if cmd.per_shot:
            _add_per_shot_args(p)
        if cmd.add_args:
            cmd.add_args(p)
        p.set_defaults(cmd=cmd)
    return parser


def cmd_studio(_args) -> int:
    import app
    app.main()
    return 0


def _utf8_output() -> None:
    # Windows consoles default to a legacy code page; Amharic text needs UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)
    cmd: Command = args.cmd
    if cmd.needs_storyboard:
        from pipeline.core.storyboard import StoryboardError, load
        try:
            args.board = load(args.storyboard)
        except StoryboardError as e:
            print(e)
            return 1
    return _resolve(cmd)(args)
