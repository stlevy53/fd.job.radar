# FD App Radar

A local, scheduled Python tool that answers: **"Which Washington fire
departments are accepting applications or opening new roles right now, and when
do they close?"**

It scrapes WA fire-department hiring info from aggregator platforms
(Public Safety Testing, National Testing Network, NEOGOV/GovernmentJobs) plus
individual department sites, normalizes and dedupes it into a SQLite database,
surfaces it on a filterable web dashboard, and sends email/Slack alerts when
new openings appear or deadlines change.

## How the pieces fit

```
sources → scrapers → normalize + dedupe → SQLite → dashboard
                                     ↘ diff vs prior scan → alerts
```

| Module | Responsibility | Status |
| --- | --- | --- |
| `radar/models.py` | `Opening` ORM model, `NormalizedOpening` shape, `compute_uid` | ✅ foundation |
| `radar/db.py` | Engine/session, `init_db()`, `upsert_opening()` (idempotent) | ✅ foundation |
| `radar/scrapers/base.py` | `BaseScraper`: robots, rate limit, cache, retries, registry | ✅ foundation |
| `radar/scrapers/*.py` | PST / NTN / NEOGOV / per-department scrapers | ⏳ later |
| `radar/normalize.py` | Department-name canonicalization + cross-source dedupe | ⏳ later |
| `radar/pipeline.py` | Orchestrate scrape → normalize → dedupe → upsert → diff → alert | ✅ app layer |
| `radar/alerts.py` | Email (SMTP) + Slack webhook senders | ✅ app layer |
| `radar/web/` | Flask dashboard (filterable/sortable table) | ✅ app layer |
| `radar/config.py` | Shared settings.yaml / .env loader | ✅ app layer |
| `scripts/run_scan.py`, `scripts/serve.py` | CLI entry points | ✅ app layer |
| `config/departments.yaml` | Seed WA departments + career URLs | ✅ starter seed |
| `config/settings.example.yaml`, `.env.example` | Alert + schedule config | ✅ templates |

## Requirements

- Python 3.11+
- See `requirements.txt` (Playwright is intentionally not included yet.)

## Setup

Windows / PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS / Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Then copy the config templates and edit as needed (both optional):

```powershell
Copy-Item config\settings.example.yaml config\settings.yaml
Copy-Item .env.example .env
```

Initialize the database (creates `data/radar.db`):

```powershell
python -c "import radar.db; radar.db.init_db()"
```

## Configuration

- **Database path** — set `RADAR_DB_PATH` (env) or `database.path` in
  `settings.yaml`. Defaults to `data/radar.db`.
- **Alerts** — SMTP email and/or Slack webhook, both disabled until configured.
  See `.env.example` and `config/settings.example.yaml`.
- **Departments** — extend `config/departments.yaml` to track more agencies.

## Usage

All commands assume the venv is active (or invoke `.\.venv\Scripts\python.exe`
directly) and are run from the repo root.

### Run a scan

Scrape every source, normalize/dedupe, upsert into SQLite, diff against the
prior state, and fire alerts (if configured):

```powershell
python scripts\run_scan.py
```

Flags:

| Flag | Effect |
| --- | --- |
| `--force-refresh` | Bypass the scrapers' HTTP cache and refetch every source. |
| `--sources a,b` | Only run the named scrapers (comma-separated). Default: all. |
| `--mark-closed` / `--no-mark-closed` | Mark openings not seen this run as `closed` (default: on). |
| `--no-alerts` | Skip email/Slack dispatch for this run. |
| `--quiet` | Print only the final summary (suppresses INFO logging). |

The command prints a summary (per-source counts, plus NEW / CHANGED / CLOSED
lists) and exits `0` on success. Individual scraper failures are reported in
the summary but never abort the scan.

### Serve the dashboard

```powershell
python scripts\serve.py                       # http://127.0.0.1:5000
python scripts\serve.py --host 0.0.0.0 --port 8080
```

The dashboard is a single filterable/sortable table of current openings with a
**NEW** badge (first seen in the last 7 days) and a **Closing soon** highlight
(nearest deadline within 14 days). Filtering/sorting is client-side and works
offline (no CDN). A JSON view of the same data is at `/api/openings`.

Add `--with-scheduler` to also run scans in-process on the cadence configured
under `schedule:` in `settings.yaml` (uses APScheduler):

```powershell
python scripts\serve.py --with-scheduler
```

### Configure alerts

Alerts are **off until configured**. Copy the templates and fill in either
`.env` (preferred for secrets) or `config/settings.yaml`:

```powershell
Copy-Item .env.example .env
Copy-Item config\settings.example.yaml config\settings.yaml
```

- **Email (SMTP):** set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_TLS`,
  `SMTP_USERNAME`, `SMTP_PASSWORD`, `ALERT_FROM`, and `ALERT_TO`
  (comma-separated) in `.env`, or the equivalent `alerts.email.*` keys in
  `settings.yaml`. Email is enabled automatically once `SMTP_HOST` is set (or
  `alerts.email.enabled: true`).
- **Slack:** set `SLACK_WEBHOOK_URL` in `.env` (or `alerts.slack.webhook_url`).
- **Triggers:** `alerts.triggers.{on_new_opening,on_status_open,on_deadline_change}`
  control which events are reported. Env vars override YAML.

Alerts only fire when a scan produced something new or changed, and alert
delivery never aborts a scan (failures are logged).

### Schedule scans (Windows Task Scheduler)

For unattended periodic scanning on Windows, drive `run_scan.py` with Task
Scheduler using the venv's Python. From an **elevated** PowerShell, create a
daily 6:00 AM task (adjust the repo path):

```powershell
schtasks /Create /TN "FD App Radar Scan" /SC DAILY /ST 06:00 ^
  /TR "\"C:\Users\stephen.levy\GHRepos\FD App Radar\.venv\Scripts\python.exe\" \"C:\Users\stephen.levy\GHRepos\FD App Radar\scripts\run_scan.py\" --quiet" ^
  /RL LIMITED /F
```

(In PowerShell the line-continuation character is a backtick `` ` `` rather
than `^`; the `^` form shown is for `cmd.exe`. Either way, keep the whole
command on one logical line.)

Or via the Task Scheduler GUI:

1. **Create Task…** → *General*: name it, "Run whether user is logged on or not".
2. **Triggers** → *New* → Daily at your preferred time.
3. **Actions** → *New* → *Start a program*:
   - **Program/script:** `C:\Users\stephen.levy\GHRepos\FD App Radar\.venv\Scripts\python.exe`
   - **Add arguments:** `scripts\run_scan.py --quiet`
   - **Start in:** `C:\Users\stephen.levy\GHRepos\FD App Radar`
4. **Settings** → allow the task to run on demand and to restart on failure.

Verify it manually with `schtasks /Run /TN "FD App Radar Scan"` and inspect
`data\radar.db` (or the dashboard) afterward. Alternatively, keep
`scripts\serve.py --with-scheduler` running for in-process scheduling instead
of Task Scheduler.

## Hosting on GitHub Pages

The public, self-updating dashboard lives at:

**https://stlevy53.github.io/fd.job.radar/**

(GitHub project sites are served at `https://<user>.github.io/<repo>/`; the dots
in the repo name are just part of the path and work fine.)

### How it works

GitHub Pages serves **static files only** — it can't run the Flask app
(`radar/web/app.py`) or query SQLite live. So a scheduled GitHub Actions
workflow (`.github/workflows/pages.yml`) does the work on a runner and publishes
a baked, static copy:

```
checkout → setup-python 3.11 → pip install -r requirements.txt
  → python scripts/run_scan.py --no-alerts   (scrape live sources → SQLite)
  → python scripts/build_static.py            (bake DB → site/)
  → configure-pages → upload-pages-artifact (site/) → deploy-pages
```

`scripts/build_static.py` renders the **real Flask template** through the test
client, so the static `site/index.html` is identical to the live dashboard
(same 6-column table, NEW / closing-soon badges, filter dropdowns, and the
"Generated … UTC" timestamp). It also emits `site/openings.json` (the exact
`/api/openings` serialization) and copies `style.css` / `app.js`. The only
change is rewriting Flask's absolute URLs (`/static/…`, `/api/openings`) to
page-relative paths (`./style.css`, `./openings.json`) so everything resolves
under the `/fd.job.radar/` subpath. All filtering/sorting stays client-side and
works with no server.

Build it locally the same way CI does:

```powershell
python scripts\build_static.py    # writes site\index.html, openings.json, style.css, app.js
```

### Schedule & manual runs

- **Schedule:** daily at **13:00 UTC** (~06:00 America/Los_Angeles during PDT).
- **On push:** any push to `main` rebuilds and redeploys.
- **Manual:** trigger from the repo's **Actions** tab (*Run workflow*), or:

```powershell
gh workflow run pages.yml
```

### Enabling Pages

The first workflow run calls `actions/configure-pages` with `enablement: true`,
which switches the Pages **source to "GitHub Actions"** automatically. If your
org restricts that, enable it manually once under **Settings → Pages → Build and
deployment → Source: GitHub Actions**.

### Alerts in CI

The CI scan runs with `--no-alerts`, so **email/Slack alerts are not sent from
GitHub Actions** — they remain a local concern (see *Configure alerts* above).
To enable them in CI later, add SMTP/Slack values as **repository secrets** and
drop the `--no-alerts` flag (wiring the secrets into the workflow's `env`).

## Development

Run the tests:

```powershell
pytest
```

## Data model

Each opening is stored as an `Opening` row. Scrapers emit the normalized shape
below (see `radar/models.py` for the authoritative definition); the DB layer
computes `uid` and manages `first_seen` / `last_seen` / `last_changed`.

- **Identity**: `uid` (SHA-256 of source + department + title + url)
- **Location**: `department_name`, `city`, `county`, `state`
- **Role**: `position_title`, `role_type` (`entry`/`lateral`/`reserve`/`other`), `vacancies`
- **Status**: `status` (`open`/`continuous`/`upcoming`/`closed`), `source`, `source_url`
- **Dates**: `date_posted`, `application_deadline`, `testing_deadline`
- **Tracking**: `first_seen`, `last_seen`, `last_changed`, `raw_json`
