"""Shared fixtures.

The app reads ``CHORE_BASE`` (for SPA dist) and ``CHORE_CONFIG`` (the config
file) at *import time*, so both env vars are set before importing
``chore_tracker.main``. Tests run against an isolated temp config file, never
the real ``config.yaml``.
"""
import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Point the app at a throwaway base + config for the whole session. Guarded so a
# stray re-import of this module can never repoint the app at a second temp dir.
# The base holds a stub of the built SPA, so the catch-all route is testable
# without running the frontend build first.
if "CHORE_CONFIG" not in os.environ:
    _TMP_DIR = Path(tempfile.mkdtemp(prefix="chore-tests-"))
    _DIST = _TMP_DIR / "frontend" / "dist"
    (_DIST / "assets").mkdir(parents=True)
    (_DIST / "index.html").write_text("<!doctype html><title>chore tracker</title><div id=app></div>")
    os.environ["CHORE_BASE"] = str(_TMP_DIR)
    os.environ["CHORE_CONFIG"] = str(_TMP_DIR / "config.yaml")

from starlette.testclient import TestClient  # noqa: E402

from chore_tracker import checks  # noqa: E402
from chore_tracker.main import CONFIG_PATH as APP_CONFIG_PATH  # noqa: E402
from chore_tracker.main import HISTORY_PATH as APP_HISTORY_PATH  # noqa: E402
from chore_tracker.main import LISTS_PATH as APP_LISTS_PATH  # noqa: E402
from chore_tracker.main import PHOTOS_DIR, app  # noqa: E402
from tests.helpers import default_config, write_config  # noqa: E402

# Sanity: the app must be using our temp config, not the real one.
assert str(APP_CONFIG_PATH) == os.environ["CHORE_CONFIG"], APP_CONFIG_PATH


@pytest.fixture(autouse=True)
def fresh_state():
    """Reset the in-memory checklist store, seed the default config, and drop
    any lists/history files so each test starts clean."""
    checks._state.clear()
    write_config(default_config())
    APP_LISTS_PATH.unlink(missing_ok=True)
    APP_HISTORY_PATH.unlink(missing_ok=True)
    shutil.rmtree(PHOTOS_DIR, ignore_errors=True)
    yield
    checks._state.clear()


@pytest.fixture
def client():
    # No `with` block: we deliberately skip the lifespan so the APScheduler
    # background scheduler never starts during tests.
    return TestClient(app)
