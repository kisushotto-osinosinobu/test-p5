"""Filesystem locations shared by the desktop layers."""

import sys
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[1]
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", SOURCE_ROOT))
ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else SOURCE_ROOT
)
BUILTIN_RESOURCE = BUNDLE_ROOT / "assets" / "resource"
CONNECTION_RESOURCE = BUNDLE_ROOT / "assets" / "connection_check"
CONFIG = ROOT / "config" / "desktop.json"
