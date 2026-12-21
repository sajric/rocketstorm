"""Exercise the API against a disposable physical replica and a stopped standby."""
import os
import sys
import time

import httpx
import psycopg

assert os.environ["LL2_BASE_URL"] == "http://source:9999"
streaming = sys.argv[1] == "streaming"
dsn = os.environ["DATABASE_URL"]
with httpx.Client(base_url="http://localhost:8000", timeout=10) as api:
    for _ in range(25):
        health = api.get("/health").raise_for_status().json()
        if health["replica"]["status"] == ("streaming" if streaming else "offline"):
            break
        time.sleep(.4)
    else:
        raise AssertionError(health)
    assert health["status"] == ("ok" if streaming else "degraded"), health
    with psycopg.connect(dsn) as primary:
        assert not primary.execute("SELECT pg_is_in_recovery()").fetchone()[0]
        if not streaming:
            primary.execute("""INSERT INTO launches(external_id,name,location_name,net_utc)
                VALUES ('during-outage','Recovery check','Test',now())""")
        expected = primary.execute("SELECT count(*) FROM launches").fetchone()[0]
        assert expected >= 2
    if streaming:
        with psycopg.connect(dsn, host="replica", autocommit=True) as standby:
            assert standby.execute("SELECT pg_is_in_recovery()").fetchone()[0]
            for _ in range(30):
                if standby.execute("SELECT count(*) FROM launches").fetchone()[0] == expected:
                    break
                time.sleep(.2)
            else:
                raise AssertionError("Replica failed to catch up")
            try:
                standby.execute("UPDATE launches SET name=name WHERE false")
            except psycopg.errors.ReadOnlySqlTransaction:
                pass
            else:
                raise AssertionError("Standby accepted a write")
    sys.path.insert(0, "/app")
    from database import analytics_conn, reader, pool
    pool.open()
    reader.open()
    try:
        with analytics_conn() as db:
            assert db.execute("SELECT pg_is_in_recovery() AS standby").fetchone()["standby"] == streaming
    finally:
        reader.close()
        pool.close()
    for route in ("launches", "analytics/weather-summary"):
        data = api.get("/api/v1/public/" + route).raise_for_status().json()
        assert data.get("count", data.get("total_launches")) == expected, data
    print("Replica", health["replica"], "dashboard rows", expected, flush=True)
