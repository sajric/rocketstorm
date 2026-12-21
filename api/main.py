from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import os
import secrets
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

app = FastAPI(title="RocketStorm API", version="0.2.0")
bearer_scheme = HTTPBearer(auto_error=False)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db_url() -> str:
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL nije postavljen.")
    return db_url


def get_conn():
    return psycopg.connect(get_db_url(), connect_timeout=3, row_factory=dict_row)


def get_jwt_secret() -> str:
    return os.getenv("JWT_SECRET_KEY", "change_this_secret_in_production")


def get_jwt_algorithm() -> str:
    return os.getenv("JWT_ALGORITHM", "HS256")


def get_jwt_expire_minutes() -> int:
    raw = os.getenv("JWT_EXPIRE_MINUTES", "60")
    try:
        return max(1, int(raw))
    except ValueError:
        return 60


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    actual_hex = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(actual_hex, expected_hex)


def create_access_token(user_id: int, username: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=get_jwt_expire_minutes())).timestamp()),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=get_jwt_algorithm())


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Nedostaje Bearer token.")
    try:
        payload = jwt.decode(
            credentials.credentials,
            get_jwt_secret(),
            algorithms=[get_jwt_algorithm()],
        )
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Neispravan ili istekao token.")
    return {
        "id": int(payload.get("sub", 0)),
        "username": payload.get("username"),
        "role": payload.get("role", "user"),
    }


def require_admin(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if current_user.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Potrebna je admin uloga.")
    return current_user


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=6, max_length=128)
    role: Literal["user", "admin"] = "user"


class LoginRequest(BaseModel):
    username: str
    password: str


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


@app.get("/health")
def health() -> dict[str, Any]:
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok;")
                cur.fetchone()
        return {"status": "ok", "service": "rocketstorm-api", "database": "reachable"}
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "degraded", "database": "unreachable", "error": str(exc)},
        )


@app.post("/api/v1/auth/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> dict[str, Any]:
    if len(body.username.strip()) < 3:
        raise HTTPException(status_code=422, detail="Invalid username.")
    pw_hash = hash_password(body.password)
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                if body.role == "admin":
                    # Serialize first-admin setup across concurrent requests.
                    cur.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
                    cur.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1")
                    if cur.fetchone():
                        require_admin(get_current_user(credentials))
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, role)
                    VALUES (%s, %s, %s)
                    RETURNING id, username, role, created_at;
                    """,
                    (body.username.strip(), pw_hash, body.role),
                )
                user = cur.fetchone()
            conn.commit()
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Korisničko ime već postoji.")

    token = create_access_token(user["id"], user["username"], user["role"])
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/api/v1/auth/login")
def login(body: LoginRequest) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, role FROM users WHERE username = %s;",
                (body.username.strip(),),
            )
            user = cur.fetchone()

    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Pogrešno korisničko ime ili lozinka.")

    token = create_access_token(user["id"], user["username"], user["role"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user["id"], "username": user["username"], "role": user["role"]},
    }


@app.get("/api/v1/auth/me")
def me(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": current_user}


@app.get("/api/v1/launches")
def list_launches(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    location: str | None = Query(default=None),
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
        LEFT JOIN launch_weather w ON w.launch_id = l.id
        {where_sql}
        ORDER BY l.net_utc DESC NULLS LAST, l.id DESC
        LIMIT %s OFFSET %s;
    """

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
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


@app.get("/api/v1/launches/{launch_id}")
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
        LEFT JOIN launch_weather w ON w.launch_id = l.id
        WHERE l.id = %s;
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (launch_id,))
            row = cur.fetchone()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lansiranje nije pronađeno.")
    return row


@app.get("/api/v1/analytics/weather-summary")
def analytics_weather_summary() -> dict[str, Any]:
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
        LEFT JOIN launch_weather w ON w.launch_id = l.id;
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            summary = cur.fetchone()
    return summary or {}


@app.get("/api/v1/analytics/wind-risk")
def analytics_wind_risk() -> dict[str, Any]:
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
        LEFT JOIN launch_weather w ON w.launch_id = l.id
        ORDER BY l.net_utc DESC NULLS LAST, l.id DESC;
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()

    items: list[dict[str, Any]] = []
    counts = {"low": 0, "moderate": 0, "high": 0, "unknown": 0}
    for r in rows:
        risk_level, reasons = compute_wind_risk(r["wind_speed_10m"], r["wind_gusts_10m"], r["precipitation"])
        counts[risk_level] = counts.get(risk_level, 0) + 1
        items.append({**r, "risk_level": risk_level, "reasons": reasons})

    return {"summary_counts": counts, "items": items}


@app.get("/api/v1/analytics/by-location")
def analytics_by_location() -> dict[str, Any]:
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
        LEFT JOIN launch_weather w ON w.launch_id = l.id
        GROUP BY COALESCE(l.location_name, 'Unknown Location'), COALESCE(l.pad_name, 'Unknown Pad')
        ORDER BY launches_count DESC, location_name ASC;
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()

    return {"count": len(rows), "items": rows}


@app.get("/api/v1/analytics/reasons-breakdown")
def analytics_reasons_breakdown() -> dict[str, Any]:
    query = """
        SELECT
            COALESCE(NULLIF(TRIM(reason_category), ''), 'unknown') AS category,
            COUNT(*) AS count
        FROM launches
        GROUP BY COALESCE(NULLIF(TRIM(reason_category), ''), 'unknown')
        ORDER BY count DESC, category ASC;
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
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


@app.get("/api/v1/analytics/orbits-breakdown")
def analytics_orbits_breakdown() -> dict[str, Any]:
    query = """
        SELECT
            COALESCE(NULLIF(TRIM(orbit_name), ''), 'Low Earth Orbit (LEO)') AS orbit_name,
            COUNT(*) AS count
        FROM launches
        GROUP BY COALESCE(NULLIF(TRIM(orbit_name), ''), 'Low Earth Orbit (LEO)')
        ORDER BY count DESC, orbit_name ASC;
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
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


@app.get("/api/v1/admin/etl/runs")
def list_etl_runs(
    limit: int = Query(default=20, ge=1, le=100),
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, started_at, finished_at, status, launches_upserted, weather_upserted, error_message
                FROM etl_runs
                ORDER BY id DESC
                LIMIT %s;
                """,
                (limit,),
            )
            rows = cur.fetchall()
    return {"count": len(rows), "items": rows}


@app.post("/api/v1/admin/etl/run", status_code=status.HTTP_202_ACCEPTED)
def trigger_etl_run(
    launch_limit: int = Query(default=100, ge=1, le=500),
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    import subprocess
    import sys

    env = os.environ.copy()
    env["ETL_RUN_ONCE"] = "true"
    env["ETL_LAUNCH_LIMIT"] = str(launch_limit)

    worker_script = "/worker/main.py" if os.path.exists("/worker/main.py") else None
    if worker_script:
        proc = subprocess.Popen([sys.executable, worker_script], env=env)
        return {"status": "triggered", "pid": proc.pid, "launch_limit": launch_limit}

    raise HTTPException(status_code=503, detail="ETL worker unavailable.")
