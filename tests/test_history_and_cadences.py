"""Tests for PR 5: durable history, streaks, last-cleaned badges, task cadences, and sw.js."""
from datetime import date, timedelta
from pathlib import Path

import yaml

from chore_tracker import checks
from chore_tracker.config import AppConfig, Room, config_to_dict
from chore_tracker.history import (
    CompletionHistory,
    compute_streak,
    days_since_cleaned,
    hydrate_today,
    is_task_due,
    load_history,
    record_room_done,
    save_history,
)
from chore_tracker.main import HISTORY_PATH
from tests.helpers import default_config, write_config


def test_history_persists_ticks_and_hydrates(tmp_path: Path):
    hist_path = tmp_path / "history.yaml"
    today = date(2026, 6, 10)
    hist = CompletionHistory()
    record_room_done(hist, today, "Kitchen", ["Dishes", "Sweep"], total_tasks=2)
    save_history(hist, hist_path)

    loaded = load_history(hist_path)
    assert loaded.last_cleaned["Kitchen"] == "2026-06-10"
    assert loaded.task_last_done["Kitchen"]["Dishes"] == "2026-06-10"

    checks._state.clear()
    hydrate_today(loaded, day_idx=5, today=today)
    assert checks.get_done(5, "Kitchen") == {"Dishes", "Sweep"}


def test_streak_and_days_since_cleaned():
    today = date(2026, 6, 10)
    hist = CompletionHistory()
    record_room_done(hist, today - timedelta(days=3), "Bath", ["Toilet"], 1)
    record_room_done(hist, today - timedelta(days=2), "Kitchen", ["Dishes"], 1)
    record_room_done(hist, today - timedelta(days=1), "Den", ["Vacuum"], 1)
    # Active yesterday counts even before today's ticks
    assert compute_streak(hist, today) == 3
    record_room_done(hist, today, "Office", ["Desk"], 1)
    assert compute_streak(hist, today) == 4

    ages = days_since_cleaned(hist, today)
    assert ages == {"Bath": 3, "Kitchen": 2, "Den": 1, "Office": 0}


def test_task_cadence_due_logic():
    today = date(2026, 6, 15)
    assert is_task_due("always", today, "2026-06-14") is True
    assert is_task_due("weekly", today, None) is True
    assert is_task_due("weekly", today, "2026-06-15") is True  # visible rest of same day
    assert is_task_due("weekly", today, "2026-06-10") is False
    assert is_task_due("weekly", today, "2026-06-08") is True
    assert is_task_due("biweekly", today, "2026-06-05") is False
    assert is_task_due("biweekly", today, "2026-06-01") is True
    assert is_task_due("monthly", today, "2026-05-25") is False
    assert is_task_due("monthly", today, "2026-05-18") is True
    assert is_task_due("once", today, None) is True
    assert is_task_due("once", today, "2026-06-15") is True
    assert is_task_due("once", today, "2026-06-14") is False


def test_room_cadence_yaml_backward_compat():
    room_plain = Room.model_validate({"name": "Kitchen", "tasks": ["Dishes", "Sweep"]})
    assert room_plain.tasks == ["Dishes", "Sweep"]
    assert room_plain.task_cadences == {}
    assert room_plain.to_config_dict() == {"name": "Kitchen", "tasks": ["Dishes", "Sweep"]}

    room_mixed = Room.model_validate({
        "name": "Bedroom",
        "tasks": ["Tidy", {"name": "Change sheets", "cadence": "weekly"}],
    })
    assert room_mixed.tasks == ["Tidy", "Change sheets"]
    assert room_mixed.task_cadences == {"Change sheets": "weekly"}
    assert room_mixed.to_config_dict() == {
        "name": "Bedroom",
        "tasks": ["Tidy", {"name": "Change sheets", "cadence": "weekly"}],
    }

    cfg = AppConfig(start_date=date(2026, 6, 1), rooms=[room_mixed])
    dumped = yaml.safe_load(yaml.dump(config_to_dict(cfg), sort_keys=False))
    reloaded = AppConfig.model_validate(dumped)
    assert reloaded.rooms[0].task_cadences == {"Change sheets": "weekly"}


def test_api_history_and_cadence_filtering(client):
    # Complete Alice's Kitchen today
    client.post("/api/checklist/Alice/complete")
    assert HISTORY_PATH.exists()
    home = client.get("/api/home").json()
    assert home["streak"] == 1
    assert home["last_cleaned_days"]["Kitchen"] == 0

    hist = client.get("/api/history").json()
    assert hist["streak"] == 1
    assert hist["last_cleaned_days"]["Kitchen"] == 0

    # Set a weekly cadence and pretend it was completed 2 days ago
    r = client.patch(
        "/api/rooms/Kitchen/tasks/cadence",
        json={"task": "Sweep", "cadence": "weekly"},
    )
    assert r.status_code == 200
    assert r.json()["task_cadences"] == {"Sweep": "weekly"}

    cfg_today = date.fromisoformat(default_config()["start_date"])
    h = CompletionHistory(
        task_last_done={"Kitchen": {"Sweep": (cfg_today - timedelta(days=2)).isoformat()}}
    )
    save_history(h, HISTORY_PATH)
    chk = client.get("/api/checklist/Alice").json()
    assert "Dishes" in chk["tasks"]
    assert "Sweep" not in chk["tasks"]


def test_sw_js_served_with_js_mime_and_no_cache(client):
    import os
    dist = Path(os.environ["CHORE_BASE"]) / "frontend" / "dist"
    sw = dist / "sw.js"
    try:
        sw.write_text("// stub service worker\n")
        r = client.get("/sw.js")
        assert r.status_code == 200
        assert "javascript" in r.headers["content-type"]
        assert r.headers["cache-control"] == "no-cache"
    finally:
        sw.unlink(missing_ok=True)
