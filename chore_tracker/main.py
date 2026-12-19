import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import date
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path
from urllib.parse import quote, urlparse

import uvicorn
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from .checks import get_done, set_done
from .config import AppConfig, FullClean, Member, Room, RoomSwap, TaskCadence, VALID_CADENCES, config_to_dict, load_config, save_config
from .events import bus
from .history import (
    CompletionHistory,
    compute_streak,
    days_since_cleaned,
    hydrate_today,
    is_task_due,
    load_history,
    record_room_done,
    rename_room_history,
    rename_task_history,
    save_history,
)
from .lists import ListItem, ShoppingList, load_lists, save_lists
from . import photos
from .logging_config import configure_logging
from .notifier import notify_disabled, notify_today, send_notification
from .scheduler import get_day_index, get_full_clean, get_schedule, todays_rooms

try:
    APP_VERSION = pkg_version("chore-tracker")
except PackageNotFoundError:
    APP_VERSION = "0.0.0"

BASE_DIR = Path(os.environ.get("CHORE_BASE", Path.cwd()))
CONFIG_PATH = Path(os.environ.get("CHORE_CONFIG", BASE_DIR / "config.yaml"))
DIST = BASE_DIR / "frontend" / "dist"
# Shopping lists and history live beside the config by default so they share its durable mount.
LISTS_PATH = Path(os.environ.get("CHORE_LISTS", CONFIG_PATH.with_name("lists.yaml")))
HISTORY_PATH = Path(os.environ.get("CHORE_HISTORY", CONFIG_PATH.with_name("history.yaml")))
# Item photos sit beside the lists file; the dir is created on first upload.
PHOTOS_DIR = Path(os.environ.get("CHORE_PHOTOS", LISTS_PATH.with_name("list-photos")))

ROOT_MEDIA_TYPES = {
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".js": "application/javascript",
}

log = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()
_config_lock = asyncio.Lock()
_lists_lock = asyncio.Lock()
_history_lock = asyncio.Lock()


async def _daily_notify() -> None:
    await notify_today(load_config(CONFIG_PATH), trigger="scheduled")


def _reschedule(config: AppConfig) -> None:
    scheduler.remove_all_jobs()
    if notify_disabled():
        log.info("scheduler.disabled", extra={"reason": "CHORE_NOTIFY=off"})
        return
    for t in config.notify_times:
        h, m = map(int, t.split(":"))
        scheduler.add_job(
            _daily_notify,
            "cron",
            hour=h,
            minute=m,
            timezone=config.tzinfo,
            id=f"daily_notify_{h:02d}{m:02d}",
            misfire_grace_time=300,
            coalesce=True,
        )
    log.info(
        "scheduler.jobs_scheduled",
        extra={"times": ",".join(config.notify_times) or "(none)", "timezone": config.timezone},
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    log.info("app.startup")
    cfg = load_config(CONFIG_PATH)
    # Restore today's completion ticks from durable history after restarts.
    idx = get_day_index(cfg.start_date, cfg.today)
    hydrate_today(load_history(HISTORY_PATH), idx, cfg.today)
    _reschedule(cfg)
    if not notify_disabled():
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown()
    log.info("app.shutdown")


app = FastAPI(title="Chore Tracker", lifespan=lifespan)

_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _expected_hosts(request: Request) -> set[str]:
    hosts: set[str] = set()
    for header in ("x-forwarded-host", "host"):
        val = request.headers.get(header)
        if val:
            first = val.split(",")[0].strip().lower()
            if first:
                hosts.add(first)
    return hosts


@app.middleware("http")
async def csrf_protect(request: Request, call_next):
    if request.method in _MUTATING_METHODS and request.url.path.startswith("/api/"):
        sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
        if sec_fetch_site == "cross-site":
            return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
        expected = _expected_hosts(request)
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if origin is not None:
            origin_val = origin.strip().lower()
            if origin_val == "null":
                return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
            parsed = urlparse(origin_val)
            if parsed.netloc and expected and parsed.netloc not in expected:
                return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
        elif referer is not None:
            parsed = urlparse(referer.strip().lower())
            if parsed.netloc and expected and parsed.netloc not in expected:
                return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)
    return await call_next(request)


def cli() -> None:
    """Entry point for the ``chore-tracker`` console script."""
    os.environ.setdefault("CHORE_BASE", str(Path.cwd()))
    port = int(os.environ.get("CHORE_PORT", "3030"))
    reload = os.getenv("CHORE_RELOAD") == "1"
    uvicorn.run("chore_tracker.main:app", host="0.0.0.0", port=port, reload=reload)

# Serve built frontend assets; absent during dev/tests — skip gracefully.
if (DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


# ── Request models ────────────────────────────────────────────────────────────

class AddRoomReq(BaseModel):
    name: str = Field(max_length=120)

class AddTaskReq(BaseModel):
    task: str = Field(max_length=200)

class AddMemberReq(BaseModel):
    name: str = Field(max_length=80)

class AddNotifyTimeReq(BaseModel):
    time: str = Field(max_length=16)

class UpdateChecklistReq(BaseModel):
    tasks: list[str] | None = Field(default=None, max_length=200)
    rooms: dict[str, list[str]] | None = None

class AddListReq(BaseModel):
    name: str = Field(max_length=120)

class AddListItemReq(BaseModel):
    item: str = Field(max_length=200)

class SetListItemReq(BaseModel):
    item: str = Field(max_length=200)
    done: bool

class RenameRoomReq(BaseModel):
    name: str = Field(max_length=120)

class RenameTaskReq(BaseModel):
    task: str = Field(max_length=200)
    new_task: str = Field(max_length=200)

class RenameListItemReq(BaseModel):
    item: str = Field(max_length=200)
    new_item: str = Field(max_length=200)

class ReorderReq(BaseModel):
    order: list[str] = Field(max_length=500)

class RestoreItemSpec(BaseModel):
    name: str = Field(max_length=200)
    done: bool = True

class RestoreListItemsReq(BaseModel):
    items: list[RestoreItemSpec] = Field(max_length=200)

class SwapReq(BaseModel):
    members: list[str] | None = Field(default=None, max_length=2)

class SetTaskCadenceReq(BaseModel):
    task: str = Field(max_length=200)
    cadence: TaskCadence


class UpdateSettingsReq(BaseModel):
    timezone: str | None = Field(default=None, max_length=100)
    ntfy_base_url: str | None = Field(default=None, max_length=300)
    dashboard_url: str | None = Field(default=None, max_length=300)
    start_date: str | None = Field(default=None, max_length=32)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _member_rooms(config: AppConfig, member: str) -> list[Room]:
    """The member's rooms today (normal mode: one), in assignment order."""
    room_map = {r.name: r for r in config.rooms}
    return [room_map[n] for n in todays_rooms(config).get(member, []) if n in room_map]


def _due_tasks(room: Room, today: date, history: CompletionHistory) -> list[str]:
    room_last = history.task_last_done.get(room.name, {})
    return [
        t for t in room.tasks
        if is_task_due(room.cadence_of(t), today, room_last.get(t))
    ]


def _rooms_json(config: AppConfig, idx: int, member: str, history: CompletionHistory | None = None) -> list[dict]:
    hist = history if history is not None else load_history(HISTORY_PATH)
    out = []
    for r in _member_rooms(config, member):
        tasks = _due_tasks(r, config.today, hist)
        out.append({
            "name": r.name,
            "tasks": tasks,
            "done": sorted(get_done(idx, r.name) & set(tasks)),
        })
    return out


def _room_payload(r: Room) -> dict:
    return {"name": r.name, "tasks": r.tasks, "task_cadences": r.task_cadences}


def _save_notify_times(config: AppConfig, times: list[str]) -> AppConfig | None:
    try:
        updated = AppConfig.model_validate({**config_to_dict(config), "notify_times": times})
    except ValidationError:
        return None
    save_config(updated, CONFIG_PATH)
    _reschedule(updated)
    return updated


def _member_json(m: Member, ntfy_base_url: str) -> dict:
    topic = m.topic
    return {
        "name": m.name,
        "topic": topic,
        "ntfy_url": f"{ntfy_base_url.rstrip('/')}/{quote(topic, safe='')}",
    }


def _list_json(sl: ShoppingList) -> dict:
    return {
        "name": sl.name,
        "items": [
            {"name": i.name, "done": i.done, "image_url": f"/api/photos/{i.image}" if i.image else None}
            for i in sl.items
        ],
        "remaining": sl.remaining,
        "bought": sl.bought,
    }


def _reorder_by_name(items: list, order: list[str], key) -> list:
    by_key = {key(x): x for x in items}
    ordered = []
    seen = set()
    for name in order:
        if name in by_key and name not in seen:
            ordered.append(by_key[name])
            seen.add(name)
    for x in items:
        k = key(x)
        if k not in seen:
            ordered.append(x)
    return ordered


def _settings_json(config: AppConfig) -> dict:
    return {
        "notify_times": config.notify_times,
        "timezone": config.timezone,
        "ntfy_base_url": config.ntfy_base_url,
        "dashboard_url": config.dashboard_url,
        "start_date": config.start_date.isoformat(),
    }


def _validate_http_url(url: str, *, allow_empty: bool) -> str:
    cleaned = url.strip()
    if not cleaned:
        if allow_empty:
            return ""
        raise ValueError("URL cannot be empty")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")
    return cleaned


# ── JSON API ──────────────────────────────────────────────────────────────────

@app.get("/api/health")
async def api_health():
    return {
        "status": "ok",
        "version": APP_VERSION,
        "scheduler_running": scheduler.running,
        "notify_disabled": notify_disabled(),
    }


@app.get("/api/events")
async def api_events(request: Request):
    queue = bus.subscribe()

    async def stream():
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield f"event: {event}\ndata: {{}}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/history")
async def api_history():
    config = load_config(CONFIG_PATH)
    history = load_history(HISTORY_PATH)
    return {
        "streak": compute_streak(history, config.today),
        "last_cleaned_days": days_since_cleaned(history, config.today),
        "days": history.days,
    }


@app.get("/api/home")
async def api_home():
    config = load_config(CONFIG_PATH)
    history = load_history(HISTORY_PATH)
    schedule = get_schedule(config, days=14)
    today_idx = get_day_index(config.start_date, config.today)
    n_rooms = len(config.rooms)
    n_members = len(config.members)
    half_cycle = (n_rooms // n_members) if n_members else 0
    room_map = {r.name: r for r in config.rooms}
    assignments = todays_rooms(config)
    done_map: dict[str, dict[str, int]] = {}
    for person, room_names in assignments.items():
        done = total = 0
        for name in room_names:
            room = room_map.get(name)
            tasks = set(_due_tasks(room, config.today, history)) if room else set()
            done += len(get_done(today_idx, name) & tasks)
            total += len(tasks)
        done_map[person] = {"done": done, "total": total}
    return {
        "schedule": [
            {"date": str(day["date"]), "assignments": day["assignments"]}
            for day in schedule
        ],
        "today_idx": today_idx,
        "half_cycle": half_cycle,
        "notify_times": config.notify_times,
        "done_map": done_map,
        "full_clean": config.full_clean_active,
        "full_clean_rooms": assignments if config.full_clean_active else {},
        "swapped": config.swap_active,
        "today_assignments": {m: (rs[0] if rs else "") for m, rs in assignments.items()},
        "streak": compute_streak(history, config.today),
        "last_cleaned_days": days_since_cleaned(history, config.today),
    }


@app.get("/api/schedule")
async def api_schedule():
    config = load_config(CONFIG_PATH)
    return [
        {"date": str(day["date"]), "assignments": day["assignments"]}
        for day in get_schedule(config, days=14)
    ]


@app.get("/api/rooms")
async def api_rooms():
    config = load_config(CONFIG_PATH)
    return [_room_payload(r) for r in config.rooms]


@app.post("/api/rooms", status_code=201)
async def api_add_room(req: AddRoomReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=409, detail="Room name is empty")
        if any(r.name == name for r in config.rooms):
            raise HTTPException(status_code=409, detail=f"Room '{name}' already exists")
        config.rooms.append(Room(name=name))
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("room.added", extra={"room": name})
    return {"name": name, "tasks": [], "task_cadences": {}}


@app.post("/api/rooms/reorder")
async def api_reorder_rooms(req: ReorderReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        config.rooms = _reorder_by_name(config.rooms, req.order, lambda r: r.name)
        save_config(config, CONFIG_PATH)
        out = [_room_payload(r) for r in config.rooms]
    bus.publish("config.changed")
    log.info("rooms.reordered")
    return out


@app.patch("/api/rooms/{name}")
async def api_rename_room(name: str, req: RenameRoomReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        new_name = req.name.strip()
        if not new_name:
            raise HTTPException(status_code=409, detail="Room name is empty")
        room = next((r for r in config.rooms if r.name == name), None)
        if room is None:
            raise HTTPException(status_code=404, detail=f"Room '{name}' not found")
        if new_name != name and any(r.name == new_name for r in config.rooms):
            raise HTTPException(status_code=409, detail=f"Room '{new_name}' already exists")
        room.name = new_name
        if config.full_clean is not None:
            config.full_clean.assignments = {
                m: [new_name if rn == name else rn for rn in rns]
                for m, rns in config.full_clean.assignments.items()
            }
        if config.swap is not None:
            config.swap.assignments = {
                m: (new_name if rn == name else rn)
                for m, rn in config.swap.assignments.items()
            }
        save_config(config, CONFIG_PATH)
        out = _room_payload(room)
    async with _history_lock:
        hist = load_history(HISTORY_PATH)
        rename_room_history(hist, name, new_name)
        save_history(hist, HISTORY_PATH)
    bus.publish("config.changed")
    log.info("room.renamed", extra={"old": name, "new": new_name})
    return out


@app.delete("/api/rooms/{name}")
async def api_delete_room(name: str):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        if not any(r.name == name for r in config.rooms):
            raise HTTPException(status_code=404, detail=f"Room '{name}' not found")
        config.rooms = [r for r in config.rooms if r.name != name]
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("room.deleted", extra={"room": name})
    return {"detail": f"Removed room '{name}'"}


@app.post("/api/rooms/{room_name}/tasks", status_code=201)
async def api_add_task(room_name: str, req: AddTaskReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        task = req.task.strip()
        room = next((r for r in config.rooms if r.name == room_name), None)
        if room is None:
            raise HTTPException(status_code=404, detail=f"Room '{room_name}' not found")
        if not task:
            raise HTTPException(status_code=409, detail="Task name is empty")
        if task in room.tasks:
            raise HTTPException(status_code=409, detail=f"Task '{task}' already exists in '{room_name}'")
        room.tasks.append(task)
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("task.added", extra={"room": room_name, "task": task})
    return {"task": task}


@app.patch("/api/rooms/{room_name}/tasks")
async def api_rename_task(room_name: str, req: RenameTaskReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        room = next((r for r in config.rooms if r.name == room_name), None)
        if room is None:
            raise HTTPException(status_code=404, detail=f"Room '{room_name}' not found")
        new_task = req.new_task.strip()
        if not new_task:
            raise HTTPException(status_code=409, detail="Task name is empty")
        if req.task not in room.tasks:
            raise HTTPException(status_code=404, detail=f"Task '{req.task}' not found in '{room_name}'")
        if new_task != req.task and new_task in room.tasks:
            raise HTTPException(status_code=409, detail=f"Task '{new_task}' already exists in '{room_name}'")
        room.tasks = [new_task if t == req.task else t for t in room.tasks]
        if req.task in room.task_cadences:
            room.task_cadences[new_task] = room.task_cadences.pop(req.task)
        save_config(config, CONFIG_PATH)
        out = _room_payload(room)
    async with _history_lock:
        hist = load_history(HISTORY_PATH)
        rename_task_history(hist, room_name, req.task, new_task)
        save_history(hist, HISTORY_PATH)
    bus.publish("config.changed")
    log.info("task.renamed", extra={"room": room_name, "old": req.task, "new": new_task})
    return out


@app.patch("/api/rooms/{room_name}/tasks/cadence")
async def api_set_task_cadence(room_name: str, req: SetTaskCadenceReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        room = next((r for r in config.rooms if r.name == room_name), None)
        if room is None:
            raise HTTPException(status_code=404, detail=f"Room '{room_name}' not found")
        if req.task not in room.tasks:
            raise HTTPException(status_code=404, detail=f"Task '{req.task}' not found in '{room_name}'")
        if req.cadence == "always":
            room.task_cadences.pop(req.task, None)
        else:
            room.task_cadences[req.task] = req.cadence
        save_config(config, CONFIG_PATH)
        out = _room_payload(room)
    bus.publish("config.changed")
    log.info("task.cadence_set", extra={"room": room_name, "task": req.task, "cadence": req.cadence})
    return out


@app.post("/api/rooms/{room_name}/tasks/reorder")
async def api_reorder_tasks(room_name: str, req: ReorderReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        room = next((r for r in config.rooms if r.name == room_name), None)
        if room is None:
            raise HTTPException(status_code=404, detail=f"Room '{room_name}' not found")
        room.tasks = _reorder_by_name(room.tasks, req.order, lambda t: t)
        save_config(config, CONFIG_PATH)
        out = _room_payload(room)
    bus.publish("config.changed")
    log.info("tasks.reordered", extra={"room": room_name})
    return out


# `:path` so tasks containing "/" (e.g. "Sweep / Vacuum") route properly.
@app.delete("/api/rooms/{room_name}/tasks/{task:path}")
async def api_delete_task(room_name: str, task: str):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        room = next((r for r in config.rooms if r.name == room_name), None)
        if room is None:
            raise HTTPException(status_code=404, detail=f"Room '{room_name}' not found")
        room.tasks = [t for t in room.tasks if t != task]
        room.task_cadences.pop(task, None)
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("task.deleted", extra={"room": room_name, "task": task})
    return {"detail": f"Removed task '{task}' from '{room_name}'"}


@app.get("/api/members")
async def api_members():
    config = load_config(CONFIG_PATH)
    return {
        "members": [_member_json(m, config.ntfy_base_url) for m in config.members],
        "ntfy_base_url": config.ntfy_base_url,
    }


@app.post("/api/members", status_code=201)
async def api_add_member(req: AddMemberReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=409, detail="Member name is empty")
        if any(m.name.lower() == name.lower() for m in config.members):
            raise HTTPException(status_code=409, detail=f"Member '{name}' already exists")
        config.members.append(Member(name=name))
        save_config(config, CONFIG_PATH)
        added = config.members[-1]
        base_url = config.ntfy_base_url
    bus.publish("config.changed")
    log.info("member.added", extra={"member": name})
    return _member_json(added, base_url)


@app.post("/api/members/{name}/notify")
async def api_notify_member(name: str):
    config = load_config(CONFIG_PATH)
    member = next((m for m in config.members if m.name == name), None)
    if member is None:
        raise HTTPException(status_code=404, detail=f"Member '{name}' not found")
    if notify_disabled():
        log.info("notify.disabled", extra={"trigger": "test", "member": name})
        return {"sent": False, "disabled": True}
    ok = await send_notification(
        member,
        "Test notification",
        ["Notifications are working!"],
        config.ntfy_base_url,
        config.dashboard_url,
        title="Chore Tracker test",
    )
    return {"sent": ok, "disabled": False}


@app.delete("/api/members/{name}")
async def api_delete_member(name: str):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        if not any(m.name == name for m in config.members):
            raise HTTPException(status_code=404, detail=f"Member '{name}' not found")
        config.members = [m for m in config.members if m.name != name]
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("member.deleted", extra={"member": name})
    return {"detail": f"Removed member '{name}'"}


@app.get("/api/settings")
async def api_settings():
    config = load_config(CONFIG_PATH)
    return _settings_json(config)


@app.patch("/api/settings")
async def api_update_settings(req: UpdateSettingsReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        data = config_to_dict(config)
        if req.timezone is not None:
            data["timezone"] = req.timezone.strip()
        if req.ntfy_base_url is not None:
            try:
                data["ntfy_base_url"] = _validate_http_url(req.ntfy_base_url, allow_empty=False)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        if req.dashboard_url is not None:
            try:
                data["dashboard_url"] = _validate_http_url(req.dashboard_url, allow_empty=True)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        if req.start_date is not None:
            try:
                data["start_date"] = date.fromisoformat(req.start_date.strip()).isoformat()
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid start_date — use YYYY-MM-DD")
        try:
            updated = AppConfig.model_validate(data)
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc.errors()[0]["msg"]))
        save_config(updated, CONFIG_PATH)
        _reschedule(updated)
    bus.publish("config.changed")
    log.info("settings.updated")
    return _settings_json(updated)


@app.post("/api/settings/notify-times", status_code=201)
async def api_add_notify_time(req: AddNotifyTimeReq):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        time = req.time.strip()
        updated = _save_notify_times(config, config.notify_times + [time])
    if updated is None:
        raise HTTPException(status_code=400, detail=f"Invalid time '{time}' — use HH:MM")
    bus.publish("config.changed")
    log.info("notify_time.added", extra={"time": time})
    return {"notify_times": updated.notify_times}


@app.delete("/api/settings/notify-times/{time}")
async def api_delete_notify_time(time: str):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        remaining = [t for t in config.notify_times if t != time]
        updated = _save_notify_times(config, remaining)
    bus.publish("config.changed")
    log.info("notify_time.deleted", extra={"time": time})
    return {"notify_times": updated.notify_times if updated else remaining}


def _checklist_json(config: AppConfig, idx: int, member: str) -> dict:
    rooms = _rooms_json(config, idx, member)
    first = rooms[0] if rooms else None
    return {
        "member": member,
        "full_clean": config.full_clean_active,
        "room_name": first["name"] if first else None,
        "tasks": first["tasks"] if first else [],
        "done": first["done"] if first else [],
        "rooms": rooms,
    }


@app.get("/api/checklist/{member}")
async def api_checklist_get(member: str):
    config = load_config(CONFIG_PATH)
    if not any(m.name == member for m in config.members):
        raise HTTPException(status_code=404, detail=f"Unknown member '{member}'")
    idx = get_day_index(config.start_date, config.today)
    return _checklist_json(config, idx, member)


@app.post("/api/checklist/{member}")
async def api_checklist_post(member: str, req: UpdateChecklistReq):
    config = load_config(CONFIG_PATH)
    if not any(m.name == member for m in config.members):
        raise HTTPException(status_code=404, detail=f"Unknown member '{member}'")
    if req.tasks is None and req.rooms is None:
        raise HTTPException(status_code=422, detail="Send tasks or rooms")
    idx = get_day_index(config.start_date, config.today)
    mine = {r.name: r for r in _member_rooms(config, member)}
    wanted = dict(req.rooms or {})
    if req.tasks is not None and mine:
        wanted.setdefault(next(iter(mine)), req.tasks)
    async with _history_lock:
        hist = load_history(HISTORY_PATH)
        for name, tasks in wanted.items():
            room = mine.get(name)
            if room is None:
                continue
            due_tasks = _due_tasks(room, config.today, hist)
            recorded = [t for t in tasks if t in set(room.tasks)]
            set_done(idx, name, recorded)
            record_room_done(hist, config.today, name, recorded, len(due_tasks))
            log.info(
                "checklist.updated",
                extra={"member": member, "room": name, "done": len(recorded)},
            )
        save_history(hist, HISTORY_PATH)
    out = _checklist_json(config, idx, member)
    bus.publish("checklist.changed")
    return {k: out[k] for k in ("member", "full_clean", "done", "rooms")}


@app.post("/api/checklist/{member}/complete")
async def api_checklist_complete(member: str):
    config = load_config(CONFIG_PATH)
    if not any(m.name == member for m in config.members):
        raise HTTPException(status_code=404, detail=f"Unknown member '{member}'")
    idx = get_day_index(config.start_date, config.today)
    async with _history_lock:
        hist = load_history(HISTORY_PATH)
        for room in _member_rooms(config, member):
            due_tasks = _due_tasks(room, config.today, hist)
            set_done(idx, room.name, due_tasks)
            record_room_done(hist, config.today, room.name, due_tasks, len(due_tasks))
            log.info(
                "checklist.completed",
                extra={"member": member, "room": room.name, "done": len(due_tasks)},
            )
        save_history(hist, HISTORY_PATH)
    out = _checklist_json(config, idx, member)
    bus.publish("checklist.changed")
    return {k: out[k] for k in ("member", "full_clean", "done", "rooms")}


@app.post("/api/swap")
async def api_swap_start(req: SwapReq | None = None):
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        if config.full_clean_active:
            raise HTTPException(status_code=409, detail="Cannot swap rooms during a full house clean")
        current = {m: rs[0] for m, rs in todays_rooms(config).items() if rs}
        if len(current) < 2:
            raise HTTPException(status_code=409, detail="Need at least two assigned members to swap")
        pair = req.members if req and req.members else list(current.keys())[:2]
        if len(pair) != 2 or pair[0] == pair[1]:
            raise HTTPException(status_code=400, detail="Provide two distinct member names")
        a, b = pair
        if a not in current or b not in current:
            raise HTTPException(status_code=404, detail="Unknown member for swap")
        swapped = dict(current)
        swapped[a], swapped[b] = current[b], current[a]
        config.swap = RoomSwap(date=config.today, assignments=swapped)
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("swap.started", extra={"a": a, "b": b})
    return {"active": True, "assignments": swapped}


@app.delete("/api/swap")
async def api_swap_stop():
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        config.swap = None
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("swap.stopped")
    return {"active": False}


@app.post("/api/full-clean")
async def api_full_clean_start():
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        if not config.rooms or not config.members:
            raise HTTPException(status_code=409, detail="Add rooms and members first")
        if config.full_clean_active:
            return {"active": True, "assignments": todays_rooms(config), "sent": [], "failed": []}
        idx = get_day_index(config.start_date, config.today)
        config.full_clean = FullClean(
            date=config.today,
            assignments=get_full_clean(idx, config.rooms, [m.name for m in config.members]),
        )
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("full_clean.started", extra={"date": str(config.today)})
    results = await notify_today(config, trigger="full_clean")
    return {
        "active": True,
        "assignments": todays_rooms(config),
        "sent": [n for n, ok in results.items() if ok],
        "failed": [n for n, ok in results.items() if not ok],
    }


@app.delete("/api/full-clean")
async def api_full_clean_stop():
    async with _config_lock:
        config = load_config(CONFIG_PATH)
        config.full_clean = None
        save_config(config, CONFIG_PATH)
    bus.publish("config.changed")
    log.info("full_clean.stopped")
    return {"active": False}


# ── Shopping lists ────────────────────────────────────────────────────────────

@app.get("/api/lists")
async def api_lists():
    return [_list_json(sl) for sl in load_lists(LISTS_PATH).lists]


@app.post("/api/lists", status_code=201)
async def api_add_list(req: AddListReq):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=409, detail="List name is empty")
        if store.find(name) is not None:
            raise HTTPException(status_code=409, detail=f"List '{name}' already exists")
        store.lists.append(ShoppingList(name=name))
        save_lists(store, LISTS_PATH)
        created = store.lists[-1]
    bus.publish("lists.changed")
    log.info("list.added", extra={"list": name})
    return _list_json(created)


@app.delete("/api/lists/{list_name}")
async def api_delete_list(list_name: str):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        existing = store.find(list_name)
        if existing is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        gone = [i.image for i in existing.items if i.image]
        store.lists = [sl for sl in store.lists if sl.name != list_name]
        save_lists(store, LISTS_PATH)
    for name in gone:
        photos.remove(PHOTOS_DIR, name)
    bus.publish("lists.changed")
    log.info("list.deleted", extra={"list": list_name})
    return {"detail": f"Removed list '{list_name}'"}


@app.post("/api/lists/{list_name}/items", status_code=201)
async def api_add_list_item(list_name: str, req: AddListItemReq):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        item = req.item.strip()
        if not item:
            raise HTTPException(status_code=409, detail="Item name is empty")
        existing = slist.find(item)
        if existing is not None and not existing.done:
            raise HTTPException(status_code=409, detail=f"'{item}' is already on {list_name}")
        if existing is not None:
            # Re-adding something already bought just puts it back on the list.
            existing.done = False
        else:
            slist.items.append(ListItem(name=item))
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    bus.publish("lists.changed")
    log.info("list_item.added", extra={"list": list_name, "item": item})
    return out


@app.put("/api/lists/{list_name}/items")
async def api_set_list_item(list_name: str, req: SetListItemReq):
    """Set (not flip) an item's bought state, so taps from two phones at once
    land on the same answer."""
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        entry = slist.find(req.item) if slist else None
        if entry is None:
            raise HTTPException(status_code=404, detail=f"'{req.item}' is not on {list_name}")
        entry.done = req.done
        if req.done:
            slist.remember_staple(entry.name)
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    bus.publish("lists.changed")
    log.info("list_item.toggled", extra={"list": list_name, "item": req.item, "done": req.done})
    return out


@app.patch("/api/lists/{list_name}/items")
async def api_rename_list_item(list_name: str, req: RenameListItemReq):
    """Rename a list item in place, preserving its bought flag and photo."""
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        new_item = req.new_item.strip()
        if not new_item:
            raise HTTPException(status_code=409, detail="Item name is empty")
        entry = slist.find(req.item)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"'{req.item}' is not on {list_name}")
        if new_item != req.item and slist.find(new_item) is not None:
            raise HTTPException(status_code=409, detail=f"'{new_item}' is already on {list_name}")
        entry.name = new_item
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    bus.publish("lists.changed")
    log.info("list_item.renamed", extra={"list": list_name, "old": req.item, "new": new_item})
    return out


@app.post("/api/lists/{list_name}/items/reorder")
async def api_reorder_list_items(list_name: str, req: ReorderReq):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        slist.items = _reorder_by_name(slist.items, req.order, lambda i: i.name)
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    bus.publish("lists.changed")
    log.info("list_items.reordered", extra={"list": list_name})
    return out


# `:path` so an item like "1/2 gallon milk" still routes
@app.delete("/api/lists/{list_name}/items/{item:path}")
async def api_delete_list_item(list_name: str, item: str):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        gone = [i.image for i in slist.items if i.name == item and i.image]
        slist.items = [i for i in slist.items if i.name != item]
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    for name in gone:
        photos.remove(PHOTOS_DIR, name)
    bus.publish("lists.changed")
    log.info("list_item.deleted", extra={"list": list_name, "item": item})
    return out


@app.post("/api/lists/{list_name}/clear")
async def api_clear_bought(list_name: str):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        cleared = [i for i in slist.items if i.done]
        removed = len(cleared)
        gone = [i.image for i in cleared if i.image]
        for i in cleared:
            slist.remember_staple(i.name)
        slist.items = [i for i in slist.items if not i.done]
        save_lists(store, LISTS_PATH)
        out = {
            **_list_json(slist),
            "removed": removed,
            "cleared": [{"name": i.name, "done": True} for i in cleared],
            "staples": slist.staples,
        }
    for name in gone:
        photos.remove(PHOTOS_DIR, name)
    bus.publish("lists.changed")
    log.info("list.cleared", extra={"list": list_name, "removed": removed})
    return out


@app.post("/api/lists/{list_name}/restore")
async def api_restore_list_items(list_name: str, req: RestoreListItemsReq):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        for spec in req.items:
            name = spec.name.strip()
            if not name:
                continue
            existing = slist.find(name)
            if existing is None:
                slist.items.append(ListItem(name=name, done=spec.done))
            else:
                existing.done = spec.done
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    bus.publish("lists.changed")
    log.info("list.restored", extra={"list": list_name, "count": len(req.items)})
    return out


@app.get("/api/lists/{list_name}/staples")
async def api_list_staples(list_name: str):
    store = load_lists(LISTS_PATH)
    slist = store.find(list_name)
    if slist is None:
        raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
    return {"staples": slist.staples}


@app.delete("/api/lists/{list_name}/staples/{item:path}")
async def api_delete_staple(list_name: str, item: str):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        slist.staples = [s for s in slist.staples if s != item]
        save_lists(store, LISTS_PATH)
        out = {"staples": slist.staples}
    bus.publish("lists.changed")
    return out


_PHOTO_TYPES = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp"}


@app.put("/api/lists/{list_name}/photo")
async def api_set_list_photo(list_name: str, item: str = Form(...), file: UploadFile = File(...)):
    # Read and validate upload bytes before acquiring the lock or reading YAML.
    data = await file.read(photos.MAX_BYTES + 1)
    too_big = len(data) > photos.MAX_BYTES
    ext = None if too_big else photos.sniff(data)
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        entry = slist.find(item)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"'{item}' is not on {list_name}")
        if too_big:
            raise HTTPException(status_code=413, detail="Photo is too big (max 10 MB)")
        if ext is None:
            raise HTTPException(
                status_code=415, detail="That file isn't a photo. Use JPEG, PNG, WebP or GIF."
            )
        old = entry.image
        entry.image = photos.save(PHOTOS_DIR, data, ext)
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    photos.remove(PHOTOS_DIR, old)
    bus.publish("lists.changed")
    log.info("list_item.photo_set", extra={"list": list_name, "item": item})
    return out


@app.delete("/api/lists/{list_name}/photo/{item:path}")
async def api_remove_list_photo(list_name: str, item: str):
    async with _lists_lock:
        store = load_lists(LISTS_PATH)
        slist = store.find(list_name)
        if slist is None:
            raise HTTPException(status_code=404, detail=f"List '{list_name}' not found")
        entry = slist.find(item)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"'{item}' is not on {list_name}")
        old = entry.image
        entry.image = None
        save_lists(store, LISTS_PATH)
        out = _list_json(slist)
    photos.remove(PHOTOS_DIR, old)
    bus.publish("lists.changed")
    log.info("list_item.photo_removed", extra={"list": list_name, "item": item})
    return out


# `:path` so an encoded "..%2F" (decoded to "/") still lands here, not on the SPA catch-all
@app.get("/api/photos/{name:path}")
async def api_photo(name: str):
    path = PHOTOS_DIR / name
    if not photos.NAME_RE.fullmatch(name) or not path.is_file():
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(
        path,
        media_type=_PHOTO_TYPES[name.rsplit(".", 1)[1]],
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.post("/api/notify/today")
async def api_notify_today():
    config = load_config(CONFIG_PATH)
    results = await notify_today(config)
    sent = [n for n, ok in results.items() if ok]
    failed = [n for n, ok in results.items() if not ok]
    return {"sent": sent, "failed": failed}


# ── SPA catch-all (registered last) ──────────────────────────────────────────

@app.get("/{full_path:path}")
async def spa_fallback(full_path: str):
    if full_path and "/" not in full_path and not full_path.startswith("."):
        candidate = DIST / full_path
        if candidate.is_file() and candidate.resolve().parent == DIST.resolve():
            media_type = ROOT_MEDIA_TYPES.get(candidate.suffix.lower())
            cache = "no-cache" if candidate.name == "sw.js" else "public, max-age=86400"
            return FileResponse(
                candidate,
                media_type=media_type,
                headers={"Cache-Control": cache},
            )
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse({"detail": "Frontend not built"}, status_code=404)
