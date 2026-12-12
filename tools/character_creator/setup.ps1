param([switch]$InstallMissing)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Python venv not found: $python" }
& $python -c "import fastapi, uvicorn, numpy, PIL, jsonschema"
if ($LASTEXITCODE -ne 0) {
    if (-not $InstallMissing) { throw 'Required packages are missing. Run setup.ps1 -InstallMissing.' }
    & $python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
$null = New-Item -ItemType Directory -Force -Path (Join-Path $repoRoot 'outputs\character_creator')
Write-Output 'Character Creator dependencies and local data directory are ready.'
