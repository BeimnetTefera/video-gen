"""Where every module writes, and how output files are named.

Naming convention: <shot_id>_<ratio>_<inputhash>.<ext>, e.g. S03_16x9_a91f2c03b7e4.png
(narration has no ratio: S05_<hash>.wav). Folders are fixed so the Kaggle
notebooks can use the same layout.
"""

from pipeline import ROOT

OUTPUTS = ROOT / "outputs"
CHARACTERS = OUTPUTS / "characters"
KEYFRAMES = OUTPUTS / "keyframes"
SHOTS = OUTPUTS / "shots"
NARRATION = OUTPUTS / "narration"
MUSIC = OUTPUTS / "music"
SUBTITLES = OUTPUTS / "subtitles"
FILM = OUTPUTS / "film"
TMP = OUTPUTS / "tmp"


def ratio_tag(ratio: str) -> str:
    """'9:16' -> '9x16' (colons aren't allowed in Windows file names)."""
    return ratio.replace(":", "x")
