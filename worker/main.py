from datetime import datetime, timedelta, timezone
import os
import json
import time
from typing import Any
import httpx
import psycopg


def env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    return int(val)


def env_float(name: str, default: float) -> float:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    return float(val)


def env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def parse_net_utc(net_str: str | None) -> tuple[datetime | None, str | None, str | None]:
    if not net_str or not isinstance(net_str, str):
        return None, None, None
    try:
        dt = datetime.fromisoformat(net_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None, None, None
    hour_dt = dt.replace(minute=0, second=0, microsecond=0)
    return dt, dt.strftime("%Y-%m-%d"), hour_dt.strftime("%Y-%m-%dT%H:00")


def extract_orbit_and_mission(item: dict[str, Any]) -> tuple[str | None, str | None]:
    mission = item.get("mission") or {}
    mission_type_raw = mission.get("type")
    mission_type = str(mission_type_raw).strip() if mission_type_raw and str(mission_type_raw).strip() else None

    orbit = mission.get("orbit") or {}
    orbit_raw = orbit.get("name") or orbit.get("abbrev")
    orbit_name = str(orbit_raw).strip() if orbit_raw and str(orbit_raw).strip() else None

    if not orbit_name:
        combined = f"{mission_type or ''} {item.get('name') or ''}".lower()
        if "mars" in combined:
            orbit_name = "Mars / Interplanetary"
        elif "moon" in combined or "lunar" in combined or "artemis" in combined:
            orbit_name = "Lunar"
        elif "geo" in combined or "gto" in combined:
            orbit_name = "Geostationary / GTO"
        else:
            orbit_name = "Unknown"

    return orbit_name, mission_type


def classify_reason(
    item: dict[str, Any],
    weather_sample: dict[str, float | None] | None = None,
) -> tuple[str, str | None]:
    status_obj = item.get("status") or {}
    abbrev = str(status_obj.get("abbrev") or "").strip().upper()
    status_name = str(status_obj.get("name") or "").strip()
    status_desc = str(status_obj.get("description") or "").strip()
    hold_reason = str(item.get("holdreason") or "").strip()
    fail_reason = str(item.get("failreason") or "").strip()

    explicit_issues = [p for p in [hold_reason, fail_reason] if p]
    detail_text = " | ".join(explicit_issues)[:400] if explicit_issues else (status_desc[:400] if status_desc else None)
    issue_haystack = f"{hold_reason} {fail_reason}".lower()
    full_haystack = f"{status_name} {hold_reason} {fail_reason} {status_desc}".lower()

    weather_keywords = ("weather", "wind", "rain", "storm", "lightning", "cloud", "shear", "wx", "vjetar", "vrijeme")
    technical_keywords = ("engine", "propulsion", "telemetry", "avionics", "valve", "sensor", "malfunction", "anomaly", "technical", "stage", "booster", "cryo")
    range_payload_keywords = ("range", "ship", "boat", "aircraft", "payload", "customer", "safety", "pad", "scrub")

    is_disrupted = abbrev in {"HOLD", "TBC", "TBD", "DF", "F", "PF"} or any(
        w in status_name.lower() for w in ("hold", "scrub", "fail", "abort", "postpon", "delay")
    )

    if any(k in issue_haystack for k in weather_keywords) or (is_disrupted and any(k in full_haystack for k in weather_keywords)):
        return "weather", detail_text or status_name or "Weather-related disruption"

    if is_disrupted:
        if any(k in full_haystack for k in technical_keywords):
            return "technical", detail_text or status_name or "Technical / vehicle issue"
        if any(k in full_haystack for k in range_payload_keywords):
            return "range_or_payload", detail_text or status_name or "Range / safety / payload"
        if explicit_issues:
            return "other_known", detail_text
        return "unknown", status_name or "Disrupted / TBD / TBC without explicit reason"

    if abbrev in {"GO", "SVC", "SUCCESS"}:
        return "none_scheduled_or_success", status_name or None

    if explicit_issues:
        return "other_known", detail_text

    return "unknown", status_name or None


def log(**fields):
    print(json.dumps({"request_id": os.getenv("REQUEST_ID", "scheduled"), **fields}), flush=True)


class RateLimiter:
    def __init__(self, maximum):
        self.maximum = max(1, maximum)

    def wait_for_slot(self):
        # Share the provider quota across scheduled and manually started processes.
        while True:
            with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as db:
                db.execute("LOCK TABLE ll_requests IN EXCLUSIVE MODE")
                db.execute("DELETE FROM ll_requests WHERE at <= now()-interval '1 hour'")
                count, delay = db.execute("""SELECT count(*),
                    extract(epoch FROM min(at)+interval '1 hour'-now()) FROM ll_requests""").fetchone()
                if count < self.maximum:
                    db.execute("INSERT INTO ll_requests DEFAULT VALUES")
                    return
            time.sleep(max(1, float(delay)+.1))


def request_json_with_retry(
    client: httpx.Client,
    url: str,
    params: dict[str, Any] | None = None,
    limiter: RateLimiter | None = None,
    max_retries: int = 3,
    backoff_base: float = 1.5,
) -> dict[str, Any]:
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            if limiter is not None:
                limiter.wait_for_slot()
            resp = client.get(url, params=params)
            if 400 <= resp.status_code < 500 and resp.status_code != 429:
                resp.raise_for_status()
            if resp.status_code == 429 or resp.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code} sa {url}",
                    request=resp.request,
                    response=resp,
                )
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, dict) else {}
        except httpx.HTTPStatusError as exc:
            if exc.response is not None and 400 <= exc.response.status_code < 500 and exc.response.status_code != 429:
                raise
            last_exc = exc
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc

        if attempt == max_retries:
            break
        delay = backoff_base * (2 ** (attempt - 1))
        log(attempt=attempt, retry_seconds=delay, error=type(last_exc).__name__)
        time.sleep(delay)

    assert last_exc is not None
    raise last_exc


def finish_etl_run(
    conn: psycopg.Connection,
    run_id: int,
    status: str,
    launches_upserted: int,
    weather_upserted: int,
    error_message: str | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE etl_runs
            SET finished_at = NOW(),
                status = %s,
                launches_upserted = %s,
                weather_upserted = %s,
                error_message = %s
            WHERE id = %s;
            """,
            (status, launches_upserted, weather_upserted, error_message, run_id),
        )


def upsert_launch(
    conn: psycopg.Connection,
    item: dict[str, Any],
    net_dt: datetime | None,
    reason_category: str,
    reason_detail: str | None,
) -> int:
    external_id = str(item.get("id") or "")
    name = str(item.get("name") or "Unknown Launch")
    status_obj = item.get("status") or {}
    status_abbrev = status_obj.get("abbrev")
    status_name = status_obj.get("name")
    orbit_name, mission_type = extract_orbit_and_mission(item)

    pad = item.get("pad") or {}
    pad_name = pad.get("name")
    location_name = ((pad.get("location") or {}).get("name"))

    lat_raw = pad.get("latitude")
    lon_raw = pad.get("longitude")
    lat = float(lat_raw) if lat_raw is not None else None
    lon = float(lon_raw) if lon_raw is not None else None

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO launches (
                external_id, name, net_utc, status_abbrev, status_name,
                orbit_name, mission_type, reason_category, reason_detail,
                pad_name, location_name, latitude, longitude, fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (external_id) DO UPDATE SET
                name = EXCLUDED.name,
                net_utc = EXCLUDED.net_utc,
                status_abbrev = EXCLUDED.status_abbrev,
                status_name = EXCLUDED.status_name,
                orbit_name = EXCLUDED.orbit_name,
                mission_type = EXCLUDED.mission_type,
                reason_category = EXCLUDED.reason_category,
                reason_detail = EXCLUDED.reason_detail,
                pad_name = EXCLUDED.pad_name,
                location_name = EXCLUDED.location_name,
                latitude = EXCLUDED.latitude,
                longitude = EXCLUDED.longitude,
                fetched_at = NOW()
            RETURNING id;
            """,
            (
                external_id, name, net_dt, status_abbrev, status_name,
                orbit_name, mission_type, reason_category, reason_detail,
                pad_name, location_name, lat, lon,
            ),
        )
        row = cur.fetchone()
        return int(row[0])


def fetch_and_upsert_weather(
    client: httpx.Client,
    conn: psycopg.Connection,
    launch_id: int,
    lat: float,
    lon: float,
    net_dt: datetime,
    date_str: str,
    hour_slot: str,
    forecast_url: str,
    archive_url: str,
    max_retries: int,
    backoff_base: float,
) -> tuple[bool, dict[str, float | None] | None]:
    now_utc = datetime.now(timezone.utc)
    endpoint_type = "archive" if net_dt.date() < now_utc.date() else "forecast"
    base_url = archive_url if endpoint_type == "archive" else forecast_url

    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": date_str,
        "end_date": date_str,
        "hourly": "temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,cloud_cover",
        "timezone": "UTC",
    }

    data = request_json_with_retry(
        client=client,
        url=base_url,
        params=params,
        limiter=None,
        max_retries=max_retries,
        backoff_base=backoff_base,
    )

    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    if hour_slot not in times:
        return False, None

    idx = times.index(hour_slot)

    def val_at(key: str) -> float | None:
        arr = hourly.get(key)
        if isinstance(arr, list) and idx < len(arr) and arr[idx] is not None:
            return float(arr[idx])
        return None

    hour_dt = net_dt.replace(minute=0, second=0, microsecond=0)
    temp = val_at("temperature_2m")
    wind = val_at("wind_speed_10m")
    gusts = val_at("wind_gusts_10m")
    precip = val_at("precipitation")
    clouds = val_at("cloud_cover")

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO launch_weather (
                launch_id, hour_utc, temperature_2m, wind_speed_10m,
                wind_gusts_10m, precipitation, cloud_cover, source_endpoint, fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (launch_id, hour_utc) DO UPDATE SET
                temperature_2m = EXCLUDED.temperature_2m,
                wind_speed_10m = EXCLUDED.wind_speed_10m,
                wind_gusts_10m = EXCLUDED.wind_gusts_10m,
                precipitation = EXCLUDED.precipitation,
                cloud_cover = EXCLUDED.cloud_cover,
                source_endpoint = EXCLUDED.source_endpoint,
                fetched_at = NOW();
            """,
            (launch_id, hour_dt, temp, wind, gusts, precip, clouds, endpoint_type),
        )

    sample = {
        "temperature_2m": temp,
        "wind_speed_10m": wind,
        "wind_gusts_10m": gusts,
        "precipitation": precip,
        "cloud_cover": clouds,
    }
    return True, sample


def fetch_launch_pages(
    client: httpx.Client,
    url: str,
    params: dict[str, Any],
    limiter: RateLimiter,
    max_items: int,
    max_retries: int,
    backoff_base: float,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    offset = 0
    page_limit = min(100, max(1, max_items))

    while len(items) < max_items:
        payload = request_json_with_retry(
            client=client,
            url=url,
            params={
                **params,
                "format": "json",
                "limit": page_limit,
                "offset": offset,
            },
            limiter=limiter,
            max_retries=max_retries,
            backoff_base=backoff_base,
        )
        if not isinstance(payload.get("results"), list):
            raise ValueError("Invalid launch response")
        page_items = payload["results"]
        if not isinstance(page_items, list) or not page_items:
            break

        items.extend(item for item in page_items if isinstance(item, dict))
        offset += len(page_items)

        if len(page_items) < page_limit or not payload.get("next"):
            break

    return items[:max_items]


def run_source(source, job=None):
    url = os.environ["DATABASE_URL"]
    limit = env_int("ETL_LAUNCH_LIMIT", 100)
    retry = dict(max_retries=max(1, env_int("HTTP_MAX_RETRIES", 3)),
                 backoff_base=env_float("HTTP_BACKOFF_BASE", 1.5))
    with psycopg.connect(url, connect_timeout=5) as conn:
        if job:
            conn.execute("UPDATE etl_runs SET status='running' WHERE id=%s", (job,))
        else:
            job = conn.execute("INSERT INTO etl_runs(status,source) VALUES ('running',%s) RETURNING id",
                               (source,)).fetchone()[0]
        conn.commit()
        fetched = stored = errors = 0
        problem = None
        try:
            with httpx.Client(timeout=env_float("HTTP_TIMEOUT_SECONDS", 15)) as client:
                if source == "launches":
                    base = os.getenv("LL2_BASE_URL", "https://ll.thespacedevs.com/2.2.0").rstrip("/")
                    limiter = RateLimiter(env_int("LL2_RATE_LIMIT_PER_HOUR", 15))
                    feeds = [("upcoming", {}, limit)]
                    if env_bool("ETL_INCLUDE_HISTORY", True):
                        now = datetime.now(timezone.utc)
                        since = now - timedelta(days=env_int("ETL_HISTORY_DAYS", 365))
                        feeds.append(("previous", {"net__gte": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                  "net__lte": now.strftime("%Y-%m-%dT%H:%M:%SZ")},
                                      env_int("ETL_HISTORY_LIMIT", 1000)))
                    for feed, params, count in feeds:
                        items = fetch_launch_pages(client, f"{base}/launch/{feed}/", params, limiter, count, **retry)
                        fetched += len(items)
                        for item in items:
                            if not item.get("id"):
                                errors += 1
                                continue
                            net, _, _ = parse_net_utc(item.get("net"))
                            upsert_launch(conn, item, net, *classify_reason(item, None))
                            stored += 1
                else:
                    n = min(75, limit) if os.getenv("ETL_JOB") else env_int("WEATHER_BATCH", 75)
                    pads = conn.execute("""SELECT l.id,net_utc,latitude,longitude FROM launches l LEFT JOIN launch_weather w ON w.launch_id=l.id AND w.hour_utc=date_trunc('hour',l.net_utc)
                        WHERE latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180
                        AND net_utc BETWEEN now() - make_interval(days => %s) AND now()+interval '15 days'
                        ORDER BY w.fetched_at ASC NULLS FIRST, abs(extract(epoch from net_utc-now())),l.id LIMIT %s""",
                        (env_int("ETL_HISTORY_DAYS", 365), n)).fetchall()
                    if not pads:
                        raise ValueError("No matching launch sites")
                    for uid, net, lat, lng in pads:
                        _, day, hour = parse_net_utc(net.isoformat())
                        try:
                            saved, _ = fetch_and_upsert_weather(client, conn, uid, lat, lng, net, day, hour,
                                os.getenv("OPEN_METEO_FORECAST_URL", "https://api.open-meteo.com/v1/forecast"),
                                os.getenv("OPEN_METEO_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive"),
                                **retry)
                            fetched += 1
                            stored += int(saved)
                            errors += int(not saved)
                            time.sleep(.15)
                        except httpx.HTTPStatusError as exc:
                            if exc.response.status_code != 400:
                                raise
                            errors += 1
                if errors:
                    problem = f"{errors} missing or invalid records"
            state = "success" if not errors else ("partial" if stored else "failed")
        except Exception as exc:
            conn.rollback()
            state, stored = "failed", 0
            problem = type(exc).__name__
            if isinstance(exc, httpx.HTTPStatusError):
                problem += f" HTTP {exc.response.status_code}"
            if isinstance(exc, ValueError):
                problem += " (check source data and launch coverage)"
        conn.execute("UPDATE etl_runs SET fetched=%s WHERE id=%s", (fetched, job))
        finish_etl_run(conn, job, state, stored if source=="launches" else 0,
                       stored if source=="weather" else 0, problem)
        conn.commit()
        log(source=source, run_id=job, status=state, fetched=fetched, stored=stored, error=problem)


if __name__ == "__main__":
    while True:
        try:
            if os.getenv("ETL_JOB"):
                run_source(os.environ["ETL_SOURCE"], int(os.environ["ETL_JOB"]))
            else:
                run_source("launches")
                run_source("weather")
        except psycopg.Error as error:
            log(error=type(error).__name__)
        if env_bool("ETL_RUN_ONCE", False):
            break
        time.sleep(max(10, env_int("ETL_INTERVAL_SECONDS", 900)))
