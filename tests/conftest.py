"""Shared test fixtures."""
from __future__ import annotations

import os
import sys
from pathlib import Path

# An app a test starts (TestClient's lifespan) never runs scheduled weeks:
# it may be pointed at the database `make dev` uses (api/main.py).
os.environ["STATION_STUDIO_SCHEDULER"] = "off"

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _export_dir_left_as_found():
    """bootstrap() sets STATION_STUDIO_EXPORT_DIR with os.environ.setdefault,
    which monkeypatch doesn't undo: put it back after each test, so where
    a later test's exports go doesn't depend on which ran before it."""
    before = os.environ.get("STATION_STUDIO_EXPORT_DIR")
    yield
    if before is None:
        os.environ.pop("STATION_STUDIO_EXPORT_DIR", None)
    else:
        os.environ["STATION_STUDIO_EXPORT_DIR"] = before


# Put the repo root on sys.path so `import engine` works without install
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
