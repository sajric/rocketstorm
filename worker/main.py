from datetime import datetime, timedelta, timezone
import os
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
            orbit_name = "Low Earth Orbit (LEO)"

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

    if is_disrupted and weather_sample:
        wind = weather_sample.get("wind_speed_10m")
        gusts = weather_sample.get("wind_gusts_10m")
        precip = weather_sample.get("precipitation")
        severe_wx = (
            (wind is not None and wind >= 35.0)
            or (gusts is not None and gusts >= 50.0)
            or (precip is not None and precip >= 1.5)
        )
        if severe_wx and not any(k in full_haystack for k in technical_keywords):
            extra = detail_text or f"Elevated wind/gusts/precip during {abbrev or status_name}"
            return "weather", extra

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


class RateLimiter:
    def __init__(self, max_requests_per_hour: int) -> None:
        self.max_requests = max(1, max_requests_per_hour)
        self.timestamps: list[float] = []

    def wait_for_slot(self) -> None:
        now = time.monotonic()
        window_seconds = 3600.0
        self.timestamps = [t for t in self.timestamps if now - t < window_seconds]
        if len(self.timestamps) >= self.max_requests:
            oldest = self.timestamps[0]
            sleep_for = max(0.0, window_seconds - (now - oldest) + 0.1)
            print(f"[rate-limit] Dostignut limit ({self.max_requests}/sat). Čekam {sleep_for:.1f}s...")
            time.sleep(sleep_for)
            now = time.monotonic()
            self.timestamps = [t for t in self.timestamps if now - t < window_seconds]
        self.timestamps.append(now)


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
        print(f"[retry] Pokušaj {attempt}/{max_retries} za {url} nije uspio ({last_exc}). Čekam {delay:.1f}s...")
        time.sleep(delay)

    assert last_exc is not None
    raise last_exc


def ensure_schema_extensions(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            ALTER TABLE launches
                ADD COLUMN IF NOT EXISTS status_name TEXT,
                ADD COLUMN IF NOT EXISTS orbit_name TEXT,
                ADD COLUMN IF NOT EXISTS mission_type TEXT,
                ADD COLUMN IF NOT EXISTS reason_category TEXT,
                ADD COLUMN IF NOT EXISTS reason_detail TEXT;
            """
        )


def start_etl_run(conn: psycopg.Connection) -> int:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO etl_runs (status) VALUES ('running') RETURNING id;")
        row = cur.fetchone()
        return int(row[0])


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


def update_launch_reason(
    conn: psycopg.Connection,
    launch_id: int,
    reason_category: str,
    reason_detail: str | None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE launches
            SET reason_category = %s,
                reason_detail = COALESCE(%s, reason_detail)
            WHERE id = %s;
            """,
            (reason_category, reason_detail, launch_id),
        )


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


def process_launch_batch(
    client: httpx.Client,
    conn: psycopg.Connection,
    items: list[Any],
    forecast_url: str,
    archive_url: str,
    max_retries: int,
    backoff_base: float,
) -> tuple[int, int]:
    launches_count = 0
    weather_count = 0

    for item in items:
        if not isinstance(item, dict):
            continue
        net_dt, date_str, hour_slot = parse_net_utc(item.get("net"))
        initial_cat, initial_detail = classify_reason(item, None)
        launch_id = upsert_launch(conn, item, net_dt, initial_cat, initial_detail)
        launches_count += 1

        pad = item.get("pad") or {}
        lat_raw = pad.get("latitude")
        lon_raw = pad.get("longitude")
        if net_dt is not None and date_str and hour_slot and lat_raw is not None and lon_raw is not None:
            try:
                saved, sample = fetch_and_upsert_weather(
                    client=client,
                    conn=conn,
                    launch_id=launch_id,
                    lat=float(lat_raw),
                    lon=float(lon_raw),
                    net_dt=net_dt,
                    date_str=date_str,
                    hour_slot=hour_slot,
                    forecast_url=forecast_url,
                    archive_url=archive_url,
                    max_retries=max_retries,
                    backoff_base=backoff_base,
                )
                if saved:
                    weather_count += 1
                    refined_cat, refined_detail = classify_reason(item, sample)
                    if refined_cat != initial_cat or refined_detail != initial_detail:
                        update_launch_reason(conn, launch_id, refined_cat, refined_detail)
                time.sleep(0.15)
            except Exception as w_exc:
                print(f"[warn] Greška pri dohvatu vremena za launch_id={launch_id}: {w_exc}")

    return launches_count, weather_count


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
        page_items = payload.get("results") or []
        if not isinstance(page_items, list) or not page_items:
            break

        items.extend(item for item in page_items if isinstance(item, dict))
        offset += len(page_items)

        if len(page_items) < page_limit or not payload.get("next"):
            break

    return items[:max_items]


def run_etl_cycle(db_url: str, ll2_limiter: RateLimiter) -> None:
    ll2_base = os.getenv("LL2_BASE_URL", "https://ll.thespacedevs.com/2.2.0").rstrip("/")
    forecast_url = os.getenv("OPEN_METEO_FORECAST_URL", "https://api.open-meteo.com/v1/forecast")
    archive_url = os.getenv("OPEN_METEO_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")
    limit_per_run = env_int("ETL_LAUNCH_LIMIT", 100)
    include_history = env_bool("ETL_INCLUDE_HISTORY", True)
    history_days = max(1, env_int("ETL_HISTORY_DAYS", 365))
    history_limit = env_int("ETL_HISTORY_LIMIT", 1000)
    timeout_sec = env_float("HTTP_TIMEOUT_SECONDS", 15.0)
    max_retries = env_int("HTTP_MAX_RETRIES", 3)
    backoff_base = env_float("HTTP_BACKOFF_BASE", 1.5)

    launches_upserted = 0
    weather_upserted = 0

    with psycopg.connect(db_url, connect_timeout=5) as conn:
        ensure_schema_extensions(conn)
        conn.commit()
        run_id = start_etl_run(conn)
        conn.commit()
        try:
            with httpx.Client(timeout=timeout_sec) as client:
                upcoming_items = fetch_launch_pages(
                    client=client,
                    url=f"{ll2_base}/launch/upcoming/",
                    params={},
                    limiter=ll2_limiter,
                    max_items=limit_per_run,
                    max_retries=max_retries,
                    backoff_base=backoff_base,
                )
                up_l, up_w = process_launch_batch(
                    client=client,
                    conn=conn,
                    items=upcoming_items,
                    forecast_url=forecast_url,
                    archive_url=archive_url,
                    max_retries=max_retries,
                    backoff_base=backoff_base,
                )
                launches_upserted += up_l
                weather_upserted += up_w

                if include_history and history_limit > 0:
                    now_utc = datetime.now(timezone.utc)
                    since_iso = (now_utc - timedelta(days=history_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    until_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
                    hist_items = fetch_launch_pages(
                        client=client,
                        url=f"{ll2_base}/launch/previous/",
                        params={
                            "net__gte": since_iso,
                            "net__lte": until_iso,
                        },
                        limiter=ll2_limiter,
                        max_items=history_limit,
                        max_retries=max_retries,
                        backoff_base=backoff_base,
                    )
                    hist_l, hist_w = process_launch_batch(
                        client=client,
                        conn=conn,
                        items=hist_items,
                        forecast_url=forecast_url,
                        archive_url=archive_url,
                        max_retries=max_retries,
                        backoff_base=backoff_base,
                    )
                    launches_upserted += hist_l
                    weather_upserted += hist_w

            finish_etl_run(conn, run_id, "success", launches_upserted, weather_upserted, None)
            conn.commit()
            print(f"[etl] Run #{run_id} završen: launches={launches_upserted}, weather={weather_upserted}")
        except Exception as exc:
            conn.rollback()
            finish_etl_run(conn, run_id, "failed", launches_upserted, weather_upserted, str(exc)[:1000])
            conn.commit()
            print(f"[etl] Run #{run_id} neuspješan (postojeći podaci u bazi ostaju dostupni): {exc}")


def main() -> None:
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL nije postavljen.")

    max_per_hour = env_int("LL2_RATE_LIMIT_PER_HOUR", 15)
    poll_interval = env_int("ETL_INTERVAL_SECONDS", 900)
    run_once = os.getenv("ETL_RUN_ONCE", "false").lower() in {"1", "true", "yes"}

    limiter = RateLimiter(max_requests_per_hour=max_per_hour)
    print(f"RocketStorm DISL Worker pokrenut (limit={max_per_hour}/h, interval={poll_interval}s, run_once={run_once}).")

    while True:
        run_etl_cycle(db_url=db_url, ll2_limiter=limiter)
        if run_once:
            break
        time.sleep(max(10, poll_interval))


if __name__ == "__main__":
    main()
