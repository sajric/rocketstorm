$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot)
$project = "rocketstorm-replica-test-$PID"
function Invoke-ReplicationCheck {
    docker compose -p $project -f compose.test.yml -f compose.replica-test.yml @args
    if ($LASTEXITCODE -ne 0) { throw "Replication check failed: $args" }
}
try {
    Invoke-ReplicationCheck up -d --build --wait replica web
    Invoke-ReplicationCheck run --build --rm worker
    Invoke-ReplicationCheck exec -T api python /tests/replica.py streaming
    Invoke-ReplicationCheck stop replica
    Invoke-ReplicationCheck exec -T api python /tests/replica.py offline
    Invoke-ReplicationCheck up -d --wait replica
    Invoke-ReplicationCheck exec -T api python /tests/replica.py streaming
} finally {
    docker compose -p $project -f compose.test.yml -f compose.replica-test.yml down --remove-orphans
    Pop-Location
}
