param(
    [ValidateSet("ui", "demo", "headless")]
    [string]$Mode = "ui",
    [switch]$KeepServers,
    [switch]$NoAdmin,
    [switch]$KillOnly
)

$ErrorActionPreference = "SilentlyContinue"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "[PHOENIX] Stopping running Phoenix instances..." -ForegroundColor Yellow

# 1. Stop any running phoenix_v2.main Python processes
$pyProcs = Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match '^pythonw?\.exe$') -and ($_.CommandLine -match 'phoenix_v2\.main')
}
foreach ($p in $pyProcs) {
    Write-Host "  Killing Phoenix PID $($p.ProcessId)..." -ForegroundColor DarkYellow
    try {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
    } catch {
        Write-Host "  WARNING: Could not stop PID $($p.ProcessId) (likely running as Admin — re-run without -NoAdmin or close its window)." -ForegroundColor Red
    }
}

# 2. Stop llama-server processes unless -KeepServers is specified (fast UI/code reload)
if (-not $KeepServers) {
    $srvProcs = Get-CimInstance Win32_Process | Where-Object {
        $_.Name -match '^llama-server\.exe$'
    }
    foreach ($s in $srvProcs) {
        Write-Host "  Killing llama-server PID $($s.ProcessId)..." -ForegroundColor DarkYellow
        Stop-Process -Id $s.ProcessId -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "  Keeping llama-server warm (-KeepServers)." -ForegroundColor Cyan
}

# Wait briefly for file handles (SQLite WAL) and ports to release
Start-Sleep -Milliseconds 900

if ($KillOnly) {
    Write-Host "[PHOENIX] Stopped cleanly (-KillOnly)." -ForegroundColor Green
    exit 0
}

$VenvPython = Join-Path $RepoRoot "phoenix_v2\.venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[PHOENIX] ERROR: Virtual env not found at $VenvPython" -ForegroundColor Red
    exit 1
}

$ModeFlag = switch ($Mode) {
    "demo"     { "--ui-demo" }
    "headless" { "--headless" }
    default    { "--ui" }
}

$env:HF_HUB_OFFLINE = "1"
Write-Host "[PHOENIX] Launching Phoenix v2 ($ModeFlag)..." -ForegroundColor Green

$ArgList = @("-u", "-m", "phoenix_v2.main", $ModeFlag)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

if ((-not $NoAdmin) -and (-not $isAdmin)) {
    Start-Process -FilePath $VenvPython -ArgumentList $ArgList -WorkingDirectory $RepoRoot -Verb RunAs
} else {
    Start-Process -FilePath $VenvPython -ArgumentList $ArgList -WorkingDirectory $RepoRoot
}

Write-Host "[PHOENIX] Restart triggered successfully." -ForegroundColor Green
