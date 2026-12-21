import json
import time
from uuid import uuid4

import psycopg
from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteError
from starlette.concurrency import run_in_threadpool
from psycopg_pool import PoolTimeout

from database import get_conn, analytics_conn, reader


def record(event):
    with get_conn() as db:
        db.execute("""INSERT INTO usage_events(request_id,route,user_id,status,duration_ms)
            VALUES(%(request_id)s,%(route)s,%(user_id)s,%(status)s,%(duration_ms)s)""", event)


def failure(request, code, message):
    return JSONResponse({"error": {"status": code, "message": message,
                                   "request_id": request.state.rid}}, status_code=code)


async def observe(request: Request, call_next):
    request.state.rid = str(uuid4())
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except (psycopg.OperationalError, PoolTimeout):
        response = failure(request, 503, "Database unavailable.")
    except Exception as exc:
        print(json.dumps({"request_id": request.state.rid, "exception": type(exc).__name__}), flush=True)
        response = failure(request, 500, "Internal error.")
    response.headers["X-Request-ID"] = request.state.rid
    response.headers["Cache-Control"] = "no-store"
    path = getattr(request.scope.get("route"), "path", "unmatched")
    event = dict(request_id=request.state.rid, route=request.method + " " + path,
                 user_id=getattr(request.state, "uid", None), status=response.status_code,
                 duration_ms=round(1000 * (time.perf_counter() - start)))
    if response.status_code != 503:
        try:
            await run_in_threadpool(record, event)
        except (psycopg.Error, PoolTimeout):
            event["metrics_unavailable"] = True
    print(json.dumps(event), flush=True)
    return response


def configure(app):
    app.middleware("http")(observe)

    @app.exception_handler(StarletteError)
    async def http_error(request, exc):
        return failure(request, exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        fields = [str(e["loc"][-1]) for e in exc.errors() if e["loc"]]
        return failure(request, 400, "Invalid input: " + ", ".join(fields))

    @app.exception_handler(psycopg.errors.UniqueViolation)
    async def duplicate(request, exc):
        return failure(request, 409, "Already exists.")


def sources(db):
    result = {}
    for source in ["launches", "weather"]:
        result[source] = db.execute("""SELECT
            (array_agg(status ORDER BY id DESC))[1] AS latest,
            max(finished_at) FILTER(WHERE status='success') AS last_success,
            (array_agg(error_message ORDER BY id DESC) FILTER(WHERE error_message IS NOT NULL))[1] AS last_error,
            max(finished_at) FILTER(WHERE error_message IS NOT NULL) AS last_error_at,
            extract(epoch from now()-max(finished_at) FILTER(WHERE status='success'))::int AS age_seconds
            FROM etl_runs WHERE source=%s""", (source,)).fetchone()
    return result


def health():
    try:
        with get_conn() as db:
            stats = sources(db)
            replica = {"status": "disabled"}
            if reader:
                row = db.execute("""SELECT state AS status,
                    pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)::bigint AS lag_bytes
                    FROM pg_stat_replication WHERE application_name='rocket_replica'
                    AND usename='rocket_stream' LIMIT 1""").fetchone()
                replica = row or {"status":"offline"}
        if replica["status"] == "streaming":
            with analytics_conn() as conn:
                if not conn.execute("SELECT pg_is_in_recovery() AS standby").fetchone()["standby"]:
                    replica["status"] = "unavailable"
        degraded = replica["status"] not in ("streaming","disabled")
        return {"database":"reachable", "replica":replica, "sources":stats, "service":"rocketstorm-api",
                "status":"degraded" if degraded or any(v["latest"] in (None,"failed","partial") for v in stats.values()) else "ok"}
    except (psycopg.Error, PoolTimeout):
        raise HTTPException(503, "Database unavailable.")


def usage():
    with get_conn() as db:
        return {key: db.execute(f"""SELECT {field} AS label, count(*) AS requests,
            count(*) FILTER(WHERE status>=400) AS errors,
            round(100.0*count(*) FILTER(WHERE status>=400)/count(*),2) AS error_percent
            FROM usage_events WHERE at > now()-interval '24 hours'
            GROUP BY 1 ORDER BY 2 DESC LIMIT 100""").fetchall()
                for key,field in [("routes","route"),("users","coalesce(user_id::text,'anonymous')")]}
