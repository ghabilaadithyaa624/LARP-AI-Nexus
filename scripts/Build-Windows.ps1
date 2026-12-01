$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$Python = Join-Path $PWD '.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) { throw 'Run scripts\Setup-Windows.ps1 first.' }
& $Python scripts/build_sidecar.py x86_64-pc-windows-msvc
if ($LASTEXITCODE -ne 0) { throw 'LARP AI Nexus backend sidecar bundle failed.' }
Push-Location apps/desktop
try {
    npm.cmd run tauri -- build --target x86_64-pc-windows-msvc --bundles nsis -- --locked
    if ($LASTEXITCODE -ne 0) { throw 'LARP AI Nexus Windows NSIS build failed.' }
} finally { Pop-Location }

$ReleaseDir = Join-Path $PWD 'release'
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null

$SidecarBuilt = Join-Path $PWD 'apps\desktop\src-tauri\binaries\larp-nexus-backend-x86_64-pc-windows-msvc.exe'
$AppBuilt = Join-Path $PWD 'apps\desktop\src-tauri\target\x86_64-pc-windows-msvc\release\LARP AI Nexus.exe'
$SetupBuilt = Get-ChildItem -Path (Join-Path $PWD 'apps\desktop\src-tauri\target\x86_64-pc-windows-msvc\release\bundle\nsis') -Filter '*x64-setup.exe' | Select-Object -First 1 -ExpandProperty FullName
if (-not (Test-Path $SidecarBuilt)) { throw "Missing built sidecar: $SidecarBuilt" }
if (-not (Test-Path $AppBuilt)) { throw "Missing built desktop executable: $AppBuilt" }
if (-not $SetupBuilt -or -not (Test-Path $SetupBuilt)) { throw 'Missing built NSIS setup executable.' }

Copy-Item -Force $SidecarBuilt (Join-Path $ReleaseDir 'larp-nexus-backend.exe')
Copy-Item -Force $AppBuilt (Join-Path $ReleaseDir 'LARP AI Nexus.exe')
Copy-Item -Force $SetupBuilt (Join-Path $ReleaseDir 'LARP AI Nexus Setup.exe')

$Checksums = @('LARP AI Nexus.exe', 'LARP AI Nexus Setup.exe', 'larp-nexus-backend.exe') | ForEach-Object {
    $Target = Join-Path $ReleaseDir $_
    $Hash = (Get-FileHash -Algorithm SHA256 -Path $Target).Hash.ToLowerInvariant()
    "$Hash  $_"
}
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllLines((Join-Path $ReleaseDir 'SHA256SUMS.txt'), $Checksums, $Utf8NoBom)
Get-Content (Join-Path $ReleaseDir 'SHA256SUMS.txt')
