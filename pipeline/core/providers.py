"""Provider registry: returns the mock or real provider for each stage.

storyboard.json says which mode each stage wants (providers.<stage>.mode);
providers_catalog.json says which keys or tools real mode needs.
Modules register their implementations with @register(stage, mode). When a
stage asks for "real" but the user's key is missing, the studio falls back to
mock and says which key would unlock it. The film always assembles.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pipeline.core import catalog, config

STAGES = ["director", "characters", "narration", "music", "keyframes", "motion", "mixer"]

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
        reason = missing_requirement(stage, env_path)
        if reason:
            return Choice(stage, requested, "mock", reason, cfg)
    return Choice(stage, requested, requested, None, cfg)


def missing_requirement(stage: str, env_path: Path | None = None) -> str | None:
    """Why real mode can't run for a stage, with where to fix it. None if it can."""
    _, prov = catalog.for_stage(stage)
    test = prov.get("test") or {}
    if "local_command" in test:
        exe = test["local_command"][0]
        if not shutil.which(exe):
            return (f"{stage} is set to real, but {prov['name']} isn't installed. "
                    f"Running in mock mode. Install: {prov['how_to'][0]}")
        return None
    missing = [k for k in catalog.env_names(prov) if not config.get_key(k, env_path)]
    if missing:
        return (f"{stage} is set to real, but {', '.join(missing)} is missing. Running in mock mode. "
                f"Get a free key at {prov['key_url']}, then run: python -m pipeline setup")
    return None


def get(board: dict, stage: str, env_path: Path | None = None) -> Choice:
    """choose() plus an instance of the registered provider for that mode."""
    choice = choose(board, stage, env_path)
    factory = _REGISTRY.get((stage, choice.mode))
    if factory is None:
        raise LookupError(f"no {choice.mode} provider registered for '{stage}' yet")
    choice.provider = factory(choice.config)
    return choice
