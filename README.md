# RocketStorm

RocketStorm is a dual-mode space launch and pad-weather analytics platform built with **FastAPI**, **PostgreSQL**, **Nginx**, and a background **ETL worker**, orchestrated with **Docker Compose**.

## Current Status (Phase 1 / Pre-Review Snapshot)
- **Containerized Stack:** `db` (PostgreSQL with healthcheck), `api` (FastAPI + JWT auth + admin ETL trigger), `worker` (rate-limited ETL with retry/backoff and `etl_runs` logging), and `web` (Nginx UI).
- **Data Ingestion:** Fetches upcoming and historical launches (up to 365 days back via Launch Library 2 `/launch/previous/` and `/launch/upcoming/`) and pairs hourly pad weather from **Open-Meteo** (Forecast and Archive endpoints) while keeping existing database records available if an upstream API fails.
- **Analytics & API Endpoints:**
  - `GET /health`
  - `GET /api/v1/launches` and `GET /api/v1/launches/{launch_id}`
  - `GET /api/v1/analytics/weather-summary`
  - `GET /api/v1/analytics/wind-risk`
  - `GET /api/v1/analytics/by-location`
  - `GET /api/v1/analytics/reasons-breakdown`
  - `GET /api/v1/analytics/orbits-breakdown`
  - `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`
  - `GET /api/v1/admin/etl/runs`, `POST /api/v1/admin/etl/run`

## Planned Direction & Dual-Mode Vision
See `docs/VISION.md` for full architectural details. The target experience splits into two modes sharing the backend and a **space + 3D spinning Earth globe** aesthetic:

1. **Analytics Mode (Evaluation / Pro):**
   - English web interface with a 3D rotating Earth globe, launch site markers, and orbit/trajectory overlays.
   - Deeper 1-year historical coverage, destination breakdown (**LEO**, **GTO**, **Lunar**, **Mars / Deep Space**), and disruption reason breakdown (**weather** vs. **other known** vs. **unknown / scheduled**).
   - Launch site and country context: operator/ownership, geography and physics (latitude, Earth rotation boost, ocean/safety corridors), and geopolitical/infrastructure factors.

2. **Mission Lab Mode (Kids / Educational Sandbox):**
   - Kid-friendly interactive launch simulator exploring geography, physics, weather, and rockets.
   - Lets learners pick a country or location (including testing launch scenarios from **Spain** or other regions), choose a goal (**Earth Orbit**, **Moon**, **Mars**), check wind/weather Go/No-Go conditions, and learn via short takeaways.
   - **Strictly stateless with respect to PostgreSQL:** never writes simulation runs or kid progress to `launches`, `launch_weather`, or `etl_runs`.

## Quick Start
Run `docker compose up -d --build` in the project root, then check `http://localhost:8000/health` and the mapped `web` port in `docker-compose.yml`.
