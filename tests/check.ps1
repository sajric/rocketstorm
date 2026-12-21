$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot)
$project = "rocketstorm-check-$PID"
function Invoke-RocketStormTestCompose {
    docker compose -p $project -f compose.test.yml @args
    if ($LASTEXITCODE -ne 0) { throw "Compose test step failed: $args" }
}
try {
    Invoke-RocketStormTestCompose up --build --wait db api web source
    Invoke-RocketStormTestCompose exec -T api python /tests/check.py empty
    Invoke-RocketStormTestCompose run --build --rm worker
    Invoke-RocketStormTestCompose exec -T api python /tests/check.py imported
    Invoke-RocketStormTestCompose exec -T source touch /tmp/outage
    Invoke-RocketStormTestCompose exec -T api python /tests/check.py failure
} finally {
    docker compose -p $project -f compose.test.yml down --remove-orphans
    Pop-Location
}
