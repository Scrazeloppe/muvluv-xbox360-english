"""Repository layout for the x360 tools.

Scripts live in x360/, their data in data/, builds in output/. Importing this
module also puts the repository root on sys.path, so AgeReVerse's rUGP package
imports from any working directory.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
PLAIN = DATA / "x360_plain"
# the untouched Japanese 360 game folder; set MUVLUV360_GAME to use another place
GAME = Path(os.environ.get("MUVLUV360_GAME", Path.home() / "Downloads" / "Muv-Luv (Japan)" / "Muv-Luv" / "game"))

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
