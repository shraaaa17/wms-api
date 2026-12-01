# Warehouse Management System - API

Django REST Framework backend for the 5x5 warehouse take-home. The React UI lives in a separate repository (see the UI repo's `README.md`, `DESIGN.md` and `AI_USAGE.md`).

- **Supported Python:** 3.10 - 3.13 (developed on 3.12). **Django 5.2 LTS**, DRF 3.16.
- **Database:** SQLite locally (`SQLITE_PATH`), any `DATABASE_URL` database when hosted (we use free Postgres).

## Quick start (local)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # optional; or just export the variables you need
python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

Health check (no login needed): `GET /health/`

### Demo accounts

`seed_demo` creates `demo_admin`, `demo_auditor`, `demo_technician`. Passwords are **never** in this repository:

| Role | Username env | Password env |
|---|---|---|
| Admin | `EVAL_ADMIN_USERNAME` | `EVAL_ADMIN_PASSWORD` |
| Auditor | `EVAL_AUDITOR_USERNAME` | `EVAL_AUDITOR_PASSWORD` |
| Technician | `EVAL_TECHNICIAN_USERNAME` | `EVAL_TECHNICIAN_PASSWORD` |

Usernames default to the `demo_*` names. If a password variable is missing and the account does not exist yet, a random password is generated and printed once. Re-running with a password variable set updates that account's password.

### `seed_demo` is safe to repeat
- Accounts are created or updated, never duplicated.
- The shuttle is created only if none exists.
- Sample pallets are created only if no `DEMO-` pallet exists. Only pallets whose barcode starts with `DEMO-` are ever touched.
- `python manage.py seed_demo --reset-demo-data` is the only destructive option: it deletes **only** `DEMO-` pallets and regenerates them.
- Sample history uses a fixed random seed, so the *pattern* is identical every run (dates are relative to "now": 8 pallets currently stored, 14 that came and went during the last week).

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SQLITE_PATH` | `./db.sqlite3` | SQLite file path |
| `DATABASE_URL` | - | Hosted database; overrides SQLite |
| `DJANGO_SECRET_KEY` | insecure dev key | **Must be set** on any hosted deployment |
| `DJANGO_DEBUG` | `0` | `1` for debug mode |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated hosts |
| `CORS_ALLOWED_ORIGINS` | empty | Comma-separated UI origins allowed to call the API |
| `TOKEN_TTL_HOURS` | `168` | Session lifetime |
| `LOGIN_THROTTLE_RATE` | `60/min` | Login attempts per client |
| `TIME_ZONE` | `Asia/Kolkata` | Defines what "a day" means on the dashboard |

`evaluation.json` sets the host/CORS variables, runs `seed_demo` after migrations, and uses `/health/` as the ready path.

## Tests

```bash
python manage.py test        # 49 tests, about half a second
```

## API summary

All requests/responses are JSON. Authenticate with `Authorization: Bearer <token>`.

| Method + path | Who | What |
|---|---|---|
| `POST /api/auth/login/` | anyone | `{username, password}` -> `{token, user}` |
| `POST /api/auth/logout/` | logged in | Ends this session only |
| `GET /api/auth/me/` | logged in | Current user |
| `GET /api/warehouse/map/` | logged in | 25 cells, occupancy, pallet details, summary |
| `GET /api/pallets/` , `GET /api/pallets/<id>/` | logged in | `?status=stored\|unloaded\|all&search=&limit=` |
| `GET /api/shuttle/` | logged in | Shuttle id, status, battery |
| `POST /api/pallets/load/` | technician, admin | Load a pallet |
| `POST /api/locations/<code>/unload/` | technician, admin | Unload the pallet at that location |
| `GET /api/dashboard/` | auditor, admin | Stats, 7-day history, pallets, recent activity |
| `GET/POST /api/users/` , `PATCH/DELETE /api/users/<id>/` , `POST /api/users/<id>/set-password/` | admin | User administration |

Errors always look like `{"code": "location_occupied", "detail": "...", "fields": {...}}`.
Status codes: 400 invalid input, 401 not logged in, 403 role not allowed, 404 not found, 409 conflicts with current warehouse state, 429 too many logins.

## Key decisions (full reasoning in the UI repo's `DESIGN.md`)

- **Permissions are enforced on the server** by role permission classes; the UI only mirrors them.
- **Rules live in the database too:** partial unique constraints stop two stored pallets sharing a location, pallet number or barcode, even under simultaneous requests (the loser gets a clear 409).
- **Unload keeps the record** (`status=unloaded`, with who/when). Pallet numbers, barcodes and locations can be reused afterwards.
- **Occupancy history is derived from real pallet records** (`loaded_at` / `unloaded_at`), so the chart can never disagree with the map. Each past day is the occupancy at 23:59:59 local time; today is the live count.
- **Sessions:** one token per login (hashed at rest), expiring, revocable. Passwords: 12-128 characters, no spaces. Resetting a password or removing access signs the user out everywhere.
- **Remove access = deactivate**, so "who loaded this pallet" history survives. Admin accounts can only be created by seeding and are protected from edits via the API.

## Known limitations

- Login throttling is per server process (in-memory), so it is approximate with several workers.
- No pagination beyond the `limit` parameter; fine for 24 locations.
- Shuttle values are read from the database only; nothing updates them.
