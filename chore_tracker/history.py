"""Durable daily completion history stored beside ``config.yaml`` (or ``CHORE_HISTORY``).

Tracks per-day completed tasks, last-cleaned dates per room, and last-done dates
per (room, task) for cadence scheduling and household streak badges.
"""
from datetime import date, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel

from .checks import set_done
from .config import _atomic_write_text

CADENCES = ("always", "weekly", "biweekly", "monthly", "once")
_CADENCE_DAYS = {"weekly": 7, "biweekly": 14, "monthly": 28}


class CompletionHistory(BaseModel):
    days: dict[str, dict[str, list[str]]] = {}
    last_cleaned: dict[str, str] = {}
    task_last_done: dict[str, dict[str, str]] = {}


def load_history(path: Path) -> CompletionHistory:
    if not path.exists():
        return CompletionHistory()
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    if not data:
        return CompletionHistory()
    return CompletionHistory.model_validate(data)


def save_history(history: CompletionHistory, path: Path) -> None:
    data = history.model_dump()
    _atomic_write_text(path, yaml.dump(data, default_flow_style=False, sort_keys=False))


def record_room_done(
    history: CompletionHistory,
    day: date,
    room: str,
    done_tasks: list[str],
    total_tasks: int,
) -> None:
    day_key = day.isoformat()
    unique_done = sorted(set(done_tasks))
    day_entry = history.days.setdefault(day_key, {})
    if unique_done:
        day_entry[room] = unique_done
    else:
        day_entry.pop(room, None)
        if not day_entry:
            history.days.pop(day_key, None)

    if total_tasks > 0 and len(unique_done) >= total_tasks:
        prev = history.last_cleaned.get(room)
        if prev is None or day_key >= prev:
            history.last_cleaned[room] = day_key
    elif history.last_cleaned.get(room) == day_key:
        # Unchecked a task on the most recent full-clean date — recompute fallback.
        fallback = None
        for d in sorted(history.days, reverse=True):
            if d < day_key and history.days[d].get(room):
                fallback = d
                break
        if fallback:
            history.last_cleaned[room] = fallback
        else:
            history.last_cleaned.pop(room, None)

    if unique_done:
        room_tasks = history.task_last_done.setdefault(room, {})
        for task in unique_done:
            prev = room_tasks.get(task)
            if prev is None or day_key >= prev:
                room_tasks[task] = day_key


def rename_room_history(history: CompletionHistory, old_name: str, new_name: str) -> None:
    if old_name == new_name:
        return
    for day_entry in history.days.values():
        if old_name in day_entry:
            day_entry[new_name] = day_entry.pop(old_name)
    if old_name in history.last_cleaned:
        history.last_cleaned[new_name] = history.last_cleaned.pop(old_name)
    if old_name in history.task_last_done:
        history.task_last_done[new_name] = history.task_last_done.pop(old_name)


def rename_task_history(history: CompletionHistory, room: str, old_task: str, new_task: str) -> None:
    if old_task == new_task:
        return
    for day_entry in history.days.values():
        if room in day_entry:
            day_entry[room] = [new_task if t == old_task else t for t in day_entry[room]]
    room_tasks = history.task_last_done.get(room)
    if room_tasks and old_task in room_tasks:
        room_tasks[new_task] = room_tasks.pop(old_task)


def hydrate_today(history: CompletionHistory, day_idx: int, today: date) -> None:
    day_entry = history.days.get(today.isoformat(), {})
    for room, tasks in day_entry.items():
        set_done(day_idx, room, tasks)


def compute_streak(history: CompletionHistory, today: date) -> int:
    """Count consecutive days (ending today, or yesterday if today has no ticks yet)
    with at least one recorded completed task."""
    active_days = {
        d for d, rooms in history.days.items() if any(bool(tasks) for tasks in rooms.values())
    }
    if not active_days:
        return 0
    cursor = today
    if cursor.isoformat() not in active_days:
        cursor = today - timedelta(days=1)
        if cursor.isoformat() not in active_days:
            return 0
    streak = 0
    while cursor.isoformat() in active_days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def days_since_cleaned(history: CompletionHistory, today: date) -> dict[str, int]:
    out: dict[str, int] = {}
    for room, iso in history.last_cleaned.items():
        try:
            d = date.fromisoformat(iso)
        except ValueError:
            continue
        out[room] = max(0, (today - d).days)
    return out


def is_task_due(cadence: str, today: date, last_done_iso: str | None) -> bool:
    if cadence == "always" or not last_done_iso:
        return True
    try:
        last_done = date.fromisoformat(last_done_iso)
    except ValueError:
        return True
    if last_done >= today:
        # Keep checked-off tasks visible for the rest of the day they were completed.
        return True
    if cadence == "once":
        return False
    interval = _CADENCE_DAYS.get(cadence)
    if interval is None:
        return True
    return (today - last_done).days >= interval
