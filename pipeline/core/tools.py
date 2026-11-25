"""Find local command line tools (ffmpeg, ffprobe) reliably on every OS.

On Windows a fresh install often isn't visible to terminals that were already
open (they keep the old PATH). So besides the current PATH we also read the
PATH saved in the registry, and look in winget's install folder.
"""

from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path

OVERRIDES = {"ffmpeg": "FFMPEG_BINARY", "ffprobe": "FFPROBE_BINARY"}


def _registry_path() -> list[str]:
    """User + machine PATH as saved now, not as this process inherited it."""
    if sys.platform != "win32":
        return []
    import winreg
    dirs = []
    for root, sub in ((winreg.HKEY_CURRENT_USER, "Environment"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(root, sub) as k:
                value, _ = winreg.QueryValueEx(k, "Path")
                dirs += [os.path.expandvars(d) for d in value.split(";") if d]
        except OSError:
            pass
    return dirs


def _winget_dirs(name: str) -> list[str]:
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet"
    found = [str(base / "Links")]
    pkgs = base / "Packages"
    if pkgs.is_dir():
        found += [str(p.parent) for p in pkgs.glob(f"*FFmpeg*/**/bin/{name}.exe")]
    return found


@lru_cache(maxsize=None)
def which(name: str) -> str | None:
    """Full path to a tool, or None. Cached for the life of the process."""
    override = os.environ.get(OVERRIDES.get(name, ""), "")
    if override and Path(override).is_file():
        return override
    hit = shutil.which(name)
    if hit:
        return hit
    extra = _registry_path() + (_winget_dirs(name) if sys.platform == "win32" else [])
    return shutil.which(name, path=os.pathsep.join(extra)) if extra else None
