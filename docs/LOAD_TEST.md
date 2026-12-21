# Local Locust run · 21 December 2026

The test exercised the running local FastAPI and PostgreSQL services in Docker. Locust 2.32.5 ran for 60 seconds with 10 virtual users, adding two users per second. Each user waited a random 0.5 to 1.5 seconds between weighted GET requests. The run started at 12:38:42 UTC.

| Route | Requests | Failures | Mean ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| /api/v1/launches?limit=20 | 164 | 0 | 70 | 120 | 546 |
| /api/v1/analytics/weather-summary | 135 | 0 | 66 | 110 | 456 |
| /api/v1/analytics/wind-risk | 106 | 0 | 79 | 140 | 527 |
| /api/v1/analytics/by-location | 97 | 0 | 74 | 120 | 198 |
| /health | 42 | 0 | 44 | 94 | 99 |
| **All** | **544** | **0** | **70** | **120** | **546** |

Locust reported 9.19 requests per second and an approximate p99 of 240 ms. This short local run covers five read endpoints. It does not measure browser rendering, login, ETL throughput, third-party availability or maximum sustainable concurrency.

## Repeat in PowerShell

From the repository root with the regular stack running and data loaded, run the following command. The Locust container shares the API container's network namespace and mounts the [workload](../loadtest/locustfile.py) read-only.

```powershell
docker run --rm --network container:rocketstorm_api --mount "type=bind,source=$PWD/loadtest,target=/test,readonly" locustio/locust:2.32.5 -f /test/locustfile.py --headless -u 10 -r 2 -t 60s --only-summary --host http://127.0.0.1:8000
```
