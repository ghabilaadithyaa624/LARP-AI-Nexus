param([switch]$Browser)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$Python = Join-Path $PWD '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Run scripts\Setup-Windows.ps1 first.' }
if ($Browser) {
    & $Python scripts/dev.py
    exit $LASTEXITCODE
}
& $Python scripts/build_sidecar.py x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { throw 'LARP AI Nexus backend sidecar bundle failed.' }
Push-Location apps/desktop
try {
    npm.cmd run tauri -- dev
    if ($LASTEXITCODE -ne 0) { throw 'LARP AI Nexus desktop launch failed. Check Rust and Visual Studio Build Tools.' }
} finally { Pop-Location }
