"""Tests for PR 4 quick wins: smart nudges, SSE bus, grocery upgrades, swap/settings/health."""
import asyncio
from datetime import date

import pytest

from chore_tracker import checks, notifier
from chore_tracker.config import AppConfig, Member, Room, load_config
from chore_tracker.events import EventBus
from chore_tracker.main import PHOTOS_DIR
from tests.helpers import config_path

PNG = b"\x89PNG\r\n\x1a\n" + b"pngdata"


class _FakeResp:
    status_code = 200
    is_success = True


class _FakeClient:
    calls: list[dict] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, content=None, headers=None):
        type(self).calls.append({"url": url, "content": content, "headers": headers})
        return _FakeResp()


@pytest.fixture
def fake_http(monkeypatch):
    _FakeClient.calls = []
    monkeypatch.setattr(notifier.httpx2, "AsyncClient", _FakeClient)
    return _FakeClient


def test_scheduled_notify_skips_completed_member_manual_still_sends(fake_http):
    cfg = AppConfig(
        start_date=date.today(),
        ntfy_base_url="https://ntfy.example.com",
        dashboard_url="https://chores.example.com",
        members=[Member(name="Alice"), Member(name="Bob")],
        rooms=[
            Room(name="Kitchen", tasks=["Dishes"]),
            Room(name="Bath", tasks=["Toilet"]),
        ],
    )
    # Mark Alice's Kitchen complete (day_index 0).
    checks.set_done(0, "Kitchen", ["Dishes"])

    scheduled = asyncio.run(notifier.notify_today(cfg, trigger="scheduled"))
    assert "Alice" not in scheduled
    assert scheduled == {"Bob": True}
    assert len(fake_http.calls) == 1
    assert fake_http.calls[0]["url"].endswith("/bob")
    assert "Mark All Done" in fake_http.calls[0]["headers"]["Actions"]
    assert "/api/checklist/Bob/complete" in fake_http.calls[0]["headers"]["Actions"]

    fake_http.calls.clear()
    manual = asyncio.run(notifier.notify_today(cfg, trigger="manual"))
    assert set(manual) == {"Alice", "Bob"}


def test_event_bus_publish_and_unsubscribe():
    bus = EventBus()
    q = bus.subscribe()
    bus.publish("lists.changed")
    assert q.get_nowait() == "lists.changed"
    bus.unsubscribe(q)
    bus.publish("config.changed")
    assert q.empty()


def test_api_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert "version" in data
    assert "scheduler_running" in data
    assert "notify_disabled" in data


def test_api_checklist_complete(client):
    r = client.post("/api/checklist/Alice/complete")
    assert r.status_code == 200
    assert sorted(r.json()["done"]) == ["Dishes", "Sweep"]
    home = client.get("/api/home").json()
    assert home["done_map"]["Alice"] == {"done": 2, "total": 2}


def test_api_swap_and_undo(client):
    before = client.get("/api/home").json()["today_assignments"]
    assert before == {"Alice": "Kitchen", "Bob": "Bath"}

    r = client.post("/api/swap")
    assert r.status_code == 200
    assert r.json()["active"] is True
    assert r.json()["assignments"] == {"Alice": "Bath", "Bob": "Kitchen"}

    home = client.get("/api/home").json()
    assert home["swapped"] is True
    assert home["today_assignments"] == {"Alice": "Bath", "Bob": "Kitchen"}

    assert client.delete("/api/swap").json() == {"active": False}
    after = client.get("/api/home").json()
    assert after["swapped"] is False
    assert after["today_assignments"] == before


def test_api_rename_and_reorder_rooms_and_tasks(client):
    r = client.patch("/api/rooms/Kitchen", json={"name": "Galley"})
    assert r.status_code == 200 and r.json()["name"] == "Galley"

    r = client.post("/api/rooms/reorder", json={"order": ["Den", "Galley", "Bath", "Office"]})
    assert r.status_code == 200
    assert [x["name"] for x in r.json()] == ["Den", "Galley", "Bath", "Office"]

    r = client.patch("/api/rooms/Galley/tasks", json={"task": "Dishes", "new_task": "Wash dishes"})
    assert r.status_code == 200
    assert r.json()["tasks"] == ["Wash dishes", "Sweep"]

    r = client.post("/api/rooms/Galley/tasks/reorder", json={"order": ["Sweep", "Wash dishes"]})
    assert r.status_code == 200
    assert r.json()["tasks"] == ["Sweep", "Wash dishes"]


def test_api_list_rename_preserves_photo_reorder_restore_and_staples(client):
    client.post("/api/lists/Groceries/items", json={"item": "Milk"})
    client.post("/api/lists/Groceries/items", json={"item": "Eggs"})
    photo_url = client.put(
        "/api/lists/Groceries/photo",
        data={"item": "Milk"},
        files={"file": ("m.png", PNG, "image/png")},
    ).json()["items"][0]["image_url"]
    assert photo_url is not None

    # Rename preserves photo
    r = client.patch("/api/lists/Groceries/items", json={"item": "Milk", "new_item": "Oat Milk"})
    assert r.status_code == 200
    oat = next(i for i in r.json()["items"] if i["name"] == "Oat Milk")
    assert oat["image_url"] == photo_url
    assert (PHOTOS_DIR / photo_url.rsplit("/", 1)[1]).exists()

    # Reorder
    r = client.post("/api/lists/Groceries/items/reorder", json={"order": ["Eggs", "Oat Milk"]})
    assert [i["name"] for i in r.json()["items"]] == ["Eggs", "Oat Milk"]

    # Buying adds to staples; clearing returns cleared items & records staples
    client.put("/api/lists/Groceries/items", json={"item": "Oat Milk", "done": True})
    staples = client.get("/api/lists/Groceries/staples").json()["staples"]
    assert "Oat Milk" in staples

    cleared = client.post("/api/lists/Groceries/clear").json()
    assert cleared["removed"] == 1
    assert cleared["cleared"] == [{"name": "Oat Milk", "done": True}]

    # Undo restore
    restored = client.post("/api/lists/Groceries/restore", json={"items": cleared["cleared"]}).json()
    assert any(i["name"] == "Oat Milk" and i["done"] is True for i in restored["items"])

    # Delete staple
    res = client.delete("/api/lists/Groceries/staples/Oat Milk").json()
    assert "Oat Milk" not in res["staples"]


def test_api_update_settings_and_test_notify(client, fake_http, monkeypatch):
    monkeypatch.delenv("CHORE_NOTIFY", raising=False)
    r = client.patch(
        "/api/settings",
        json={
            "timezone": "America/New_York",
            "ntfy_base_url": "https://ntfy.test",
            "dashboard_url": "https://dash.test",
            "start_date": "2026-05-01",
        },
    )
    assert r.status_code == 200
    cfg = load_config(config_path())
    assert cfg.timezone == "America/New_York"
    assert cfg.ntfy_base_url == "https://ntfy.test"
    assert cfg.dashboard_url == "https://dash.test"
    assert cfg.start_date == date(2026, 5, 1)

    bad = client.patch("/api/settings", json={"timezone": "Not/A_Zone"})
    assert bad.status_code == 400

    res = client.post("/api/members/Alice/notify")
    assert res.status_code == 200
    assert res.json() == {"sent": True, "disabled": False}
    assert len(fake_http.calls) == 1
    assert fake_http.calls[0]["url"] == "https://ntfy.test/alice"

    monkeypatch.setenv("CHORE_NOTIFY", "off")
    off = client.post("/api/members/Alice/notify")
    assert off.json() == {"sent": False, "disabled": True}
