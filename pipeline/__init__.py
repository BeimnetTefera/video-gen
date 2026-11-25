"""The 20 Birr film studio.

Turns storyboard.json into a finished short film through five modules:
director, characters, audio, scenes and mixer, plus a shared core engine.
Modules communicate only through storyboard.json and files in outputs/.
"""

from pathlib import Path

__version__ = "0.1.0"

# Repository root: every path in the studio is resolved from here, so commands
# work no matter which folder they are run from.
ROOT = Path(__file__).resolve().parent.parent
