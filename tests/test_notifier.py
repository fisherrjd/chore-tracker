"""Notifier: URL building from base + name-topic, and result mapping."""
import asyncio
from datetime import date

import pytest

from chore_tracker import notifier
from chore_tracker.config import AppConfig, Member, Room


class _FakeResp:
    def __init__(self, status: int):
        self.status_code = status

    @property
    def is_success(self) -> bool:
        return 200 <= self.status_code < 300


class _FakeClient:
    """Records POSTs; behavior controlled by class-level knobs."""

    calls: list[dict] = []
    status: int = 200
    raise_exc: bool = False

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, content=None, headers=None):
        if type(self).raise_exc:
            raise RuntimeError("network down")
        type(self).calls.append({"url": url, "content": content, "headers": headers})
        return _FakeResp(type(self).status)


@pytest.fixture
def fake_http(monkeypatch):
    _FakeClient.calls = []
    _FakeClient.status = 200
    _FakeClient.raise_exc = False
    monkeypatch.setattr(notifier.httpx2, "AsyncClient", _FakeClient)
    return _FakeClient


def test_send_notification_builds_url_from_base_and_topic(fake_http):
    member = Member(name="Jade")
    ok = asyncio.run(
        notifier.send_notification(member, "Kitchen", ["Dishes"], "https://ntfy.example.com")
    )
    assert ok is True
    call = fake_http.calls[0]
    assert call["url"] == "https://ntfy.example.com/jade"
    assert call["headers"]["Title"] == "Today: Kitchen"
    assert "Dishes" in call["content"]


def test_send_notification_adds_click_link_to_checklist(fake_http):
    asyncio.run(
        notifier.send_notification(
            Member(name="Jade"), "Kitchen", ["Dishes"], "https://n", "https://chores.jade.rip/"
        )
    )
    headers = fake_http.calls[0]["headers"]
    # The whole notification opens the member's checklist (name, not lowercased topic).
    assert headers["Click"] == "https://chores.jade.rip/checklist/Jade"


def test_send_notification_no_click_when_no_dashboard(fake_http):
    asyncio.run(notifier.send_notification(Member(name="Jade"), "Kitchen", ["Dishes"], "https://n"))
    assert "Click" not in fake_http.calls[0]["headers"]


def test_send_notification_encodes_slash_and_spaces_in_click_and_topic(fake_http):
    asyncio.run(
        notifier.send_notification(
            Member(name="Alice/Bob 1"), "Kitchen", ["Dishes"], "https://n", "https://chores.jade.rip"
        )
    )
    call = fake_http.calls[0]
    assert call["url"] == "https://n/alice-bob-1"
    assert call["headers"]["Click"] == "https://chores.jade.rip/checklist/Alice%2FBob%201"


def test_send_notification_strips_trailing_slash_on_base(fake_http):
    asyncio.run(
        notifier.send_notification(Member(name="Bob"), "Bath", ["Toilet"], "https://ntfy.example.com/")
    )
    assert fake_http.calls[0]["url"] == "https://ntfy.example.com/bob"


def test_send_notification_handles_empty_tasks(fake_http):
    asyncio.run(notifier.send_notification(Member(name="A"), "Den", [], "https://n"))
    assert "no tasks defined" in fake_http.calls[0]["content"]


def test_send_notification_non_2xx_returns_false(fake_http):
    fake_http.status = 500
    ok = asyncio.run(notifier.send_notification(Member(name="A"), "Den", ["x"], "https://n"))
    assert ok is False


def test_send_notification_swallows_exceptions(fake_http):
    fake_http.raise_exc = True
    ok = asyncio.run(notifier.send_notification(Member(name="A"), "Den", ["x"], "https://n"))
    assert ok is False


def test_send_failure_is_logged(fake_http, caplog):
    fake_http.raise_exc = True
    with caplog.at_level("ERROR", logger="chore_tracker.notifier"):
        asyncio.run(notifier.send_notification(Member(name="A"), "Den", ["x"], "https://n"))
    record = next(r for r in caplog.records if r.message == "notify.send_failed")
    assert record.member == "A"
    assert record.exc_info is not None  # the original exception is attached


def _config_today():
    return AppConfig(
        start_date=date.today(),
        ntfy_base_url="https://ntfy.example.com",
        members=[Member(name="Alice"), Member(name="Bob")],
        rooms=[
            Room(name="Kitchen", tasks=["Dishes"]),
            Room(name="Bath", tasks=["Toilet"]),
        ],
    )


def test_notify_today_sends_to_each_assigned_member(fake_http):
    results = asyncio.run(notifier.notify_today(_config_today()))
    assert set(results) == {"Alice", "Bob"}
    assert all(results.values())
    # Each member got exactly one notification at base/<name>.
    urls = sorted(c["url"] for c in fake_http.calls)
    assert urls == ["https://ntfy.example.com/alice", "https://ntfy.example.com/bob"]


def test_notify_today_passes_dashboard_link(fake_http):
    cfg = _config_today()
    cfg = cfg.model_copy(update={"dashboard_url": "https://chores.jade.rip"})
    asyncio.run(notifier.notify_today(cfg))
    clicks = sorted(c["headers"]["Click"] for c in fake_http.calls)
    assert clicks == [
        "https://chores.jade.rip/checklist/Alice",
        "https://chores.jade.rip/checklist/Bob",
    ]


def test_notify_today_no_members_or_rooms_returns_empty(fake_http):
    cfg = AppConfig(start_date=date.today())
    assert asyncio.run(notifier.notify_today(cfg)) == {}
    assert fake_http.calls == []


def test_notify_today_skips_sending_when_notify_off(fake_http, monkeypatch):
    monkeypatch.setenv("CHORE_NOTIFY", "off")
    cfg = AppConfig(
        start_date=date.today(),
        members=[Member(name="Alice"), Member(name="Bob")],
        rooms=[Room(name="Kitchen"), Room(name="Bath")],
    )
    results = asyncio.run(notifier.notify_today(cfg))
    assert results == {}
    assert fake_http.calls == []


def test_notify_today_still_sends_for_other_values(fake_http, monkeypatch):
    monkeypatch.setenv("CHORE_NOTIFY", "on")
    cfg = AppConfig(
        start_date=date.today(),
        members=[Member(name="Alice"), Member(name="Bob")],
        rooms=[Room(name="Kitchen"), Room(name="Bath")],
    )
    results = asyncio.run(notifier.notify_today(cfg))
    assert len(fake_http.calls) == 2
    assert all(results.values())


def test_notify_today_full_clean_sends_grouped_message(fake_http):
    from chore_tracker.config import FullClean

    cfg = AppConfig(
        start_date=date.today(),
        ntfy_base_url="https://ntfy.example.com",
        dashboard_url="https://chores.jade.rip",
        members=[Member(name="Alice"), Member(name="Bob")],
        rooms=[
            Room(name="Kitchen", tasks=["Dishes", "Sweep"]),
            Room(name="Bath", tasks=["Toilet"]),
            Room(name="Den", tasks=["Vacuum"]),
        ],
    )
    cfg.full_clean = FullClean(
        date=cfg.today, assignments={"Alice": ["Kitchen", "Den"], "Bob": ["Bath"]}
    )
    results = asyncio.run(notifier.notify_today(cfg, trigger="full_clean"))
    assert results == {"Alice": True, "Bob": True}
    calls = {c["url"].rsplit("/", 1)[1]: c for c in fake_http.calls}
    alice = calls["alice"]
    assert alice["headers"]["Title"] == "Full house clean: 2 rooms"
    assert alice["content"] == "Kitchen\n• Dishes\n• Sweep\n\nDen\n• Vacuum"
    assert alice["headers"]["Click"] == "https://chores.jade.rip/checklist/Alice"
    assert calls["bob"]["headers"]["Title"] == "Full house clean: 1 rooms"
    assert calls["bob"]["content"] == "Bath\n• Toilet"


def test_notify_today_full_clean_respects_notify_off(fake_http, monkeypatch):
    from chore_tracker.config import FullClean

    monkeypatch.setenv("CHORE_NOTIFY", "off")
    cfg = _config_today()
    cfg.full_clean = FullClean(date=cfg.today, assignments={"Alice": ["Kitchen", "Bath"], "Bob": []})
    assert asyncio.run(notifier.notify_today(cfg)) == {}
    assert fake_http.calls == []
