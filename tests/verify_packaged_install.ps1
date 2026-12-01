$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ReleaseDir = Join-Path $RepoRoot 'release'
$SetupExe = Join-Path $ReleaseDir 'LARP AI Nexus Setup.exe'
$InstallDir = Join-Path $env:LOCALAPPDATA 'LARP AI Nexus'
$InstalledExe = Join-Path $InstallDir 'LARP AI Nexus.exe'
$UninstallExe = Join-Path $InstallDir 'uninstall.exe'

$CorpDir = Join-Path $env:LOCALAPPDATA 'Programs\LARP AI Corporation'
$CorpExe = Join-Path $CorpDir 'larp-ai-os.exe'
$CorpDb = Join-Path $env:LOCALAPPDATA 'LARP\LARP AI OS\workspace.sqlite3'
$NexusDataDir = Join-Path $env:LOCALAPPDATA 'LARP\LARP AI Nexus'

if (-not (Test-Path $SetupExe)) { throw "Missing installer: $SetupExe" }
if (-not (Test-Path $CorpExe)) { throw "Missing Corporation EXE: $CorpExe" }

$CorpExeHashBefore = (Get-FileHash -Algorithm SHA256 $CorpExe).Hash.ToLowerInvariant()
$CorpDbHashBefore = if (Test-Path $CorpDb) { (Get-FileHash -Algorithm SHA256 $CorpDb).Hash.ToLowerInvariant() } else { '' }

# Ensure no stale Nexus processes are running
Get-Process -Name 'LARP AI Nexus', 'larp-nexus-backend*' -ErrorAction SilentlyContinue | Stop-Process -Force

# 1. Silent current-user installation
Write-Output '[1/5] Installing LARP AI Nexus Setup.exe silently...'
$instProc = Start-Process -FilePath $SetupExe -ArgumentList '/S' -Wait -PassThru
if ($instProc.ExitCode -ne 0) { throw "Installer exited with code $($instProc.ExitCode)" }
if (-not (Test-Path $InstalledExe)) { throw "Installed executable missing: $InstalledExe" }
if (-not (Test-Path $UninstallExe)) { throw "Uninstaller missing: $UninstallExe" }

# Helper for exact Win32 HWND lookup & WM_CLOSE (avoids .NET picking UAC_InputIndicatorOverlayWnd)
Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class Win32NexusProbe {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);

    public static IntPtr FindMainTauriWindow(int targetPid) {
        IntPtr found = IntPtr.Zero;
        EnumWindows((hWnd, lParam) => {
            uint pid;
            GetWindowThreadProcessId(hWnd, out pid);
            if ((int)pid == targetPid && IsWindowVisible(hWnd)) {
                var title = new StringBuilder(256);
                GetWindowText(hWnd, title, 256);
                if (title.ToString() == "LARP AI Nexus") {
                    found = hWnd;
                    return false;
                }
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@

# 2. Launch installed LARP AI Nexus.exe & verify window + sidecar + single-instance lock
Write-Output '[2/5] Launching installed LARP AI Nexus.exe...'
$app = Start-Process -FilePath $InstalledExe -PassThru
$deadline = (Get-Date).AddSeconds(45)
$windowReady = $false
$mainHwnd = [IntPtr]::Zero
$sidecarPid = $null
while ((Get-Date) -lt $deadline) {
    $app.Refresh()
    $hwnd = [Win32NexusProbe]::FindMainTauriWindow($app.Id)
    $sidecar = Get-Process -Name 'larp-nexus-backend*' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($hwnd -ne [IntPtr]::Zero -and $null -ne $sidecar) {
        $windowReady = $true
        $mainHwnd = $hwnd
        $sidecarPid = $sidecar.Id
        break
    }
    Start-Sleep -Milliseconds 500
}
if (-not $windowReady) {
    $app.Refresh()
    $exited = $app.HasExited
    Get-Process -Name 'LARP AI Nexus', 'larp-nexus-backend*' -ErrorAction SilentlyContinue | Stop-Process -Force
    throw "Installed LARP AI Nexus.exe did not open 'LARP AI Nexus' Tauri window and spawn sidecar within 45s (hwnd=$mainHwnd, exited=$exited, sidecar=$sidecarPid)."
}
Write-Output "Window opened (pid=$($app.Id), hwnd=$mainHwnd, sidecar_pid=$sidecarPid, title='LARP AI Nexus')"

# Single-instance mutex check: second launch must fail quickly while first stays alive
$second = Start-Process -FilePath $InstalledExe -PassThru
$secondExited = $second.WaitForExit(10000)
$app.Refresh()
if ($app.HasExited) { throw 'First LARP AI Nexus instance exited unexpectedly during single-instance check.' }
if (-not $secondExited) {
    Stop-Process -Id $second.Id -Force -ErrorAction SilentlyContinue
    throw 'Second instance did not terminate under single-instance mutex.'
}
Write-Output "Single-instance mutex verified (second exit code=$($second.ExitCode))."

# 3. Graceful WM_CLOSE & orphan-free shutdown check
Write-Output '[3/5] Sending WM_CLOSE to Tauri window for clean shutdown...'
$posted = [Win32NexusProbe]::PostMessage($mainHwnd, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero)
Write-Output "PostMessage(WM_CLOSE) -> $posted"
if (-not $app.WaitForExit(15000)) {
    Get-Process -Name 'LARP AI Nexus', 'larp-nexus-backend*' -ErrorAction SilentlyContinue | Stop-Process -Force
    throw 'LARP AI Nexus.exe did not exit cleanly after WM_CLOSE.'
}
Start-Sleep -Milliseconds 1500
$orphans = Get-Process -Name 'LARP AI Nexus', 'larp-nexus-backend*' -ErrorAction SilentlyContinue
if ($orphans) {
    $orphans | Stop-Process -Force
    throw "Orphan Nexus processes lingered after WM_CLOSE: $($orphans.Name -join ', ')"
}
Write-Output 'Clean WM_CLOSE shutdown verified with 0 orphan processes.'

# 4. Uninstall safety verification (Corporation & Nexus data unaffected)
Write-Output '[4/5] Testing uninstall side-by-side safety...'
$uninst = Start-Process -FilePath $UninstallExe -ArgumentList '/S' -Wait -PassThru
if ($uninst.ExitCode -ne 0) { throw "Uninstaller exited with code $($uninst.ExitCode)" }
Start-Sleep -Milliseconds 1500
if (Test-Path $InstalledExe) { throw 'LARP AI Nexus.exe still present after uninstall.' }

$CorpExeHashAfter = (Get-FileHash -Algorithm SHA256 $CorpExe).Hash.ToLowerInvariant()
if ($CorpExeHashAfter -ne $CorpExeHashBefore) { throw 'LARP AI Corporation EXE changed during Nexus install/uninstall!' }
if (-not (Test-Path $NexusDataDir)) { throw 'Nexus data directory should remain preserved after uninstall.' }
if ($CorpDbHashBefore) {
    $CorpDbHashAfter = (Get-FileHash -Algorithm SHA256 $CorpDb).Hash.ToLowerInvariant()
    if ($CorpDbHashAfter -ne $CorpDbHashBefore) { throw 'Corporation SQLite DB changed!' }
}
Write-Output 'Uninstall safety verified: LARP AI Corporation untouched.'

# 5. Clean final reinstall so both apps remain installed side by side
Write-Output '[5/5] Performing clean final reinstall side-by-side...'
$reinst = Start-Process -FilePath $SetupExe -ArgumentList '/S' -Wait -PassThru
if ($reinst.ExitCode -ne 0 -or -not (Test-Path $InstalledExe)) { throw 'Final side-by-side reinstall failed.' }
Write-Output 'PACKAGED_INSTALL_E2E_OK'
