# R13 コア/メッシャ/物理の単体テスト exe をビルドして実行する（raylib 非依存）。
param([string]$OutDir = "", [string[]]$Tests = @("destructible_core_test", "destructible_mesh_test", "destructible_frag_test", "destructible_phys_test", "destructible_sidecar_test"), [string]$BenchVgrid = "", [switch]$NoRun)
$ErrorActionPreference = "Stop"
$viewerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $viewerDir
if (-not $OutDir) { $OutDir = Join-Path $repoRoot "outputs\r13\build" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
$data = Join-Path $repoRoot "tests\data\r13"
foreach ($t in $Tests) {
    $src = Join-Path $viewerDir "tests\$t.cpp"
    $exe = Join-Path $OutDir "$t.exe"
    $cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /EHsc /W4 /fp:precise `"$src`" /Fo`"$OutDir\\`" /Fe`"$exe`""
    cmd.exe /d /c $cmd
    if ($LASTEXITCODE -ne 0) { throw "$t build failed ($LASTEXITCODE)." }
    if (-not $NoRun) {
        $a = @((Join-Path $data "synthetic.vgrid"), (Join-Path $data "synthetic_golden.json"))
        if ($BenchVgrid -and $t -eq "destructible_mesh_test") { $a += $BenchVgrid }
        & $exe @a
        if ($LASTEXITCODE -ne 0) { throw "$t failed ($LASTEXITCODE)." }
    }
}
