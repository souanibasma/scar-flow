# SCAR FLOW

**SCAR FLOW** is a business management web application for **SCAR**, a Tunisian online clothing store running on Shopify ([scartn.shop](https://scartn.shop)). Customers pay cash on delivery, so money and products are spread between the shop, the delivery companies and the customers. SCAR FLOW shows at any time **where the money and the products are**, and prevents the losses caused by selling products that are no longer in stock.

It was built as a final-year engineering project (PFE).

---

## Table of contents

1. [Main features](#main-features)
2. [Technologies used](#technologies-used)
3. [Project structure](#project-structure)
4. [Prerequisites](#prerequisites)
5. [Installation (step by step)](#installation-step-by-step)
6. [Configuration (`.env`)](#configuration-env)
7. [Database](#database)
8. [Running the application](#running-the-application)
9. [First account (owner)](#first-account-owner)
10. [Development mode and tests](#development-mode-and-tests)
11. [Docker (optional)](#docker-optional)
12. [Backup and moving your data to another PC](#backup-and-moving-your-data-to-another-pc)
13. [Troubleshooting](#troubleshooting)
14. [More documentation](#more-documentation)

---

## Main features

- **Dashboard**: cash available today, money still held by delivery companies, revenue, money "outside your hands".
- **Orders**: 14-state order life cycle (new → confirmed → shipped → delivered / returned …) with an independent 7-state payment cycle; partial deliveries.
- **Stock**: two locations (Main Stock, Return Stock) plus damaged stock, manual stock entry and counts, full movement history.
- **Stock reservation**: overselling is impossible, even with simultaneous orders; shortages are tracked and resolved.
- **Returns** with quality control, **transfers** from couriers and **reconciliation** of what each courier owes.
- **Finance and accounting**: expenses (with recurrence), profit and loss, reports exported as CSV.
- **Forecasts** of sales and stock needs, with their reliability.
- **Customers** view.
- **Assistant**: a built-in assistant, or Claude (Anthropic) when an API key is configured.
- **Accounts**: sign up / sign in with email and password, optional Google sign-in, password reset, team members approved by the owner.
- **Integrations**: Shopify (products, orders, inventory, read-only), delivery companies configured from the interface without code.
- Audit log and contextual explanations (glossary) for non-specialists.

---

## Technologies used

| Layer | Technology |
|---|---|
| Backend | Python 3.10+, FastAPI, Uvicorn, SQLAlchemy 2, Alembic (database migrations), Pydantic Settings, Argon2 (passwords), cryptography |
| Database | PostgreSQL 12 or newer (a private local cluster on port **5433** is created automatically) |
| Frontend | React 19, TypeScript, Vite 6, Tailwind CSS 4, Zustand, Recharts, React Router |
| Integrations | Shopify Admin API, Anthropic Claude API (optional), Google OAuth (optional), SMTP (optional) |
| Tests | pytest (141 tests, run on a separate database) |
| Tooling | PowerShell start script (`start.ps1`), optional Docker / Docker Compose |

---

## Project structure

```text
scar-flow/
├── start.ps1                 # ONE command: installs, configures, starts the database and the server
├── .env.example              # Template of the configuration file (.env is created from it)
├── Dockerfile                # Optional: container image (frontend build + backend)
├── docker-compose.yml        # Optional: app + PostgreSQL with Docker
├── scripts/
│   ├── init_env.py           # Creates .env from .env.example with new random secrets
│   └── local_db.py           # Starts/stops the private PostgreSQL cluster (.pgdata, port 5433)
├── backend/
│   ├── requirements.txt      # Python dependencies (exact versions)
│   ├── alembic.ini           # Migration configuration
│   ├── alembic/versions/     # Database schema migrations
│   ├── app/
│   │   ├── main.py           # FastAPI application: API routes + serves the built interface
│   │   ├── config.py         # Settings read from .env
│   │   ├── models.py         # Database tables (SQLAlchemy)
│   │   ├── auth.py, security.py, mailer.py
│   │   ├── analytics.py      # Financial calculations and forecasts
│   │   ├── services/         # Business logic: orders, stock, operations, data
│   │   ├── integrations/     # shopify/, delivery/, ai/ connectors
│   │   └── demo/             # Fictional data set used by the tests
│   └── tests/                # pytest test suite
├── frontend/
│   ├── package.json          # Node dependencies and scripts
│   ├── vite.config.ts        # Dev server on :5173, proxies /api to :8000
│   ├── public/               # Logo, favicon
│   ├── src/
│   │   ├── pages/            # Dashboard, Orders, Stock, Finance, Accounting, Forecast, ...
│   │   ├── components/       # UI components, charts, order drawer
│   │   ├── domain/           # Business rules and calculations in TypeScript
│   │   └── lib/              # API client, formatting, translations
│   └── tools/                # Demo data generator, TS/Python parity check
└── docs/
    ├── API_CREDENTIALS.md    # Where and how to enter Shopify, Google, SMTP, AI and courier keys
    └── TECHNICAL.md          # Architecture, database, algorithms, security, tests
```

Folders created on your PC and **never committed**: `.env`, `.pgdata/` (database files), `.pglog`, `backend/.venv/`, `frontend/node_modules/`, `frontend/dist/`.

---

## Prerequisites

The instructions are written for **Windows 10/11** with **PowerShell**. Install these programs first (default options are fine):

| Software | Version | Download | Check it is installed |
|---|---|---|---|
| Git | any recent | <https://git-scm.com/download/win> | `git --version` |
| Python | **3.10 or newer** | <https://www.python.org/downloads/> — tick **"Add python.exe to PATH"** in the installer | `python --version` |
| Node.js | **20 or newer** (LTS) | <https://nodejs.org> | `node --version` and `npm --version` |
| PostgreSQL | **12 or newer** | <https://www.postgresql.org/download/windows/> | see below |

**About PostgreSQL:** SCAR FLOW only needs the PostgreSQL *programs* (`initdb`, `pg_ctl`, `createdb`). It creates and runs **its own private database** inside the project folder on port **5433**, so it does not touch any other PostgreSQL you may already have (which usually uses port 5432). You do not need to create a database, a user or a password by hand.

The start script finds PostgreSQL automatically in `C:\Program Files\PostgreSQL\<version>\bin` (or `C:\Program Files\PostgreSQL\bin`), or anywhere on your `PATH`. If you installed it elsewhere, see [Troubleshooting](#troubleshooting).

Open a **new** PowerShell window after installing these programs so they are found.

---

## Installation (step by step)

### 1. Clone the repository

```powershell
cd $HOME\Documents
git clone https://github.com/souanibasma/scar-flow.git
cd scar-flow
```

If the repository is private, Git opens a GitHub sign-in window the first time: sign in with the account that has access.

### 2. Install, configure and start everything with one command

```powershell
powershell -ExecutionPolicy Bypass -File start.ps1
```

The first run takes a few minutes. It performs these steps, in order, and shows each one:

1. `Creating the Python environment` — creates `backend\.venv`
2. `Checking Python packages` — `pip install -r backend\requirements.txt`
3. `Checking .env` — creates `.env` from `.env.example` with a new random database password and a new `APP_SECRET_KEY` (never overwrites an existing `.env`)
4. `Starting the database` — creates the private PostgreSQL cluster in `.pgdata` on port 5433 (first time) and starts it
5. `Updating the database structure` — `alembic upgrade head` (creates all tables)
6. `Installing interface packages` — `npm ci` in `frontend` (first time only)
7. `Building the interface` — `npm run build` (only when the frontend changed)
8. Starts the server on <http://localhost:8000>

When you see:

```text
  Open  http://localhost:8000
  Press Ctrl+C to stop the server. Data stays in the database.
```

the application is running. **Keep this window open** while you use SCAR FLOW.

### 3. Open the application

Open <http://localhost:8000> in your browser (Chrome, Edge or Firefox).

### Manual installation (what `start.ps1` does, if you prefer to run each command yourself)

From the `scar-flow` folder:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\python -m pip install -r backend\requirements.txt
backend\.venv\Scripts\python scripts\init_env.py
backend\.venv\Scripts\python scripts\local_db.py start
cd backend
.venv\Scripts\python -m alembic upgrade head
cd ..\frontend
npm ci
npm run build
cd ..\backend
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## Configuration (`.env`)

All configuration lives in **one file: `scar-flow\.env`**. It is created automatically from [`.env.example`](.env.example) the first time you run `start.ps1`, and it is **git-ignored**: never commit it, never send it, never paste it in a chat.

**After editing `.env`, run `start.ps1` again** — it restarts the server with the new values.

| Variable | Required | What it is |
|---|---|---|
| `POSTGRES_PASSWORD` | yes (automatic) | Password of the local database user `scarflow`. Generated for you. |
| `DATABASE_URL` | yes (automatic) | `postgresql+psycopg://scarflow:<POSTGRES_PASSWORD>@localhost:5433/scarflow`. Generated for you. |
| `APP_SECRET_KEY` | yes (automatic) | At least 32 characters. Encrypts the courier API keys stored in the database. Generated for you. **Do not change it** after entering courier keys, or they become unreadable. |
| `COOKIE_SECURE` | no | `false` for `http://localhost`. Set `true` only when served over HTTPS. |
| `TIMEZONE` | no | Default `Africa/Tunis`. |
| `APP_URL` | no | Address where SCAR FLOW is opened. Default `http://localhost:8000`. Used for Google/Shopify redirects and reset emails. |
| `SHOPIFY_ENABLED` | no | `true` to synchronise with Shopify. Requires the next two values. |
| `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET` | if Shopify | From the Shopify Dev Dashboard app (see [docs/API_CREDENTIALS.md §1](docs/API_CREDENTIALS.md)). |
| `SHOPIFY_STORE_DOMAIN` | if Shopify | The `xxx.myshopify.com` API host of the store (already filled in for SCAR). |
| `SHOPIFY_API_VERSION` | if Shopify | Default `2026-10`. |
| `SHOPIFY_PUBLIC_URL` | no | Public website of the store. |
| `SHOPIFY_ACCESS_TOKEN` | no | Only for a legacy custom app created before 2026 (`shpat_…`). Leave empty otherwise. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | no | "Sign in with Google". Both or none. See [§3](docs/API_CREDENTIALS.md). |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS` | no | Email for "Forgot password". Without SMTP, the reset link is printed in the server window. |
| `AI_ENABLED`, `AI_PROVIDER`, `AI_API_KEY`, `AI_MODEL`, `AI_EFFORT` | no | Claude assistant. Without a key, the built-in assistant is used. |
| `DELIVERY_ALLOWED_PRIVATE_HOSTS` | no | Only for a courier API on a private network. Leave empty. |
| `AUTO_SYNC_MINUTES` | no | Automatic sync interval of enabled integrations (default `10`, `0` = manual only). |

**The application runs without any external key.** Shopify, Google, SMTP and AI are all optional. Delivery company API keys are not put in `.env`: they are entered in the application under **Settings → Delivery companies**.

Detailed instructions for every key: **[docs/API_CREDENTIALS.md](docs/API_CREDENTIALS.md)**.

---

## Database

- Engine: **PostgreSQL**, database `scarflow`, user `scarflow`, on **localhost:5433**.
- Location: the `.pgdata` folder inside the project (created on first start, git-ignored). Server log: `.pglog`.
- Created and started automatically by `start.ps1` (via `scripts\local_db.py`). The tables are created/updated by Alembic migrations (`alembic upgrade head`).
- A new installation starts with an **empty database**. Data comes from your own entries and, once configured, from Shopify. To move existing data from another PC, see [Backup](#backup-and-moving-your-data-to-another-pc).

Useful commands (from the `scar-flow` folder):

```powershell
backend\.venv\Scripts\python scripts\local_db.py status   # running / stopped
backend\.venv\Scripts\python scripts\local_db.py start
backend\.venv\Scripts\python scripts\local_db.py stop
```

The database keeps running after you close the server window (Ctrl+C). Stop it with the `stop` command above, or it stops when Windows shuts down. `start.ps1` starts it again.

---

## Running the application

Every time you want to use SCAR FLOW:

```powershell
cd $HOME\Documents\scar-flow
powershell -ExecutionPolicy Bypass -File start.ps1
```

Then open **<http://localhost:8000>**. Stop the server with **Ctrl+C** in the PowerShell window.

In normal use there is **one server**: the backend (FastAPI on port 8000) also serves the built frontend. There is nothing else to start. (A separate frontend dev server exists for development only, see below.)

---

## First account (owner)

There is **no default account or default password**.

1. Open <http://localhost:8000/signup>.
2. Create the **owner** account (name, email, password). The first account of a new database becomes the owner automatically and is signed in at once.
3. People who sign up afterwards wait for the owner's approval: **Settings → Team**.

Sign in later at <http://localhost:8000/login>. "Forgot password?" is on the sign-in page; if SMTP is not configured, the reset link appears in the PowerShell window where the server runs.

---

## Development mode and tests

### Frontend with live reload

Keep the backend running (`start.ps1` in a first window), then in a second PowerShell window:

```powershell
cd frontend
npm run dev
```

Open <http://localhost:5173>. API calls (`/api`) are forwarded to the backend on port 8000.

### Tests

The database must be running (`start.ps1` or `local_db.py start`). The tests use a separate database, `scarflow_test`, created automatically: **your real data is never touched**.

```powershell
cd backend
.venv\Scripts\python -m pytest
```

Expected result: `141 passed` (takes about 5 minutes). The TypeScript/Python parity test needs `frontend\node_modules` (installed by `start.ps1`).

### Lint and build the frontend

```powershell
cd frontend
npm run lint
npm run build
```

### New database migration (after changing `backend\app\models.py`)

```powershell
cd backend
.venv\Scripts\python -m alembic revision --autogenerate -m "describe the change"
.venv\Scripts\python -m alembic upgrade head
```

---

## Docker (optional)

A `Dockerfile` and `docker-compose.yml` are included as an alternative to installing Python, Node and PostgreSQL. **This method has not been verified yet** (Docker Desktop was not working on the development PC); the `start.ps1` method above is the tested one. With [Docker Desktop](https://www.docker.com/products/docker-desktop/) running:

```powershell
cd scar-flow
python scripts\init_env.py
docker compose up -d --build
```

Open <http://localhost:8000>. Stop with `docker compose down`. Docker uses its own database (a Docker volume), separate from the `.pgdata` database of `start.ps1`.

---

## Backup and moving your data to another PC

`pg_dump` and `pg_restore` come with PostgreSQL. Run these commands in PowerShell from the `scar-flow` folder. The password asked is `POSTGRES_PASSWORD` from `.env`.

First, find the PostgreSQL programs folder (it works whatever the installed version):

```powershell
$pg = Split-Path (Get-ChildItem "C:\Program Files\PostgreSQL" -Recurse -Filter pg_dump.exe | Select-Object -First 1).FullName
```

**Back up** (on the old PC, database running):

```powershell
& "$pg\pg_dump.exe" -h localhost -p 5433 -U scarflow -Fc -f scarflow_backup.dump scarflow
```

**Restore** (on the new PC, after running `start.ps1` once, server stopped with Ctrl+C but database still running):

```powershell
& "$pg\pg_restore.exe" -h localhost -p 5433 -U scarflow -d scarflow --clean --if-exists --no-owner scarflow_backup.dump
```

Also copy the old `APP_SECRET_KEY` value into the new `.env` (keep the new PC's `POSTGRES_PASSWORD` and `DATABASE_URL`). Without the same `APP_SECRET_KEY`, courier API keys saved in Settings cannot be read and must be entered again. Keep backup files out of the repository.

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `python` / `npm` / `git` is not recognized | Install the program (see [Prerequisites](#prerequisites)), tick "Add to PATH" for Python, then open a **new** PowerShell window. |
| `running scripts is disabled on this system` | Use exactly `powershell -ExecutionPolicy Bypass -File start.ps1` (do not run `.\start.ps1` directly). |
| `PostgreSQL programs not found` | Install PostgreSQL. If it is installed in a non-standard folder, point to its `bin` folder, e.g. `$env:PG_BIN = "D:\PostgreSQL\16\bin"`, then run `start.ps1` in the same window. |
| `Failed: Starting the database` | Port 5433 may be used by another program: `Get-NetTCPConnection -LocalPort 5433`. Read `.pglog` in the project folder for the exact PostgreSQL error. |
| `Port 8000 is used by another program` | Close the program using it (`Get-NetTCPConnection -LocalPort 8000` shows its process ID), then run `start.ps1` again. |
| `APP_SECRET_KEY is missing or shorter than 32 characters` | `.env` was created by hand. Delete `.env` (if it contains nothing you need) and run `start.ps1` again, or run `backend\.venv\Scripts\python scripts\init_env.py`. |
| `password authentication failed for user "scarflow"` | `.env` does not match the `.pgdata` database (for example a `.env` copied from another PC). Restore the original `.env`, or — **this deletes all local data** — stop the database, delete the `.pgdata` folder and the `.env` file, then run `start.ps1`. |
| `Failed: Installing interface packages` | Check your internet connection, then `cd frontend; npm ci`. If it still fails, delete `frontend\node_modules` and try again. |
| `Failed: Checking Python packages` | Check the Python version (`python --version`, 3.10+ needed) and the internet connection. Delete `backend\.venv` and run `start.ps1` again. |
| Page shows old interface after an update | `start.ps1` rebuilds when sources changed; force it with `cd frontend; npm run build`. Then refresh the browser with Ctrl+F5. |
| Shopify: `shop_not_permitted` | The Shopify app is not installed on the store, or is in another Shopify organization. See [docs/API_CREDENTIALS.md §1](docs/API_CREDENTIALS.md). |
| Google sign-in button is disabled | `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` are not set. Optional; see [§3](docs/API_CREDENTIALS.md). |
| Reset email never arrives | SMTP is not configured: the link is printed in the server window. |
| Tests fail with a connection error | Start the database first: `backend\.venv\Scripts\python scripts\local_db.py start`. |

---

## More documentation

- **[docs/API_CREDENTIALS.md](docs/API_CREDENTIALS.md)** — where to put the Shopify, Google, SMTP, AI and delivery company credentials.
- **[docs/TECHNICAL.md](docs/TECHNICAL.md)** — business context, architecture, database schema, stock reservation algorithm, financial calculations, forecasting, security, tests and limitations.

### Project status

| Part | State |
|---|---|
| Orders, stock, payments, accounting, forecasts | Implemented, PostgreSQL, 141 tests |
| Accounts: email, Google, reset, team approval | Implemented and tested. Google needs its keys |
| Shopify catalog, orders and quantities | Implemented; needs the store to approve the Shopify app |
| Delivery company APIs | Implemented, tested against simulated answers; needs each company's credentials |
| Claude assistant | Implemented, tested against simulated answers; needs an API key. Built-in assistant otherwise |
