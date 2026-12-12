$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$pointerPath = Join-Path $repoRoot 'assets\character_creator\catalog\current.json'
$pointer = Get-Content -Raw -Encoding UTF8 -LiteralPath $pointerPath | ConvertFrom-Json
$response = Invoke-RestMethod -Uri 'http://127.0.0.1:8191/api/health' -TimeoutSec 5
if ($response.catalog_revision -ne $pointer.catalog_revision) { throw 'Service reports a catalog revision different from current.json.' }
Write-Output "Catalog reload verified: $($response.catalog_revision) ($($response.assets) assets)."
