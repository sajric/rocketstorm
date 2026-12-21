# RocketStorm · Phase 2

RocketStorm connects a launch and weather dashboard with a browser-based spaceflight game. The interface supports English, Bosnian, Catalan, Spanish and Italian.

## Local setup

Use Docker Desktop with Linux containers and Docker Compose v2. Run the following in PowerShell from the repository root.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

For a new installation, replace both placeholders in `.env` with different random secrets before starting PostgreSQL. Generate each value separately with `docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"`. The template builds DATABASE_URL from the database settings. Existing volumes retain their original credentials. Keep `.env` private.

```powershell
docker compose up -d --build --wait
docker compose ps
Invoke-RestMethod http://localhost:8000/health
```

Open [RocketStorm](http://localhost:8081) or [interactive API docs](http://localhost:8000/docs). The web client expects localhost on port 8000. PostgreSQL uses port 5432. Run `docker compose down` to stop services while retaining the named database volume.

This setup is intended for local development. Keep the published ports private and create the first administrator before sharing access.

## What to try

**Analytics** opens with a short globe rotation. Select a country or launch site, review weather coverage, wind risk and orbit counts, or search the table by location. The dashboard can page through up to 10,000 rows and shows the first 50 matching rows in the table. Failure and cancellation panels use separate groups. Cause labels are estimates from reported text and categories. A missing cancellation sample has no percentage.

**Launch Lab** has six sites, four rockets and three delivery challenges. Select a destination and use the info buttons to understand the mass, capacity and fuel objectives. Test manual wind and storm settings or enable current Open-Meteo conditions. A simulated launch requires adequate capacity and fuel, wind at or below 30 km/h and no thunderstorm. Missing live data blocks live mode. A completed delivery earns one star per destination when all objectives match. Stars reset on reload. The simulator never writes flights to PostgreSQL.

The flight model, fuel limits and weather thresholds are educational game rules. Planet diameters use JPL mean radii. Flight paths, travel times and distances are illustrative. Globe.gl and Three.js load from jsDelivr. Launch Lab has a 2D fallback.

## Architecture and data

- **web** serves HTML, CSS and JavaScript with Nginx. Rebuild with `docker compose up -d --build --no-deps web` after frontend changes.
- **api** runs FastAPI and reads PostgreSQL. It handles JWT authentication and can launch the mounted worker script for a manual import.
- **worker** fetches upcoming launches and up to 365 days of history by default. It matches hourly weather to launch sites and UTC times. Each process applies its own Launch Library request budget. Avoid overlapping manual and scheduled runs.
- **db** runs PostgreSQL 16. The initial schema is in [db/init.sql](db/init.sql). Launches use unique external IDs and weather uses a unique launch and hour pair. The other tables store users and ETL runs.

A new dashboard can be empty until the first import commits. Source availability and rate limits affect import duration. Individual weather samples may be missing. If a cycle fails, check the last successful sync and the ETL log. Use `docker compose logs --tail 50 worker api` to investigate.

### Admin workflow

Register the first admin in the Analytics panel with a username of at least three characters and a password of at least six. Choose a long unique password. Additional admin registrations require an existing admin session. Log in to view ETL logs or trigger a cycle. HTTP 202 indicates that the process started. Reload the logs to confirm success and row counts. Reloading the page clears the browser's in-memory token.

### API routes

| Method | Path |
| --- | --- |
| GET | `/health` |
| GET | `/api/v1/launches`, `/api/v1/launches/{launch_id}` |
| GET | `/api/v1/analytics/` followed by `weather-summary`, `wind-risk`, `by-location`, `reasons-breakdown` or `orbits-breakdown` |
| POST | `/api/v1/auth/register`, `/api/v1/auth/login` |
| GET | `/api/v1/auth/me`, `/api/v1/admin/etl/runs` |
| POST | `/api/v1/admin/etl/run` |

## Tests

Run `.\tests\check.ps1` from PowerShell with Docker running. It creates a separate Compose project with temporary PostgreSQL storage, local upstream fixtures and no published ports. It checks startup before import, imports both launch feeds, exercises authentication, verifies admin permissions and repeats the ETL cycle to check for duplicates. The script removes test containers on exit.

For browser regression tests, start the normal app, install Node.js and Microsoft Edge, then run the following in PowerShell.

```powershell
npm.cmd install --prefix "$env:TEMP\rocketstorm-browser-check" playwright-core@1.66.1 --ignore-scripts
$env:NODE_PATH = "$env:TEMP\rocketstorm-browser-check\node_modules"
node --test tests/browser.cjs
```

See [load test results and reproduction steps](docs/LOAD_TEST.md) for the Locust workload.

## Sources

[Launch Library 2](https://ll.thespacedevs.com/docs), [Open-Meteo](https://open-meteo.com/), [JPL planetary data](https://ssd.jpl.nasa.gov/planets/phys_par.html), [JPL satellite data](https://ssd.jpl.nasa.gov/sats/phys_par/), [Natural Earth boundaries](https://www.naturalearthdata.com/) and NASA Blue Marble imagery distributed with [three-globe](https://github.com/vasturiano/three-globe).
