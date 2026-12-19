import os
import re
import tempfile
import yaml
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, field_validator, model_validator

TaskCadence = Literal["always", "weekly", "biweekly", "monthly", "once"]
VALID_CADENCES = ("always", "weekly", "biweekly", "monthly", "once")


class Member(BaseModel):
    name: str

    @property
    def topic(self) -> str:
        # ntfy topic derived from the member's name, e.g. "Jade" → <base>/jade.
        # Sanitize to ntfy-safe characters to avoid path injection / invalid topics.
        slug = re.sub(r"[^a-z0-9_-]+", "-", self.name.lower()).strip("-")
        return slug or quote(self.name.lower(), safe="")


class Room(BaseModel):
    name: str
    tasks: list[str] = []
    task_cadences: dict[str, TaskCadence] = {}

    @model_validator(mode="before")
    @classmethod
    def parse_mixed_tasks(cls, data):
        """Accept plain string tasks AND ``{name, cadence}`` task dicts for back-compat."""
        if not isinstance(data, dict):
            return data
        raw_tasks = data.get("tasks") or []
        cadences = dict(data.get("task_cadences") or {})
        names: list[str] = []
        for entry in raw_tasks:
            if isinstance(entry, dict):
                name = str(entry.get("name", "")).strip()
                cadence = str(entry.get("cadence", "always")).strip().lower()
                if cadence not in VALID_CADENCES:
                    raise ValueError(f"Invalid task cadence: {cadence!r}")
                if name:
                    names.append(name)
                    if cadence != "always":
                        cadences[name] = cadence
            else:
                names.append(str(entry))
        return {**data, "tasks": names, "task_cadences": cadences}

    def cadence_of(self, task: str) -> str:
        return self.task_cadences.get(task, "always")

    def to_config_dict(self) -> dict:
        serialized_tasks: list[str | dict[str, str]] = []
        for t in self.tasks:
            c = self.task_cadences.get(t, "always")
            if c != "always":
                serialized_tasks.append({"name": t, "cadence": c})
            else:
                serialized_tasks.append(t)
        return {"name": self.name, "tasks": serialized_tasks}


class FullClean(BaseModel):
    date: date
    assignments: dict[str, list[str]]

    @field_validator("date", mode="before")
    @classmethod
    def parse_date(cls, v):
        if isinstance(v, str):
            return date.fromisoformat(v)
        return v


class RoomSwap(BaseModel):
    date: date
    assignments: dict[str, str]

    @field_validator("date", mode="before")
    @classmethod
    def parse_date(cls, v):
        if isinstance(v, str):
            return date.fromisoformat(v)
        return v


class AppConfig(BaseModel):
    start_date: date
    timezone: str = "America/Denver"
    ntfy_base_url: str = "https://ntfy.sh"
    dashboard_url: str = ""
    notify_times: list[str] = ["08:00"]
    members: list[Member] = []
    rooms: list[Room] = []
    full_clean: FullClean | None = None
    swap: RoomSwap | None = None

    @model_validator(mode="before")
    @classmethod
    def migrate_notify_time(cls, data):
        # Back-compat: older configs had a single `notify_time` string.
        if isinstance(data, dict) and "notify_time" in data and "notify_times" not in data:
            data = {**data, "notify_times": [data["notify_time"]]}
        return data

    @model_validator(mode="after")
    def validate_unique_members(self):
        seen: set[str] = set()
        for member in self.members:
            key = member.name.strip().lower()
            if key in seen:
                raise ValueError(f"Duplicate member name (case-insensitive): {member.name!r}")
            seen.add(key)
        return self

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            raise ValueError(f"Unknown timezone: {v!r}")
        return v

    @field_validator("start_date", mode="before")
    @classmethod
    def parse_date(cls, v):
        if isinstance(v, str):
            return date.fromisoformat(v)
        return v

    @field_validator("notify_times", mode="before")
    @classmethod
    def normalize_times(cls, v):
        """Accept a single "HH:MM", YAML 1.1 sexagesimal int, or a list; validate, zero-pad, dedupe, sort."""
        if isinstance(v, (str, int)) and not isinstance(v, bool):
            v = [v]
        normalized = []
        for raw in v:
            if isinstance(raw, int) and not isinstance(raw, bool):
                # PyYAML (YAML 1.1) parses unquoted times like 10:00 or 07:30 as base-60 minutes.
                h, m = divmod(raw, 60)
            else:
                try:
                    hh, mm = str(raw).strip().split(":")
                    h, m = int(hh), int(mm)
                except ValueError:
                    raise ValueError(f"notify time must be HH:MM, got {raw!r}")
            if not (0 <= h < 24 and 0 <= m < 60):
                raise ValueError(f"notify time out of range: {raw!r}")
            normalized.append(f"{h:02d}:{m:02d}")
        return sorted(set(normalized))

    @property
    def full_clean_active(self) -> bool:
        return self.full_clean is not None and self.full_clean.date == self.today

    @property
    def swap_active(self) -> bool:
        return self.swap is not None and self.swap.date == self.today

    @property
    def tzinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def today(self) -> date:
        """Current calendar date in the configured timezone.

        Using this instead of ``date.today()`` keeps the notion of "today" tied
        to the household's wall clock rather than the server's (UTC) clock.
        """
        return datetime.now(self.tzinfo).date()


def load_config(path: Path) -> AppConfig:
    if not path.exists():
        return AppConfig(start_date=date.today())
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    if not data:
        return AppConfig(start_date=date.today())
    return AppConfig.model_validate(data)


def config_to_dict(config: AppConfig) -> dict:
    data = {
        "start_date": config.start_date.isoformat(),
        "timezone": config.timezone,
        "ntfy_base_url": config.ntfy_base_url,
        "dashboard_url": config.dashboard_url,
        "notify_times": config.notify_times,
        "members": [m.model_dump() for m in config.members],
        "rooms": [r.to_config_dict() for r in config.rooms],
    }
    if config.full_clean is not None:
        data["full_clean"] = {
            "date": config.full_clean.date.isoformat(),
            "assignments": config.full_clean.assignments,
        }
    if config.swap is not None:
        data["swap"] = {
            "date": config.swap.date.isoformat(),
            "assignments": config.swap.assignments,
        }
    return data


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def save_config(config: AppConfig, path: Path) -> None:
    data = config_to_dict(config)
    _atomic_write_text(path, yaml.dump(data, default_flow_style=False, sort_keys=False))
