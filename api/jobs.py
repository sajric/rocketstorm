import os
import subprocess
import sys
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from accounts import admin
from database import get_conn

Source = Literal["launches", "weather"]
router = APIRouter(prefix="/api/v1", dependencies=[Depends(admin)], tags=["Data imports"])


@router.post("/etl/{source}/run", status_code=202)
def trigger(source: Source, request: Request, limit: int = Query(10, ge=1, le=500)):
    """Queue one feed. Use the returned run_id to track completion in history."""
    with get_conn() as db:
        db.execute("LOCK TABLE etl_runs IN SHARE ROW EXCLUSIVE MODE")
        if db.execute("SELECT id FROM etl_runs WHERE source=%s AND status IN ('queued','running')", (source,)).fetchone():
            raise HTTPException(409, "Import already active.")
        uid = db.execute("INSERT INTO etl_runs(source,status) VALUES(%s,'queued') RETURNING id", (source,)).fetchone()["id"]
    env = dict(os.environ, ETL_SOURCE=source, ETL_JOB=str(uid), ETL_RUN_ONCE="true",
               ETL_LAUNCH_LIMIT=str(limit), ETL_INCLUDE_HISTORY="false", REQUEST_ID=request.state.rid)
    try:
        if not os.path.isfile("/worker/main.py"):
            raise OSError()
        subprocess.Popen([sys.executable, "-u", "/worker/main.py"], env=env)
    except OSError:
        with get_conn() as db:
            db.execute("UPDATE etl_runs SET status='failed',finished_at=now(),error_message='Worker unavailable' WHERE id=%s", (uid,))
        raise HTTPException(503, "Worker unavailable.")
    return {"run_id": uid, "status": "queued", "source": source}


@router.get("/etl/{source}/history")
def history(source: Source, page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100)):
    with get_conn() as db:
        rows = db.execute("SELECT * FROM etl_runs WHERE source=%s ORDER BY id DESC LIMIT %s OFFSET %s",
                          (source, limit, (page-1)*limit)).fetchall()
        return {"items": rows, "page": page}


@router.get("/etl/{source}/results")
def latest(source: Source):
    return {"latest": next(iter(history(source, 1, 1)["items"]), None)}


@router.get("/admin/etl/runs")
def runs(limit: int = Query(20, ge=1, le=100)):
    with get_conn() as db:
        return {"items": db.execute("SELECT * FROM etl_runs ORDER BY id DESC LIMIT %s", (limit,)).fetchall()}


@router.post("/admin/etl/run", status_code=202, deprecated=True)
def legacy(request: Request, launch_limit: int = Query(100, ge=1, le=500)):
    """Compatibility entry point for the launch feed. Run weather separately."""
    return trigger("launches", request, launch_limit)
