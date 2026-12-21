# Local launch from a clean clone. Never replace an existing environment.
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
function New-RocketStormSecret {
    $buffer = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    return [BitConverter]::ToString($buffer).Replace('-', '')
}
try {
    if (!(Test-Path -LiteralPath .env)) {
        $template = Get-Content .env.example -Raw
        $template = $template.Replace('replace_with_random_hex', (New-RocketStormSecret))
        $template = $template.Replace('replace_with_separate_random_hex', (New-RocketStormSecret))
        $template = $template.Replace('replace_with_stream_secret', (New-RocketStormSecret))
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot '.env'), $template)
    }
    if (!(Select-String -Quiet -LiteralPath .env -Pattern '^REPLICATION_PASSWORD=')) {
        [IO.File]::AppendAllText((Join-Path $PSScriptRoot '.env'), [Environment]::NewLine + 'REPLICATION_PASSWORD=' + (New-RocketStormSecret) + [Environment]::NewLine)
    }
    docker compose up -d --build --wait
    if ($LASTEXITCODE -ne 0) { throw 'Compose failed. Check docker compose logs.' }
    Write-Output 'Open http://localhost:8081. For first admin setup run docker compose exec api python accounts.py'
} finally {
    Pop-Location
}
