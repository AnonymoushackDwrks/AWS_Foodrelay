<#
.SYNOPSIS
    Starts the FoodRelay local simulator server and opens Source, Receiver,
    and Monitor demo tabs in the default browser.

.EXAMPLE
    .\start_simulator.ps1
    .\start_simulator.ps1 -Port 8000
    .\start_simulator.ps1 -NoBrowser
#>
param(
    [string]$ServerHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

# Locate Python executable
$PythonExe = Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
if (-not $PythonExe) {
    $PythonExe = Get-Command python3 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
}
if (-not $PythonExe) {
    throw "Python was not found on PATH. Install Python 3.10+ and try again."
}

$BaseUrl = "http://$($ServerHost):$Port"
$DemoUrls = @(
    "$BaseUrl/source?student=ST04",
    "$BaseUrl/receiver?student=ST01",
    "$BaseUrl/monitor"
)

Write-Host "Starting FoodRelay simulator at $BaseUrl ..." -ForegroundColor Cyan
$ServerProcess = Start-Process -FilePath $PythonExe -ArgumentList "server.py" -WorkingDirectory $RepoRoot -PassThru

# Wait for server to accept HTTP requests (max 10 seconds)
$Ready = $false
for ($i = 0; $i -lt 40; $i++) {
    if ($ServerProcess.HasExited) {
        throw "server.py exited unexpectedly with code $($ServerProcess.ExitCode)."
    }
    try {
        $null = Invoke-WebRequest -Uri "$BaseUrl/" -UseBasicParsing -TimeoutSec 1 -ErrorAction Stop
        $Ready = $true
        break
    } catch {
        Start-Sleep -Milliseconds 250
    }
}

if (-not $Ready) {
    Write-Warning "Server did not respond within 10s; opening tabs anyway."
}

if (-not $NoBrowser) {
    Write-Host "Opening demo tabs in your default browser..." -ForegroundColor Green
    foreach ($Url in $DemoUrls) {
        Write-Host "  -> $Url"
        Start-Process $Url | Out-Null
        Start-Sleep -Milliseconds 200
    }
}

Write-Host ""
Write-Host "FoodRelay Simulator is running (PID: $($ServerProcess.Id))." -ForegroundColor Green
Write-Host "  Source   : $($DemoUrls[0])"
Write-Host "  Receiver : $($DemoUrls[1])"
Write-Host "  Monitor  : $($DemoUrls[2])"
Write-Host "Press Ctrl+C to stop the server." -ForegroundColor Yellow

try {
    Wait-Process -Id $ServerProcess.Id
} finally {
    if (-not $ServerProcess.HasExited) {
        Stop-Process -Id $ServerProcess.Id -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped server.py." -ForegroundColor Cyan
    }
}
