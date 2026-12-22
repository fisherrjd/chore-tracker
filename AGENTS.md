# AGENTS.md

## What this is

A single-household chore tracker: a FastAPI JSON API server that rotates rooms among members on a daily round-robin and pushes [ntfy](https://ntfy.sh) notifications. The frontend is a Vue 3 SPA on Jade's theme (`@fisherrjd/ui`) served by FastAPI. Deployed as a single-replica container on k8s (see `OPS.md`).

## Commands

The dev shell is provided by Nix + direnv (`.envrc` → `use nix`), which puts Python and Bun on `PATH`. Do **not** invoke `uv` to run, test, or boot the Python app — the Nix-provided environment already has everything.

```bash
# Python / backend
pytest                       # full suite (config in pyproject.toml: -q, testpaths=tests)
pytest tests/test_web.py     # one file
pytest tests/test_scheduler.py::test_name   # one test
python main.py               # run backend on http://0.0.0.0:3030 (CHORE_RELOAD=1 for reload; CHORE_PORT to move it)
chore-tracker                # console script entrypoint (chore_tracker.main:cli)

# Frontend (from frontend/)
bun install                  # install / sync deps
bun run dev                  # Vite dev server on :3031, proxies /api → :3030 (VITE_BACKEND to move it)
bun run build                # production build → frontend/dist/
ui-update                    # devshell: pull the latest @fisherrjd/ui, typecheck; commit frontend/bun.lock
```

There is no linter/formatter configured in this repo.

## Docs

`docs/usage.md` (for people) and `openapi.json` (the HTTP API spec) must be kept current with every change. The spec is hand-written (the routes have no response models, so FastAPI's generated spec would lack response schemas and error codes): when you add, remove or change a route, edit `openapi.json` by hand, keeping 2-space indent and a trailing newline. `tests/test_openapi.py` asserts every registered `/api/*` route is documented.

## Architecture

### Backend (`chore_tracker/`)

Request/notification flow centers on `chore_tracker/main.py` (FastAPI app + `/api/*` routes + APScheduler wiring). The supporting modules are deliberately small and single-purpose:

- **`scheduler.py`** — pure rotation math, no I/O. `get_assignment(day_index, rooms, people)` is the core: a round-robin that handles both divisible and non-divisible `(len(rooms), len(people))` counts fairly (divisible uses the exact half-cycle/section formula; non-divisible advances by `n_people` and shifts member offsets per lap so every room is covered and every person cleans every room equally). Day index is `(today - start_date).days`. Also holds the full-house-clean math: `get_full_clean` (greedy split by task count, no divisibility rule), `resolve_full_clean` (saved split vs. current rooms/members; never moves an assigned room) and `todays_rooms(config)` → `{member: [rooms]}`, the single source for who cleans what today (used by `main.py` and `notifier.py`). `get_schedule` stays the plain rotation.
- **`config.py`** — Pydantic `AppConfig` loaded from / saved to YAML. `today` and `tzinfo` are computed from the configured `timezone`, **not** the server clock. `save_config` writes atomically via a `.tmp` + `replace`. `dashboard_url` is used by `notifier.py` for the `Click` deep-link header. Optional `full_clean: FullClean {date, assignments}` is saved in the YAML; `full_clean_active` is true only when its date is today, so it expires by itself. `config_to_dict` must keep round-tripping it, since every mutation route saves through it.
- **`notifier.py`** — builds and POSTs ntfy messages. Each member's topic is `name.lower()` appended to `ntfy_base_url`; the notification's `Click` header deep-links to `{dashboard_url}/checklist/{member}`. During an active full clean each member gets one message (`Full house clean: N rooms`) with tasks grouped per room.
- **`checks.py`** — in-memory, process-local checklist state keyed `day_index -> room -> tasks` (by room, not member, so ticks survive mode changes; with more members than rooms, two people on one room share ticks). Intentionally **not** persisted.
- **`lists.py`** — household shopping lists (named lists like "Costco" or "Target", each holding items with a `done` flag), persisted to their own YAML file (`lists.yaml` beside the config, or `CHORE_LISTS`). Pure load/save + small Pydantic models; the `/api/lists` routes in `main.py` do the mutations.
- **`photos.py`** — pure helpers for list-item photos: `sniff` (magic-byte type check, no Pillow), `save`/`remove` (atomic write, `<uuid4hex>.<ext>` names), `NAME_RE`, `MAX_BYTES` (10 MB). Files live in `PHOTOS_DIR` (`CHORE_PHOTOS`, default `list-photos/` beside `lists.yaml`), created on first upload.
- **`logging_config.py`** — logfmt formatter to stdout. App code emits structured events via `log.info("event.name", extra={...})`.

### Frontend (`frontend/`)

Vue 3 SPA: `<script setup>` + TypeScript, Vite, Tailwind CSS v4, vue-router (history mode), built on
Jade's theme: `@fisherrjd/ui` (the npm package, version in `frontend/package.json`, resolved in `bun.lock`) supplies the app frame
(`AppShell`, `PageHeader`), the shadcn-vue primitives, the empty/error/confirm states and the theme.
The look is the `ui({ … })` call in `vite.config.ts` (purple `#8b5cf6` + orange `#ff8a3d` on cream, neutral `#3b2a1e`, danger `#d93a3a`, Fredoka/Nunito/Cascadia Code, block style, radius 14, pinned light). Use theme tokens (`text-success`, `bg-warning`, …), never Tailwind palette colors.

```
frontend/
  package.json            bun deps (@fisherrjd/ui from npm)
  vite.config.ts          Vite + @tailwindcss/vite + ui() theme + /api proxy
  tsconfig*.json
  src/
    main.ts  App.vue      App.vue = AppShell + nav
    router.ts             vue-router, history mode; /styleguide is dev-only
    lib/api.ts            typed fetch client (all /api/* calls)
    lib/photo.ts          shrinkPhoto (canvas re-encode only if >900 KB or >1280 px; GIFs pass through) + uploadPhoto
    types.ts              TS types mirroring the backend models
    assets/index.css      tailwind + @fisherrjd/ui/styles.css (+ app-only CSS)
    components/           domain patterns from app-template (checklist, forms, …)
    views/
      HomeView.vue        today cards + 14-day schedule + notify button + Full house clean button/confirm/banner
      ListsView.vue       shopping lists: items, bought toggles, clear bought, item photos (thumbnail, viewer dialog, attach-on-add)
      RoomsView.vue       rooms + tasks CRUD
      MembersView.vue     members CRUD + ntfy links
      SettingsView.vue    notify-times CRUD
      ChecklistView.vue   /checklist/:member (one section per room, debounced auto-save)
```

`/styleguide` (the theme lab) exists only under `bun run dev`; builds never include it.

### JSON API (`/api/*`)

All mutations accept JSON bodies and return JSON. Errors use `{"detail": "..."}` with appropriate HTTP status.

| Method | Path | Description |
|---|---|---|
| GET | `/api/home` | today's assignments + done_map + 14-day schedule + `full_clean`, `full_clean_rooms` |
| POST | `/api/full-clean` | split all rooms between members for today, notify (409 without rooms/members; re-POST when active is a no-op, no notify) |
| DELETE | `/api/full-clean` | back to normal rotation (no notification) |
| GET | `/api/schedule` | 14-day schedule |
| GET/POST | `/api/rooms` | list rooms / add room |
| DELETE | `/api/rooms/{name}` | remove room |
| POST | `/api/rooms/{room}/tasks` | add task |
| DELETE | `/api/rooms/{room}/tasks/{task}` | remove task |
| GET/POST | `/api/members` | list / add member |
| DELETE | `/api/members/{name}` | remove member |
| GET | `/api/settings` | notify_times + timezone |
| POST | `/api/settings/notify-times` | add notify time |
| DELETE | `/api/settings/notify-times/{time}` | remove notify time |
| GET | `/api/checklist/{member}` | today's checklist: `rooms[{name,tasks,done}]`, `full_clean`, plus first room as `room_name`/`tasks`/`done` |
| POST | `/api/checklist/{member}` | record ticks: `{tasks}` (first room) or `{rooms: {room: [tasks]}}` (replaces listed rooms; rooms not held today are dropped; neither → 422); returns post-save rooms |
| POST | `/api/notify/today` | fire notifications now |
| GET/POST | `/api/lists` | shopping lists / add list |
| DELETE | `/api/lists/{name}` | remove list |
| POST | `/api/lists/{list}/items` | add item (re-adding a bought one puts it back) |
| PUT | `/api/lists/{list}/items` | set an item's bought state (`{item, done}`) |
| DELETE | `/api/lists/{list}/items/{item}` | remove item |
| POST | `/api/lists/{list}/clear` | drop bought items |
| PUT | `/api/lists/{list}/photo` | multipart `item`+`file`: set/replace the item's photo (404 list, 404 item, 413, 415) |
| DELETE | `/api/lists/{list}/photo/{item}` | remove the item's photo |
| GET | `/api/photos/{name}` | serve a photo (immutable cache; strict name regex, else 404 JSON) |

List JSON items are `{name, done, image_url}`; `image_url` is `/api/photos/<file>` or null. Removing an item, clearing bought items or removing a list deletes their photo files.

### Three state stores, by design

1. **Config (durable)** — rooms, members, notify times, the day's full-clean split. Persisted to `config.yaml`. In production this is a mounted file at `/data/config.yaml` (env `CHORE_CONFIG`).
2. **Checklist completion (ephemeral)** — `checks._state`, in-process, daily.
3. **Shopping lists (durable, not config)** — `lists.yaml` beside the config
   file by default (override with env `CHORE_LISTS`). Kept separate so
   shopping churn never rewrites `config.yaml`. A missing file seeds one empty
   "Groceries" list in memory; an existing empty file stays empty. Every
   request re-reads it via `load_lists`; writes are atomic like config.

### SPA serving

FastAPI serves the built SPA:
- `/assets/*` → `frontend/dist/assets/` (conditional mount, skipped if absent)
- `/{full_path:path}` catch-all → a single-segment file that exists in `frontend/dist/` (PWA files copied from `frontend/public/`: `favicon.svg`, `manifest.webmanifest`, `icon-*.png`, `apple-touch-icon.png`; cached 1 day), else `frontend/dist/index.html` (404 gracefully if not built)

Vue Router handles client-side routing for `/`, `/lists`, `/rooms`, `/members`, `/settings`, `/checklist/:member`, and a catch-all 404 view. The `/checklist/{member}` route is the ntfy notification deep-link target.

### Scheduling

Notifications fire from an in-process `AsyncIOScheduler`. Works **only at replicas: 1**.

**`CHORE_NOTIFY=off`** turns notifications off entirely: the scheduler is not started and `_reschedule` adds no jobs (so the notify-time routes still work but schedule nothing), and `notify_today` logs `notify.disabled` and POSTs nothing. `/api/notify/today` still answers `{"sent": [], "failed": []}`. Unset or any other value keeps the normal behaviour. The env var is checked at call time (`notifier.notify_disabled()`).

## Decisions

- One photo per item, uploaded (not a pasted URL), settable on add and later (add/replace/remove). A photo is a reference shot for shoppers; replacing is simpler than a gallery.
- File inputs are `<input type="file" accept="image/*">` with **no** `capture`, so phones get camera/gallery and computers a file dialog.
- The browser shrinks big photos (<~900 KB) so the default 1 MB ingress limit works; the server accepts up to 10 MB.

- Full house clean splits rooms balanced by task count (a big room counts for more), not alternately: the ask was an even split and room sizes differ a lot.
- The split is saved in `config.yaml` with its date (not in memory) so a restart neither undoes the day's plan nor reshuffles it; tomorrow the rotation is back with no cleanup.
- Not done: manual room choice, multi-day cleans, a notification on "Back to normal", persisting ticks.

- PWA icon: a broom on a purple tile, full set (favicon SVG + manifest + PNGs) so phones show a real home-screen icon. PNGs are drawn by the stdlib script `frontend/scripts/make_icons.py` (no new tools; iOS ignores SVG touch icons); rerun `python frontend/scripts/make_icons.py` and commit the PNGs to change the art. `favicon.svg` is the source of truth.

## Conventions & gotchas

- **Root static files:** Vite copies `public/` to the `dist/` root, but only `/assets` is mounted, so `spa_fallback` serves existing single-segment files from `DIST` (resolved parent must equal `DIST`; no traversal). Tests: `tests/test_web.py`, `tests/test_icons.py`.

- **Full clean:** always use `scheduler.todays_rooms(config)` for "who has which rooms today"; never `get_assignment` directly in routes/notifier. `/api/schedule` and `schedule` in `/api/home` deliberately ignore a full clean.
- **Checklist saves:** `ChecklistView.vue` watches `done` with `{ deep: true }` (guarded by `seeding`) because it is a `Record<room, tasks>`; after each save it compares the response's rooms to the screen and re-seeds + toasts if the mode changed elsewhere.

- **Photo routes:** `GET /api/photos/{name:path}` must stay `:path` so traversal attempts 404 here instead of falling to the SPA catch-all. Validate order on upload: list, item, size, type.
- **Frontend multipart:** `lib/api.ts` must not set a JSON Content-Type for `FormData`. A non-JSON 413 (ingress) becomes "Photo is too big for the server".
- **Buttons in forms:** every non-submit button in `ListsView.vue` needs `type="button"`; the viewer dialog renders outside any `<form>`.
- **List item rows:** long names wrap, never truncate. In narrow cards (container query `@sm` on the card, not the viewport) the row actions live in a ⋮ dropdown; wide cards show them inline. Add a new row action to both.
- **Acceptance tests:** `cd frontend && bun run test:acceptance` (Playwright from Nix, linked into `node_modules` by `scripts/acceptance.sh`; not a dep, tests live in `frontend/tests/acceptance/`).

- **Path resolution:** `CHORE_BASE` and `CHORE_CONFIG` are read at *import time* in `main.py`. Tests set both in `tests/conftest.py` before importing the app.
- **Tests skip the lifespan:** the `client` fixture builds `TestClient(app)` without a `with` block so the scheduler never starts during tests.
- **SPA in tests:** `tests/conftest.py` points `CHORE_BASE` at a temp dir with a stub `frontend/dist/index.html`, so the catch-all is tested without a frontend build. All API tests use `/api/*` routes explicitly.
- **Test photos:** `fresh_state` also wipes `PHOTOS_DIR`; tests generate tiny images themselves.
- **Test helpers (`tests/helpers.py`):** `default_config()` seeds a known-good config (2 members: Alice/Bob, 4 rooms, `America/Denver` timezone, today as `start_date` so `day_index = 0`). `write_config()` writes a raw dict to the temp config file. Both are called by the `autouse` `fresh_state` fixture — every test starts from this baseline.
- **`goals/`** — planning/design markdown files, not code.
- **Config back-compat:** `AppConfig` migrates the legacy single `notify_time` string to `notify_times`.
- **Python 3.13** required (`requires-python`).

## Releases & deploy

Full process is in `OPS.md`. The version lives in `pyproject.toml` (single source of truth). CI (`.github/workflows/docker-publish.yml`) is pyproject-version-driven. **Merge to `main`** → publishes `ghcr.io/fisherrjd/chore-tracker:X.Y.Z`, tags git, bumps patch. Patch releases are automatic; for minor/major, bump `version` in `pyproject.toml` before merging.

The Dockerfile is multi-stage: Bun builds the SPA to `frontend/dist/`; Python stage copies it in and runs `uvicorn chore_tracker.main:app --host 0.0.0.0 --port 3030` (runtime dependencies only via `uv sync --frozen --no-dev --no-install-project`; `pytest` lives in `[dependency-groups].dev`).

## Factory

`factory.toml` at the repo root is the recipe for jade's software factory (factory.jade.rip). The factory reads it from `main` only, never from a PR branch, so changes to it take effect once merged. Its checks, each run with `bash -c` from the repo root, are:

1. `cd frontend && bun install --frozen-lockfile`
2. `cd frontend && bun run build` (typechecks too)
3. `pytest`

Serving for acceptance tests and PR previews both set `CHORE_NOTIFY=off`, so they never send real ntfy pushes. The served app runs on an initially missing `CHORE_CONFIG` file (no rooms or members); the preview uses the image's baked `config.yaml`.
