# Windows Development Setup

The Django/Vite development launcher works directly in Windows PowerShell and on Linux. WSL 2 remains an option for the Docker workflow below.

## Native Windows development

Install Python, Node.js (22.12+ recommended), Git and pnpm. From the repository root in PowerShell, install dependencies once:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install uv
.\.venv\Scripts\python.exe -m uv sync
pnpm.cmd install --frozen-lockfile
Copy-Item backend\.env.example backend\.env
```

Only copy the example on first setup; preserve an existing `backend/.env`. Configure that file for your local database, with `DEBUG=True`. For a quick SQLite development database, set `DATABASE_URL=sqlite:///db.sqlite3`; PostgreSQL is also supported.

Start both services and apply migrations:

```powershell
node scripts/dev.mjs --migrate
```

For subsequent starts, use the same command as Linux:

```sh
node scripts/dev.mjs
```

Open `http://127.0.0.1:5173`. Django runs at `http://127.0.0.1:8080`, with admin at `/admin/`. Both services reload on source changes; **Ctrl+C once** stops both, including Django's reloader. The launcher detects `.venv` without activation or changing PowerShell execution policy. `pnpm.cmd dev` is an equivalent Windows alias (`pnpm dev` on Linux).

Use `--backend-port 8000 --frontend-port 5175` to change ports; the frontend proxy follows automatically. Set `DEV_PYTHON` to override the Python executable. Run `.\.venv\Scripts\python.exe backend\manage.py seed_platform` once if you need initial platform plans/modules, and `createsuperuser` to create an admin login. See [local setup](LOCAL_SETUP.md) for owner-account bootstrap and separate optional Redis/Celery services.

`npm run dev:all` and `npm run dev:all:reporting` are compatibility aliases for the same Django/Vite launcher. Reporting is served by Django; these aliases do not start Redis or Celery. Pass launcher options after `--`:

```powershell
npm run dev:all:reporting
# If port 8080 is occupied, select a free backend port:
npm run dev:all:reporting -- --backend-port 8081
```

The launcher stops existing listeners and their child processes on the selected frontend/backend ports before starting replacements. Other ports and database services remain running. Use `--no-replace` to fail on occupied ports instead, or select different ports for another project. It checks the database and pending migrations first; if source changes added a migration, restart with `node scripts/dev.mjs --migrate`. `pnpm.cmd start`, `.\start.cmd`, and the VS Code **SL-ERP: start** task use the same launcher.

Use the URL printed by the launcher, including `/home`. Without local certificates it is **http://localhost:5173**. If `.local/onlyoffice/data/certs/onlyoffice.crt` and `onlyoffice.key` exist, the launcher automatically uses **https://localhost:5173** and aligns the local Office public/callback origins in the backend process. The existing certificate, secrets and `backend/.env` are preserved. Explicit `VITE_LOCAL_HTTPS_CERT` and `VITE_LOCAL_HTTPS_KEY` override certificate discovery. Close the old port-5174 tab and sign in on the new address; browser sessions are scoped to their origin. A backend exit code alone does not identify why the process ended; check its preceding traceback or Windows termination event.

An HTTP 400 from `/api/records/onlyoffice/health/` with “Configure a valid HTTPS document server origin” means `RECORDS_ONLYOFFICE_URL` is missing or invalid in that Django process. Set it to the HTTPS origin of your document server in `backend/.env`, then restart Django to reload the environment. For the separate local HTTPS setup on ports 5174/8082/8443, follow [local ONLYOFFICE setup](EDRMS_ONLYOFFICE_LOCAL.md).

## WSL / Docker alternative

## 1. Install prerequisites

Open PowerShell as Administrator:

```powershell
wsl --install -d Ubuntu
```

Install Git for Windows and Docker Desktop. In Docker Desktop, enable the WSL 2
engine and Ubuntu integration, then restart the terminal.

## 2. Clone inside WSL

Open Ubuntu/WSL and keep the repository in the Linux filesystem for better
Docker and Node performance:

```bash
sudo apt update
sudo apt install -y git curl build-essential python3 python3-venv python3-pip
git clone https://github.com/wakhungumichael/ERP-SL.git ~/sl-erp
cd ~/sl-erp
```

## 3. Start both development servers

Follow [LOCAL_SETUP.md](LOCAL_SETUP.md) for initial dependency, environment,
and database setup inside WSL. Keep existing local `.env` files when resuming work.

From the repository root in the Ubuntu/WSL terminal, run:

```bash
./start.sh
```

This uses the WSL Python environment and starts Django
on port 8080 and Vite on port 5173. Open http://localhost:5173 and keep the
terminal open. Press **Ctrl+C** to stop the servers started by the launcher.

The launcher loads nvm if needed, checks database connectivity and migrations,
and replaces existing listeners on those two ports. Keep your local database
service running before starting. Add `--migrate` to apply pending local migrations.

The VS Code task **Tasks: Run Task > SL-ERP: start** runs the same command in
both Windows and WSL windows.

For Linux terminals and Python debugging, install the VS Code WSL extension and
use **WSL: Reopen Folder in WSL**, or open the repository from Ubuntu:

```bash
cd ~/sl-erp
code .
```

Inside WSL, start both servers with `./start.sh` or `pnpm start`.
Confirm that VS Code shows **WSL: Ubuntu** and uses `.venv/bin/python` as its
Python interpreter. The **Full stack dev** debug configuration starts Vite and
launches Django with breakpoints; stop existing servers before using it.

## 4. Start a Docker development instance (alternative)

```bash
cp .env.production.docker.example .env.production
```

Set local-only values in `.env.production`. Use a URL-safe database password
containing letters, numbers, `_`, or `-`, and set:

```env
DEBUG=True
ERP_FRONTEND_URL=http://localhost
ALLOWED_HOSTS=localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=http://localhost
CORS_ALLOWED_ORIGINS=http://localhost
SESSION_COOKIE_SECURE=False
CSRF_COOKIE_SECURE=False
HTTP_PORT=80
```

Build, start, and apply migrations:

```bash
bash scripts/deploy-docker.sh
```

Open `http://localhost`. The deployment script runs `migrate`, `seed_platform`,
and `bootstrap_saas_owner` after the containers become ready.

## 5. Run migrations manually

```bash
docker compose --env-file .env.production -f docker-compose.production.yml \
  exec backend sh -c "cd /app/backend && python manage.py migrate"
```

Check that model changes have committed migrations:

```bash
docker compose --env-file .env.production -f docker-compose.production.yml \
  exec backend sh -c "cd /app/backend && python manage.py makemigrations --check --dry-run"
```

## 6. Transfer an existing database

On the source Docker server:

```bash
bash scripts/backup-docker.sh
```

Copy the generated `.dump` and `.sha256` files from `backups/docker/` to the
new machine. Start the new stack once, then restore:

```bash
CONFIRM_RESTORE=YES bash scripts/restore-docker.sh backups/docker/sl_erp_DATE_TIME.dump
```

Database dumps and `.env.production` are ignored by Git and must never be
committed.
