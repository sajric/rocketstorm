# RocketStorm — Platform Vision & Architecture Brief

## Core Goal
RocketStorm is a dual-mode space launch & pad-weather platform built on **FastAPI**, **PostgreSQL**, **Nginx**, and a background **ETL worker**.

## Two Modes (Shared Backend, Distinct Experience)
1. **Analytics Mode (Assessment / Pro):**
   - Historical + upcoming launch data (target: up to **1 year back** via Launch Library 2 `/previous/` with `net__gte` and Open-Meteo Archive API).
   - Destination & orbit breakdown (`LEO`, `GTO`, `Lunar`, `Mars / Deep Space`) showing how most flights target Earth orbit while lunar/interplanetary missions are a smaller share.
   - Cancellation / delay / hold breakdown separating **weather-related** causes from **other known** causes (technical, range, payload, etc.) and **unknown / unspecified** causes.
   - Launch site & country context: operator/ownership, geography/physics (latitude & Earth rotation boost, ocean/safety corridors), and geopolitical/infrastructure context.
   - Existing authenticated admin panel (`/api/v1/auth/*`, `/api/v1/admin/etl/*`).

2. **Mission Lab Mode (Kids / Educational Sandbox):**
   - Interactive, kid-friendly launch simulator inspired by geography, physics, weather, and rocketry.
   - **Strict rule:** Never writes simulation runs to PostgreSQL or `etl_runs` (stateless / browser-only progress).
   - Lets users pick a country/location (including testing a launch scenario from **Spain** or other countries), choose a mission goal (**Earth Orbit**, **Moon**, **Mars**), inspect live/simulated wind & weather Go/No-Go checks, see latitude/Earth-rotation effects, and learn through short takeaways.

## UI & Copilot Guidelines
- UI language: **English**.
- Visual style: **Space & 3D spinning Earth globe** aesthetic across both modes, adapted in tone/controls for Analytics vs. Mission Lab.
- Keep existing `/health` and `/api/v1/*` contracts working without breaking changes.
