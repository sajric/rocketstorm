# RocketStorm · Phase 5

RocketStorm connects a launch and weather dashboard with a browser-based spaceflight game. Analytics, administration, profiles and the simulator support English, Bosnian, Catalan, Spanish and Italian.

## Local setup

Use Docker Desktop with Linux containers and Docker Compose v2. In PowerShell from the repository root, run one command.

```powershell
.\start.ps1
```

This creates a private .env with generated credentials on first use. On upgrade, the script appends a random REPLICATION_PASSWORD if missing. For an existing installation keep .env and the database volume together. Never publish secrets. Set UI_ORIGINS for alternate UI origins. DB_POOL defaults to true. Use the same PostgreSQL credentials as the existing database.

Open [RocketStorm](http://localhost:8081) or [interactive API docs](http://localhost:8000/docs). The web client expects localhost on port 8000. The primary listens on localhost port 5432. The replica has no published port. Run `docker compose down` to stop services while retaining the named database volume.

This setup is intended for local development. Keep the published ports private and create the first administrator before sharing access.

## What to try

**Analytics** opens with a short globe rotation. Select a country or launch site, review weather coverage, wind risk and orbit counts, or search the table by location. The dashboard can page through up to 10,000 rows and shows the first 50 matching rows in the table. Failure and cancellation panels use separate groups. Cause labels are estimates from reported text and categories. A missing cancellation sample has no percentage.

**Reading the monthly chart** — Blue bars use the left axis and count scheduled entries, including future missions. The right axis shows average wind at 10 m in km/h for the scheduled UTC hours. Select a month to see the number of available values divided by scheduled entries. A hollow dot means partial coverage. A gap means there is no value to plot. The date and site form filters the chart. Globe selections narrow the cards and launch table. Neither a high average nor a single forecast establishes the cause of a cancellation.

**Launch Lab** has six sites, four rockets and three delivery challenges. Select a destination and use the info buttons to understand the mass, capacity and fuel objectives. Test manual wind and storm settings or enable current Open-Meteo conditions. A simulated launch requires adequate capacity and fuel, wind at or below 30 km/h and no thunderstorm. Missing live data blocks live mode. A completed delivery earns one star per destination when all objectives match. Stars reset on reload. The simulator never writes flights to PostgreSQL.

The flight model, fuel limits and weather thresholds are educational game rules. Planet diameters use JPL mean radii. Flight paths, travel times and distances are illustrative. Globe.gl and Three.js load from jsDelivr. Launch Lab has a 2D fallback.

## Architecture and data

- **web** serves HTML, CSS and JavaScript with Nginx. Rebuild with `docker compose up -d --build --no-deps web` after frontend changes.
- **api** runs FastAPI and reads PostgreSQL. It handles JWT authentication and can launch the mounted worker script for a manual import.
- **worker** fetches upcoming launches and up to 365 days of history by default. It matches hourly weather to launch sites and UTC times. Workers share a Launch Library request ledger in PostgreSQL. Avoid overlapping manual and scheduled runs.
- **db** is the PostgreSQL 16 primary for writes, authentication, ETL, monitoring and usage logs. The initial schema is in [db/init.sql](db/init.sql). Launches use unique external IDs and weather uses a unique launch and hour pair. The other tables store users and ETL runs.

- **replica** is a PostgreSQL 16 hot standby. On startup it copies the primary with pg_basebackup and then replays write-ahead log (WAL) records asynchronously. The rocket_stream login is restricted to physical replication. The standby uses temporary memory-backed storage and makes a fresh copy on every restart. Allow memory for the database and WAL. Only the primary's named volume persists.

### Verifying replication

Run `Invoke-RestMethod http://localhost:8000/health | Select-Object -ExpandProperty replica` in PowerShell. A connected standby reports streaming and replay lag in bytes. Zero means it had caught up when sampled. A write can briefly precede its appearance in Analytics. Profile and session checks always use the primary.

Run `.\tests\replica.ps1` for the isolated demo. It loads two fixture launches, verifies read-only recovery, stops the replica, inserts a third launch on the primary and checks both dashboard routes. It restarts the standby and checks all three records. The test uses private temporary storage.

When the standby is unavailable at connection checkout, Analytics reads from the primary. Health reports degraded until streaming resumes. An in-flight query interrupted during a disconnect may require a refresh. Both nodes share one Docker host. There is no automatic promotion, independent backup or protection against host failure.

A new dashboard can be empty until the first import commits. Source availability and rate limits affect import duration. Individual weather samples may be missing. If a cycle fails, check the last successful sync and the ETL log. Use `docker compose logs --tail 50 worker api` to investigate.

### Admin workflow

Create the first admin on an empty installation with `docker compose exec api python accounts.py`. Sign in from Analytics. Users can register themselves and save a preferred launch site. Choose a long unique password. Additional admin registrations require an existing admin session. Log in to view ETL logs or trigger a cycle. HTTP 202 indicates that the process started. Reload the logs to confirm success and row counts. Reloading the page clears the browser's in-memory token.

### API routes

| Method | Path |
| --- | --- |
| GET | `/health` |
| GET | `/api/v1/launches`, `/api/v1/launches/{launch_id}` |
| GET | `/api/v1/analytics/` followed by `weather-summary`, `wind-risk`, `by-location`, `reasons-breakdown`, `orbits-breakdown` or `trends` |
| POST | `/api/v1/auth/register`, `/api/v1/auth/login` |
| GET | `/api/v1/auth/me`, `/api/v1/admin/etl/runs` |
| POST | `/api/v1/admin/etl/run` |

Additional routes include authentication refresh and logout, user management, trend summaries, usage statistics and per-source ETL run, results and history. Guests can open Analytics immediately. Read-only GET routes under `/api/v1/public/` serve `launches` with selected fields and `analytics/{weather-summary,wind-risk,by-location,orbits-breakdown,trends}`. The original routes still require a session. Sign in to save a preferred site. Administration requires an admin account. See the examples below and [full API examples](http://localhost:8000/docs).

## Tests

Run `.\tests\check.ps1` from PowerShell with Docker running. It creates a separate Compose project with temporary PostgreSQL storage, local upstream fixtures and no published ports. It checks startup before import, imports both launch feeds, exercises authentication, verifies admin permissions and repeats the ETL cycle to check for duplicates. The script removes test containers on exit.

For browser regression tests, start the normal app, install Node.js and Microsoft Edge, then run the following in PowerShell.

```powershell
npm.cmd install --prefix "$env:TEMP\rocketstorm-browser-check" playwright-core@1.66.1 --ignore-scripts
$env:NODE_PATH = "$env:TEMP\rocketstorm-browser-check\node_modules"
node --test tests/browser.cjs
```

Run `.\loadtest\compare.ps1` to reproduce the Phase 3 load comparison below. The older LOAD_TEST.md describes a historical pre-authentication run.

## Sources

[Launch Library 2](https://ll.thespacedevs.com/docs), [Open-Meteo](https://open-meteo.com/), [JPL planetary data](https://ssd.jpl.nasa.gov/planets/phys_par.html), [JPL satellite data](https://ssd.jpl.nasa.gov/sats/phys_par/), [Natural Earth boundaries](https://www.naturalearthdata.com/) and NASA Blue Marble imagery distributed with [three-globe](https://github.com/vasturiano/three-globe).

## Phase 3 verification · 21 December 2026

## Start and demo

Run `.\start.ps1` from the repository root in PowerShell with Docker Desktop running. The script generates two local random secrets if .env does not exist. Keep existing credentials for an existing volume. Use `docker compose exec api python accounts.py` once for a first administrator in an empty installation. The local terminal prompts for credentials. Do not use the test accounts in a real deployment.

1. Open http://localhost:8081 and create a normal account. Edit the preferred location to personalise the initial dashboard. Use an exact site name from the suggestions and apply a UTC date range. The chart follows these filters. The globe also narrows the cards and table.
2. Log out and sign in as an administrator. Inspect Users, Data imports, Usage and Source data. Start launches, refresh history until it finishes, then run weather. A 202 only means queued. The background service also processes both sources automatically.
3. For a safe outage demo, run `.\tests\check.ps1` in another terminal. It uses a fresh database and local HTTP source. The last phase injects a 503, verifies that the last saved rows are unchanged and prints the degraded health response. Never interrupt the live database.
4. To illustrate the simulation, open Launch Lab, choose Mars, inspect the mass hint, then vary wind and storm settings. This does not create analytics rows.

## Endpoints

Use [Swagger](http://localhost:8000/docs) for the full interactive reference. All paths below use /api/v1 except /health. Send an Authorization header with the Bearer access token for protected calls. Login and refresh return an access JWT with expires_in in seconds and a seven-day opaque refresh credential. Exchanging a refresh token invalidates its old session. Logout consumes the refresh token. Password resets, role changes and deactivation revoke sessions. Reloading a tab discards its in-memory credentials.

```powershell
$api = 'http://localhost:8000/api/v1'
$cred = Get-Credential
$body = @{ username = $cred.UserName; password = $cred.GetNetworkCredential().Password } | ConvertTo-Json
$session = Invoke-RestMethod "$api/auth/login" -Method Post -ContentType application/json -Body $body
$headers = @{ Authorization = "Bearer $($session.access_token)" }
Invoke-RestMethod "$api/analytics/trends?start=2026-01-01&end=2026-12-31" -Headers $headers
Invoke-RestMethod "$api/launches?limit=10&offset=0" -Headers $headers
Invoke-RestMethod 'http://localhost:8000/health'
Invoke-RestMethod "$api/auth/logout" -Method Post -ContentType application/json -Body (@{refresh_token=$session.refresh_token} | ConvertTo-Json)
```

## Validation

- `.\tests\check.ps1` runs the API, database, worker and Nginx with fixture feeds. It removes its private Compose project afterwards.
- `node --test tests/browser.cjs` uses Edge and playwright-core. Use the install command above.
- `.\loadtest\compare.ps1` creates a disposable network and fixture database. It runs Locust 2.32.5 against five local read endpoints for 60 s per configuration, adding five users per second. It authenticates once outside the measured requests. All simulated users share a test account.

| Connection strategy | Users | Requests | RPS | Median ms | p95 ms | p99 ms | Failures |
|---|---:|---:|---:|---:|---:|---:|---:|
| Open per operation | 10 | 518 | 8.74 | 140 | 270 | 320 | 0 |
| Open per operation | 50 | 1587 | 26.68 | 730 | 1400 | 1700 | 0 |
| Pool, 2–12 connections | 10 | 576 | 9.76 | 21 | 55 | 94 | 0 |
| Pool, 2–12 connections | 50 | 2411 | 40.69 | 41 | 240 | 3800 | 0 |

These measurements predate the standby and use the single-database benchmark configuration. Median and p95 use Locust's approximate percentile table.  Each run used the same 430 synthetic launches, 344 matching weather rows and random 0.5–1.5 s client waits. The API checks sessions, queries data and writes a usage event. Creating a database connection at each step was a plausible bottleneck. Reusing connections improved p95 by 82.9% at 50 users. The p99 regression warrants repeated tests and pool wait instrumentation. Local parallel Docker activity and random request mixes limit causal conclusions.

A separate Phase 4 repeat of the 50-user pooled configuration without concurrent builds completed 2,729 requests in 60 seconds at 45.88 requests/s with no failures. Median, p95 and p99 were 9, 44 and 92 ms. This variability leaves the original tail regression unexplained.

## Operational limits

Usage aggregates cover the top 100 routes and accounts over 24 hours. Import quotas use a shared database ledger for Launch Library. Open-Meteo uses bounded batches and pacing. Manual cycles and browser requests also consume provider quota. Avoid repeated triggers. In-flight manual jobs are subprocesses and can be interrupted by a container restart. Account, chart and admin controls support English, Bosnian, Catalan, Spanish and Italian. Source records, diagnostic messages and introductory mission questions can retain their original language. External data storage and release permissions must be checked before public redistribution.
