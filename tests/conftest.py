"""Make the collector package importable from the repository root."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
COLLECTOR_ROOT = REPO_ROOT / "collector"
for path in (str(COLLECTOR_ROOT), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)
