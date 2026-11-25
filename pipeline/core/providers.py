"""Provider registry: returns the mock or real provider for each stage.

storyboard.json says which mode each stage wants (providers.<stage>.mode).
Modules register their implementations with @register(stage, mode). When a
stage asks for "real" but the user's key is missing, the studio falls back to
mock and says which key would unlock it. The film always assembles.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pipeline.core import config

STAGES = ["director", "characters", "narration", "music", "keyframes", "motion", "mixer"]

# Which keys each stage needs in real mode. Step 3b moves this, with signup
# links, into providers_catalog.json.
STAGE_KEYS: dict[str, list[str]] = {
    "director": ["GEMINI_API_KEY"],
    "characters": ["CF_ACCOUNT_ID", "CF_API_TOKEN"],
    "narration": ["GEMINI_API_KEY"],
    "music": ["KAGGLE_USERNAME", "KAGGLE_KEY"],
    "keyframes": ["CF_ACCOUNT_ID", "CF_API_TOKEN"],
    "motion": ["KAGGLE_USERNAME", "KAGGLE_KEY"],
    "mixer": [],
}

_REGISTRY: dict[tuple[str, str], Callable[[dict], Any]] = {}


def register(stage: str, mode: str):
    """Class decorator: @register("narration", "mock")."""
    if stage not in STAGES or mode not in ("mock", "real"):
        raise ValueError(f"unknown stage/mode: {stage}/{mode}")

    def deco(factory):
        _REGISTRY[(stage, mode)] = factory
        return factory
    return deco


@dataclass
class Choice:
    stage: str
    requested: str          # what storyboard.json asked for
    mode: str               # what will actually run
    reason: str | None      # why they differ, if they do
    config: dict            # the providers.<stage> block
    provider: Any = None    # the instance, if one is registered


def choose(board: dict, stage: str, env_path: Path | None = None) -> Choice:
    """Decide mock or real for a stage, without needing an implementation yet."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage '{stage}'")
    cfg = board["providers"][stage]
    requested = cfg["mode"]
    if requested == "real":
        missing = [k for k in STAGE_KEYS[stage] if not config.get_key(k, env_path)]
        if missing:
            return Choice(stage, requested, "mock",
                          f"{stage} is set to real, but {', '.join(missing)} is missing. "
                          f"Running in mock mode. Add your key with: python -m pipeline setup",
                          cfg)
    return Choice(stage, requested, requested, None, cfg)


def get(board: dict, stage: str, env_path: Path | None = None) -> Choice:
    """choose() plus an instance of the registered provider for that mode."""
    choice = choose(board, stage, env_path)
    factory = _REGISTRY.get((stage, choice.mode))
    if factory is None:
        raise LookupError(f"no {choice.mode} provider registered for '{stage}' yet")
    choice.provider = factory(choice.config)
    return choice
