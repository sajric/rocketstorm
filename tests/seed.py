import httpx
import psycopg
import os

assert os.environ["LL2_BASE_URL"] == "http://source:9999"
httpx.post("http://localhost:8000/api/v1/auth/register",
           json={"username": "benchmark", "password": "fixture-only"})
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    db.execute("""INSERT INTO launches (external_id,name,location_name,net_utc)
        SELECT 'bench-'||i,'Flight '||i,'Site '||(i%18),
        date_trunc('hour',now())-i*interval '12 hours'
        FROM generate_series(1,430) i ON CONFLICT DO NOTHING""")
    db.execute("""INSERT INTO launch_weather (launch_id,hour_utc,wind_speed_10m,wind_gusts_10m)
        SELECT id,net_utc,id%35,id%50 FROM launches WHERE id%5<>0 AND external_id LIKE 'bench-%' ON CONFLICT DO NOTHING""")
