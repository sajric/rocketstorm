$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot)
$name = "rs-bench-$PID"
$oldPool = $env:DB_POOL
function Invoke-RocketStormBench {
    docker compose -p $name -f compose.test.yml @args
    if ($LASTEXITCODE -ne 0) { throw "Benchmark failed: $args" }
}
try {
    foreach ($pool in 'false','true') {
        $env:DB_POOL = $pool
        Invoke-RocketStormBench up -d --wait --build api
        if ($pool -eq 'false') { Invoke-RocketStormBench exec -T api python /tests/seed.py }
        foreach ($users in 10,50) {
            Write-Output "POOL=$pool USERS=$users"
            Invoke-RocketStormBench run --rm --no-deps locust -f /test/locustfile.py --headless -u $users -r 5 -t 60s --only-summary --host http://api:8000
        }
    }
} finally {
    $env:DB_POOL = $oldPool
    docker compose -p $name -f compose.test.yml down --remove-orphans
    Pop-Location
}
