"""Shared test fixtures."""
from __future__ import annotations

import os
import sys
from pathlib import Path

# An app a test starts (TestClient's lifespan) never runs scheduled weeks:
# it may be pointed at the database `make dev` uses (api/main.py).
os.environ["STATION_STUDIO_SCHEDULER"] = "off"

# Put the repo root on sys.path so `import engine` works without install
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
