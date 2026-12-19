# Chore Tracker

A single-household chore tracker and shared shopping list app. A FastAPI backend rotates rooms among household members on a daily round-robin and pushes [ntfy](https://ntfy.sh) reminders, while a Vue 3 SPA serves today's view, per-member checklists, shopping lists (with item photos), rooms, members, and settings.

## Features

- **Daily room rotation** — fair round-robin covering every room (supports both divisible and non-divisible room/member counts), plus a 14-day schedule preview.
- **Full house clean** — one-day catch-up split balanced by task count across members; expires automatically the next day.
- **Interactive checklists** — per-member mobile-friendly checklist deep-linked from ntfy notifications (`/checklist/{member}`).
- **Shared shopping lists** — durable `lists.yaml` store (separate from `config.yaml`) with bought toggles, clear-bought, and optional reference photos per item (browser shrinks to <900 KB; server accepts up to 10 MB).
- **Scheduled ntfy reminders** — in-process APScheduler firing in the configured household timezone.

## Quick Start

The repo includes a Nix dev environment (`.envrc` → `use nix`) providing Python 3.13, `pytest`, `uv`, and Bun.

```bash
# Backend tests
pytest

# Run backend (port 3030; set CHORE_PORT to override, CHORE_RELOAD=1 for dev reload)
python main.py

# Frontend dev server (port 3031, proxies /api → :3030)
cd frontend
bun install
bun run dev

# Frontend typecheck & production build
cd frontend
bun run build
```

## Configuration

Runtime data lives alongside `CHORE_CONFIG` (default `./config.yaml`, container `/data/config.yaml`):

| Env var | Purpose | Default |
|---|---|---|
| `CHORE_CONFIG` | Path to `config.yaml` (rooms, members, notify times, timezone) | `<base>/config.yaml` |
| `CHORE_LISTS` | Path to `lists.yaml` (shopping lists) | `<config dir>/lists.yaml` |
| `CHORE_PHOTOS` | Directory for uploaded list-item photos | `<lists dir>/list-photos/` |
| `CHORE_PORT` | Listen port for `python main.py` / `chore-tracker` CLI | `3030` |
| `CHORE_RELOAD` | Set to `1` to enable uvicorn auto-reload in dev | unset (off) |
| `CHORE_NOTIFY` | Set to `off` to disable APScheduler and outbound ntfy POSTs | unset (on) |

## Docs

- [`docs/usage.md`](docs/usage.md) — user guide
- [`openapi.json`](openapi.json) — hand-written HTTP API specification
- [`OPS.md`](OPS.md) — release, versioning, and cluster deployment guide
- [`AGENTS.md`](AGENTS.md) — architecture & contributor notes
