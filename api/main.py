from contextlib import asynccontextmanager
from datetime import date
import os
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, Depends, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from accounts import current, admin, router
from database import analytics_conn, startup, pool, reader
import monitor
import examples
import jobs


@asynccontextmanager
async def lifespan(app):
    startup()
    yield
    if reader:
        reader.close()
    pool.close()


app = FastAPI(title="RocketStorm API", version="0.3.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware,
                   allow_origins=os.getenv("UI_ORIGINS", "http://localhost:8081,http://127.0.0.1:8081").split(","),
                   allow_methods=["GET", "POST", "PUT", "DELETE"],
                   allow_headers=["Content-Type", "Authorization"], expose_headers=["X-Request-ID"])
monitor.configure(app)
app.include_router(router)
app.include_router(jobs.router)
app.get("/health", tags=["Monitoring"])(monitor.health)
app.get("/api/v1/admin/usage", dependencies=[Depends(admin)])(monitor.usage)
guest = APIRouter(prefix="/api/v1/public", tags=["Guest dashboard"])
analytics = APIRouter(dependencies=[Depends(current)], tags=["Launch analytics"])


class Filters:
    def __init__(self, start: date | None = None, end: date | None = None,
                 site: str | None = Query(None, max_length=255)):
        if start and end and start > end:
            raise HTTPException(400, "Start date must precede end date.")
        self.args = (start, start, end, end, site, site)
        self.sql = """WITH launches AS (
            SELECT * FROM public.launches WHERE
            (%s::date IS NULL OR net_utc >= %s::date) AND
            (%s::date IS NULL OR net_utc < %s::date + 1) AND
            (%s::text IS NULL OR location_name = %s)) """


def compute_wind_risk(
    wind_speed: float | None,
    wind_gusts: float | None,
    precipitation: float | None,
) -> tuple[str, list[str]]:
    if wind_speed is None and wind_gusts is None and precipitation is None:
        return "unknown", ["Nedostaju vremenski podaci za sat lansiranja."]

    reasons: list[str] = []
    score = 0

    if wind_speed is not None:
        if wind_speed >= 40.0:
            score += 2
            reasons.append(f"Jak vjetar pri tlu ({wind_speed:.1f} km/h).")
        elif wind_speed >= 25.0:
            score += 1
            reasons.append(f"Umjeren do pojačan vjetar ({wind_speed:.1f} km/h).")

    if wind_gusts is not None:
        if wind_gusts >= 55.0:
            score += 2
            reasons.append(f"Visoki udari vjetra ({wind_gusts:.1f} km/h).")
        elif wind_gusts >= 38.0:
            score += 1
            reasons.append(f"Pojačani udari vjetra ({wind_gusts:.1f} km/h).")

    if precipitation is not None and precipitation > 0.0:
        if precipitation >= 2.0:
            score += 2
            reasons.append(f"Značajne padavine ({precipitation:.1f} mm).")
        else:
            score += 1
            reasons.append(f"Slabe padavine ({precipitation:.1f} mm).")

    if score >= 3:
        level = "high"
    elif score >= 1:
        level = "moderate"
    else:
        level = "low"
        reasons.append("Vjetar i padavine unutar mirnijeg opsega.")

    return level, reasons


@analytics.get("/api/v1/launches")
def list_launches(
    filters: Filters = Depends(),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    location: str | None = Query(default=None, max_length=255),
    has_weather: bool | None = Query(default=None),
    period: Literal["all", "past", "upcoming"] = Query(default="all"),
) -> dict[str, Any]:
    conditions: list[str] = []
    params: list[Any] = []

    if location:
        conditions.append("l.location_name ILIKE %s")
        params.append(f"%{location.strip()}%")
    if has_weather is True:
        conditions.append("w.id IS NOT NULL")
    elif has_weather is False:
        conditions.append("w.id IS NULL")
    if period == "past":
        conditions.append("l.net_utc < NOW()")
    elif period == "upcoming":
        conditions.append("l.net_utc >= NOW()")

    where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params.extend([limit, offset])

    query = f"""
        SELECT
            l.id,
            l.external_id,
            l.name,
            l.net_utc,
            l.status_abbrev,
            l.status_name,
            l.orbit_name,
            l.mission_type,
            l.reason_category,
            l.reason_detail,
            l.pad_name,
            l.location_name,
            l.latitude,
            l.longitude,
            w.hour_utc AS weather_hour_utc,
            w.temperature_2m,
            w.wind_speed_10m,
            w.wind_gusts_10m,
            w.precipitation,
            w.cloud_cover,
            w.source_endpoint
        FROM launches l
        LEFT JOIN launch_weather w ON w.launch_id = l.id AND w.hour_utc = date_trunc('hour', l.net_utc)
        {where_sql}
        ORDER BY l.net_utc DESC NULLS LAST, l.id DESC
        LIMIT %s OFFSET %s;
    """

    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(filters.sql + query, (*filters.args, *params))
            rows = cur.fetchall()
            cur.execute("SELECT MAX(fetched_at) AS last_synced_at FROM launches;")
            meta = cur.fetchone()

    return {
        "count": len(rows),
        "limit": limit,
        "offset": offset,
        "last_synced_at": meta["last_synced_at"] if meta else None,
        "items": rows,
    }


@analytics.get("/api/v1/launches/{launch_id}")
def get_launch(launch_id: int) -> dict[str, Any]:
    query = """
        SELECT
            l.id,
            l.external_id,
            l.name,
            l.net_utc,
            l.status_abbrev,
            l.status_name,
            l.orbit_name,
            l.mission_type,
            l.reason_category,
            l.reason_detail,
            l.pad_name,
            l.location_name,
            l.latitude,
            l.longitude,
            l.fetched_at AS launch_fetched_at,
            w.hour_utc AS weather_hour_utc,
            w.temperature_2m,
            w.wind_speed_10m,
            w.wind_gusts_10m,
            w.precipitation,
            w.cloud_cover,
            w.source_endpoint,
            w.fetched_at AS weather_fetched_at
        FROM launches l
        LEFT JOIN launch_weather w ON w.launch_id = l.id AND w.hour_utc = date_trunc('hour', l.net_utc)
        WHERE l.id = %s;
    """
    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (launch_id,))
            row = cur.fetchone()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lansiranje nije pronađeno.")
    return row


@guest.get("/analytics/weather-summary")
@analytics.get("/api/v1/analytics/weather-summary")
def analytics_weather_summary(filters: Filters = Depends()) -> dict[str, Any]:
    query = """
        SELECT
            COUNT(l.id) AS total_launches,
            COUNT(w.id) AS launches_with_weather,
            ROUND(AVG(w.temperature_2m)::numeric, 2) AS avg_temperature_c,
            ROUND(AVG(w.wind_speed_10m)::numeric, 2) AS avg_wind_speed_kmh,
            ROUND(MAX(w.wind_speed_10m)::numeric, 2) AS max_wind_speed_kmh,
            ROUND(AVG(w.wind_gusts_10m)::numeric, 2) AS avg_wind_gusts_kmh,
            ROUND(MAX(w.wind_gusts_10m)::numeric, 2) AS max_wind_gusts_kmh,
            ROUND(AVG(w.precipitation)::numeric, 2) AS avg_precipitation_mm,
            ROUND(AVG(w.cloud_cover)::numeric, 2) AS avg_cloud_cover_pct,
            MAX(w.fetched_at) AS last_weather_fetched_at
        FROM launches l
        LEFT JOIN launch_weather w ON w.launch_id = l.id AND w.hour_utc = date_trunc('hour', l.net_utc);
    """
    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(filters.sql + query, filters.args)
            summary = cur.fetchone()
    return summary or {}


@guest.get("/analytics/wind-risk")
@analytics.get("/api/v1/analytics/wind-risk")
def analytics_wind_risk(filters: Filters = Depends()) -> dict[str, Any]:
    query = """
        SELECT
            l.id AS launch_id,
            l.name,
            l.net_utc,
            l.location_name,
            w.wind_speed_10m,
            w.wind_gusts_10m,
            w.precipitation
        FROM launches l
        LEFT JOIN launch_weather w ON w.launch_id = l.id AND w.hour_utc = date_trunc('hour', l.net_utc)
        ORDER BY l.net_utc DESC NULLS LAST, l.id DESC;
    """
    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(filters.sql + query, filters.args)
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    counts = {"low": 0, "moderate": 0, "high": 0, "unknown": 0}
    for r in rows:
        risk_level, reasons = compute_wind_risk(r["wind_speed_10m"], r["wind_gusts_10m"], r["precipitation"])
        counts[risk_level] = counts.get(risk_level, 0) + 1
        items.append({**r, "risk_level": risk_level, "reasons": reasons})

    return {"summary_counts": counts, "items": items}


@guest.get("/analytics/by-location")
@analytics.get("/api/v1/analytics/by-location")
def analytics_by_location(filters: Filters = Depends()) -> dict[str, Any]:
    query = """
        SELECT
            COALESCE(l.location_name, 'Unknown Location') AS location_name,
            COALESCE(l.pad_name, 'Unknown Pad') AS pad_name,
            MAX(l.latitude) AS latitude,
            MAX(l.longitude) AS longitude,
            COUNT(l.id) AS launches_count,
            COUNT(w.id) AS weather_records_count,
            ROUND(AVG(w.temperature_2m)::numeric, 2) AS avg_temperature_c,
            ROUND(AVG(w.wind_speed_10m)::numeric, 2) AS avg_wind_speed_kmh,
            ROUND(MAX(w.wind_gusts_10m)::numeric, 2) AS max_wind_gusts_kmh,
            ROUND(AVG(w.cloud_cover)::numeric, 2) AS avg_cloud_cover_pct
        FROM launches l
        LEFT JOIN launch_weather w ON w.launch_id = l.id AND w.hour_utc = date_trunc('hour', l.net_utc)
        GROUP BY COALESCE(l.location_name, 'Unknown Location'), COALESCE(l.pad_name, 'Unknown Pad')
        ORDER BY launches_count DESC, location_name ASC;
    """
    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(filters.sql + query, filters.args)
            rows = cur.fetchall()

    return {"count": len(rows), "items": rows}


@analytics.get("/api/v1/analytics/reasons-breakdown")
def analytics_reasons_breakdown(filters: Filters = Depends()) -> dict[str, Any]:
    query = """
        SELECT
            COALESCE(NULLIF(TRIM(reason_category), ''), 'unknown') AS category,
            COUNT(*) AS count
        FROM launches
        GROUP BY COALESCE(NULLIF(TRIM(reason_category), ''), 'unknown')
        ORDER BY count DESC, category ASC;
    """
    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(filters.sql + query, filters.args)
            rows = cur.fetchall()

    total = sum(int(r["count"]) for r in rows)
    categories: list[dict[str, Any]] = []
    weather_count = 0
    non_weather_known_count = 0
    unknown_or_other_count = 0

    for r in rows:
        cnt = int(r["count"])
        cat = str(r["category"])
        pct = round((cnt / total) * 100.0, 1) if total > 0 else 0.0
        categories.append({"category": cat, "count": cnt, "percentage": pct})

        if cat == "weather":
            weather_count += cnt
        elif cat in {"technical", "range_or_payload", "other_known"}:
            non_weather_known_count += cnt
        else:
            unknown_or_other_count += cnt

    return {
        "total_launches": total,
        "high_level_summary": {
            "weather_count": weather_count,
            "weather_percentage": round((weather_count / total) * 100.0, 1) if total > 0 else 0.0,
            "other_known_count": non_weather_known_count,
            "other_known_percentage": round((non_weather_known_count / total) * 100.0, 1) if total > 0 else 0.0,
            "unknown_or_scheduled_count": unknown_or_other_count,
            "unknown_or_scheduled_percentage": round((unknown_or_other_count / total) * 100.0, 1) if total > 0 else 0.0,
        },
        "categories": categories,
    }


@guest.get("/analytics/orbits-breakdown")
@analytics.get("/api/v1/analytics/orbits-breakdown")
def analytics_orbits_breakdown(filters: Filters = Depends()) -> dict[str, Any]:
    query = """
        SELECT
            COALESCE(NULLIF(TRIM(orbit_name), ''), 'Unknown') AS orbit_name,
            COUNT(*) AS count
        FROM launches
        GROUP BY COALESCE(NULLIF(TRIM(orbit_name), ''), 'Unknown')
        ORDER BY count DESC, orbit_name ASC;
    """
    with analytics_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(filters.sql + query, filters.args)
            rows = cur.fetchall()

    total = sum(int(r["count"]) for r in rows)
    items = [
        {
            "orbit_name": str(r["orbit_name"]),
            "count": int(r["count"]),
            "percentage": round((int(r["count"]) / total) * 100.0, 1) if total > 0 else 0.0,
        }
        for r in rows
    ]
    return {"total_launches": total, "items": items}


@guest.get("/analytics/trends")
@analytics.get("/api/v1/analytics/trends")
def trends(filters: Filters = Depends()):
    """UTC months with launch counts, missing weather samples and mean 10 m wind in km/h."""
    with analytics_conn() as db:
        rows = db.execute(filters.sql + """
            SELECT to_char(l.net_utc,'YYYY-MM') AS month, count(*) AS launches,
                   count(*)-count(w.wind_speed_10m) AS missing_wind,
                   round(avg(w.wind_speed_10m)::numeric,1) AS wind
            FROM launches l LEFT JOIN launch_weather w ON w.launch_id=l.id
              AND w.hour_utc=date_trunc('hour',l.net_utc)
            GROUP BY 1 ORDER BY 1""", filters.args).fetchall()
        return {"items": rows, "sources": monitor.sources(db)}


@guest.get("/launches")
def dashboard_launches(filters: Filters = Depends(),
                       limit: int = Query(50, ge=1, le=200),
                       offset: int = Query(0, ge=0)):
    page = list_launches(filters, limit, offset, None, None, "all")
    fields = ("id", "name", "net_utc", "location_name", "latitude", "longitude",
              "status_name", "status_abbrev", "reason_detail", "reason_category",
              "orbit_name", "weather_hour_utc", "temperature_2m", "wind_speed_10m",
              "wind_gusts_10m", "cloud_cover")
    page["items"] = [{key: row[key] for key in fields} for row in page["items"]]
    return page


app.include_router(guest)
app.include_router(analytics)
app.openapi = lambda: examples.schema(app)
