param([Parameter(Mandatory=$true)][ValidateSet('inspect','validate','stage','rebuild','preview','approve','reject','rollback','list')][string]$Command,
      [Parameter(ValueFromRemainingArguments=$true)][string[]]$Arguments)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
Push-Location $repoRoot
try {
    & $python -m tools.character_creator.cli $Command @Arguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally { Pop-Location }
